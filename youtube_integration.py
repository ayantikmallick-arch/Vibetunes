import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import time
import urllib.parse
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone

import requests
from Crypto.Cipher import AES
from difflib import SequenceMatcher
from flask import Blueprint, jsonify, redirect, request
try:
    from rapidfuzz import fuzz
except ImportError:
    class _FuzzFallback:
        @staticmethod
        def token_sort_ratio(a, b):
            sa = " ".join(sorted((a or "").split()))
            sb = " ".join(sorted((b or "").split()))
            return int(round(SequenceMatcher(None, sa, sb).ratio() * 100))

        @staticmethod
        def token_set_ratio(a, b):
            ta = set((a or "").split())
            tb = set((b or "").split())
            if not ta or not tb:
                return 0
            inter = len(ta & tb)
            return int(round((2 * inter / (len(ta) + len(tb))) * 100))

    fuzz = _FuzzFallback()

yt_bp = Blueprint("youtube_integration", __name__, url_prefix="/api/integrations/youtube")

YT_API_BASE = "https://www.googleapis.com/youtube/v3"
GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_REVOKE_URL = "https://oauth2.googleapis.com/revoke"
YT_READONLY_SCOPE = "https://www.googleapis.com/auth/youtube.readonly"

TOKEN_STORE_PATH = os.environ.get("YT_TOKEN_STORE_PATH", "/tmp/vibetunes_yt_integrations.json")

# Per-UID sliding window rate limiter (60 req/min)
_RATE_BUCKETS = defaultdict(list)
_MATCH_CACHE = {}


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _get_enc_key() -> bytes:
    raw = (
        os.environ.get("YOUTUBE_TOKEN_ENCRYPTION_KEY")
        or os.environ.get("SECRET")
        or "vibetunes_dev_fallback_secret_change_in_prod"
    )
    return hashlib.sha256(raw.encode("utf-8")).digest()


def _encrypt_secret(plaintext: str) -> str:
    if not plaintext:
        return ""
    cipher = AES.new(_get_enc_key(), AES.MODE_GCM)
    ciphertext, tag = cipher.encrypt_and_digest(plaintext.encode("utf-8"))
    blob = cipher.nonce + tag + ciphertext
    return base64.urlsafe_b64encode(blob).decode("ascii")


def _decrypt_secret(token_b64: str) -> str:
    if not token_b64:
        return ""
    try:
        blob = base64.urlsafe_b64decode(token_b64.encode("ascii"))
        nonce, tag, ciphertext = blob[:16], blob[16:32], blob[32:]
        cipher = AES.new(_get_enc_key(), AES.MODE_GCM, nonce=nonce)
        return cipher.decrypt_and_verify(ciphertext, tag).decode("utf-8")
    except Exception:
        return ""


def _load_store() -> dict:
    try:
        if os.path.exists(TOKEN_STORE_PATH):
            with open(TOKEN_STORE_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
    except Exception:
        pass
    return {"users": {}}


def _save_store(data: dict) -> None:
    try:
        parent = os.path.dirname(TOKEN_STORE_PATH)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(TOKEN_STORE_PATH, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
    except Exception:
        pass


def _rate_limited(uid: str, limit: int = 60, window_sec: int = 60) -> bool:
    now = time.time()
    bucket = [t for t in _RATE_BUCKETS[uid] if now - t < window_sec]
    bucket.append(now)
    _RATE_BUCKETS[uid] = bucket
    return len(bucket) > limit


def _get_oauth_config(platform: str = "web") -> dict:
    web_client_id = (os.environ.get("GOOGLE_CLIENT_ID") or os.environ.get("GOOGLE_OAUTH_CLIENT_ID") or "").strip()
    web_client_secret = (os.environ.get("GOOGLE_CLIENT_SECRET") or os.environ.get("GOOGLE_OAUTH_CLIENT_SECRET") or "").strip()
    android_client_id = (os.environ.get("GOOGLE_ANDROID_OAUTH_CLIENT_ID") or "").strip() or web_client_id
    redirect_uri = (os.environ.get("GOOGLE_REDIRECT_URI") or os.environ.get("YOUTUBE_OAUTH_REDIRECT_URI") or "").strip()
    if not redirect_uri:
        origin = request.host_url.rstrip("/")
        if "vercel.app" in origin and origin.startswith("http://"):
            origin = "https://" + origin[len("http://"):]
        redirect_uri = f"{origin}/api/integrations/youtube/callback"
    return {
        "client_id": android_client_id if platform == "android" and android_client_id else web_client_id,
        "web_client_id": web_client_id,
        "client_secret": web_client_secret,
        "redirect_uri": redirect_uri,
    }


def _sign_state(payload: dict) -> str:
    body = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode("utf-8")).decode("ascii")
    sig = hmac.new(_get_enc_key(), body.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{body}.{sig}"


def _verify_state(state_str: str) -> dict | None:
    if not state_str or "." not in state_str:
        return None
    body, sig = state_str.rsplit(".", 1)
    expected = hmac.new(_get_enc_key(), body.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected):
        return None
    try:
        payload = json.loads(base64.urlsafe_b64decode(body.encode("ascii")).decode("utf-8"))
        if payload.get("exp", 0) < time.time():
            return None
        return payload
    except Exception:
        return None


def _verify_firebase_id_token(id_token: str) -> dict | None:
    if not id_token:
        return None
    api_key = os.environ.get("FIREBASE_API_KEY", "AIzaSyDpGukNnPm-6RBq_fKpHb9vOYpJ05cgex8").strip()
    if not api_key:
        return None
    try:
        r = requests.post(
            f"https://identitytoolkit.googleapis.com/v1/accounts:lookup?key={api_key}",
            json={"idToken": id_token},
            timeout=6,
        )
        if r.status_code != 200:
            return None
        users = (r.json() or {}).get("users") or []
        if not users:
            return None
        u = users[0]
        return {
            "uid": u.get("localId"),
            "email": u.get("email", ""),
            "name": u.get("displayName", ""),
        }
    except Exception:
        return None


def _require_auth():
    auth_hdr = request.headers.get("Authorization", "")
    token = auth_hdr[7:].strip() if auth_hdr.startswith("Bearer ") else request.args.get("token", "").strip()
    user = _verify_firebase_id_token(token)
    if not user or not user.get("uid"):
        return None, (jsonify({"status": False, "error": "Authentication required. Please sign in with Firebase."}), 401)
    if _rate_limited(user["uid"]):
        return None, (jsonify({"status": False, "error": "Rate limit exceeded. Try again shortly."}), 429)
    return user, None


def _refresh_access_token(uid: str, user_rec: dict) -> tuple[str | None, str | None]:
    refresh_token = _decrypt_secret(user_rec.get("refreshTokenEnc", ""))
    if not refresh_token:
        return None, "revoked"
    cfg = _get_oauth_config("web")
    if not cfg["web_client_id"] or not cfg["client_secret"]:
        return None, "oauth_not_configured"
    try:
        r = requests.post(
            GOOGLE_TOKEN_URL,
            data={
                "client_id": cfg["web_client_id"],
                "client_secret": cfg["client_secret"],
                "refresh_token": refresh_token,
                "grant_type": "refresh_token",
            },
            timeout=10,
        )
        data = r.json() if r.content else {}
        if r.status_code != 200:
            if data.get("error") == "invalid_grant":
                return None, "revoked"
            return None, "refresh_failed"
        new_access = data.get("access_token", "")
        expires_in = int(data.get("expires_in", 3600))
        user_rec["accessTokenEnc"] = _encrypt_secret(new_access)
        user_rec["tokenExpiresAt"] = time.time() + expires_in - 60
        user_rec["connectionStatus"] = "connected"
        return new_access, None
    except Exception:
        return None, "network_error"


def _get_valid_access_token(uid: str) -> tuple[str | None, str | None]:
    store = _load_store()
    user_rec = store.get("users", {}).get(uid)
    if not user_rec or user_rec.get("connectionStatus") == "disconnected":
        return None, "disconnected"
    access_token = _decrypt_secret(user_rec.get("accessTokenEnc", ""))
    if access_token and user_rec.get("tokenExpiresAt", 0) > time.time():
        return access_token, None
    new_token, err = _refresh_access_token(uid, user_rec)
    if err:
        user_rec["connectionStatus"] = "revoked" if err == "revoked" else "expired"
        _save_store(store)
        return None, err
    store["users"][uid] = user_rec
    _save_store(store)
    return new_token, None


def _yt_get(path: str, access_token: str, params: dict) -> tuple[dict | None, str | None, int]:
    for attempt in range(2):
        try:
            r = requests.get(
                f"{YT_API_BASE}/{path}",
                headers={"Authorization": f"Bearer {access_token}"},
                params=params,
                timeout=10,
            )
            if r.status_code == 401:
                return None, "unauthorized", 401
            if r.status_code == 403:
                body = r.json() if r.content else {}
                reason = ((body.get("error") or {}).get("errors") or [{}])[0].get("reason", "")
                if "quota" in reason.lower():
                    return None, "quota_exceeded", 429
                return None, "forbidden", 403
            if r.status_code >= 500 and attempt == 0:
                time.sleep(0.5)
                continue
            if r.status_code != 200:
                return None, "youtube_api_error", r.status_code
            return r.json(), None, 200
        except requests.RequestException:
            if attempt == 0:
                time.sleep(0.4)
                continue
            return None, "network_error", 502
    return None, "network_error", 502


def _normalize_meta(text: str) -> str:
    s = (text or "").lower()
    s = re.sub(r"\(feat\.[^)]*\)|\[feat\.[^\]]*\]|\(official[^)]*\)|\[official[^\]]*\]", " ", s)
    s = re.sub(r"\b(lyrics|audio|video|hd|4k|mv|remastered|topic)\b", " ", s)
    s = re.sub(r"[^\w\s]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _parse_yt_title_artist(raw_title: str, video_owner_channel: str) -> tuple[str, str]:
    title = (raw_title or "").strip()
    artist = re.sub(r"\s*-\s*Topic$", "", (video_owner_channel or "").strip(), flags=re.I)
    if " - " in title:
        left, right = title.split(" - ", 1)
        if len(left) <= 45 and len(right) >= 2:
            artist = left.strip()
            title = right.strip()
    return title, artist


def _ai_clean_query_fast(title: str, artist: str) -> str:
    """Fast <350ms AI/heuristic query cleanup for noisy YouTube/Spotify titles."""
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        return ""
    try:
        r = requests.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/gemini-flash-lite-latest:generateContent?key={api_key}",
            json={"contents": [{"parts": [{"text": f"Return ONLY clean 'Song Title Artist' for music search, no quotes: {title} {artist}"}]}]},
            timeout=0.35,
        )
        if r.status_code == 200:
            txt = (((r.json().get("candidates") or [{}])[0].get("content") or {}).get("parts") or [{}])[0].get("text", "")
            return _normalize_meta(txt)
    except Exception:
        pass
    return ""


def _score_candidates(clean_t: str, clean_a: str, isrc: str, candidates: list) -> tuple[int, int, dict | None]:
    scored = []
    for c in (candidates or [])[:6]:
        c_title = _normalize_meta(c.get("title") or c.get("song") or "")
        c_artist = _normalize_meta(c.get("artist") or c.get("primary_artists") or c.get("singers") or "")
        c_isrc = (c.get("isrc") or "").strip().upper()
        if isrc and c_isrc and isrc.strip().upper() == c_isrc:
            return 100, 0, c
        t_sim = fuzz.token_sort_ratio(clean_t, c_title)
        a_sim = fuzz.token_set_ratio(clean_a, c_artist) if clean_a and c_artist else 70
        score = 98 if (clean_t == c_title and (not clean_a or a_sim >= 75)) else int(round(t_sim * 0.68 + a_sim * 0.32))
        scored.append((score, c))
    if not scored:
        return 0, 0, None
    scored.sort(key=lambda x: x[0], reverse=True)
    best_score, best_cand = scored[0]
    second_score = scored[1][0] if len(scored) > 1 else 0
    return best_score, second_score, best_cand


def _match_track_to_catalogue(title: str, artist: str, isrc: str = "", search_fn=None, yt_search_fn=None) -> dict:
    clean_t = _normalize_meta(title)
    clean_a = _normalize_meta(artist)
    if not clean_t or not search_fn:
        return {"matchStatus": "unmatched", "confidence": 0, "matchedTrack": None}

    cache_key = f"{clean_t}|{clean_a}|{isrc.strip().upper()}"
    if cache_key in _MATCH_CACHE:
        return dict(_MATCH_CACHE[cache_key])

    query = f"{clean_t} {clean_a}".strip()
    candidates = []
    yt_meta = []
    with ThreadPoolExecutor(max_workers=2) as sub_ex:
        f_jio = sub_ex.submit(search_fn, query, False, True)
        f_yt = sub_ex.submit(yt_search_fn, query, 3) if yt_search_fn else None
        try:
            candidates = f_jio.result(timeout=0.42) or []
        except Exception:
            candidates = []
        if f_yt:
            try:
                yt_meta = f_yt.result(timeout=0.38) or []
            except Exception:
                yt_meta = []

    best_score, second_score, best_cand = _score_candidates(clean_t, clean_a, isrc, candidates)

    # Stage 2: Closest alternative via YT Music canonical metadata or fast AI cleanup
    if best_score < 72:
        alt_queries = []
        if yt_meta:
            yt0 = yt_meta[0]
            yt_q = f"{_normalize_meta(yt0.get('title', ''))} {_normalize_meta(yt0.get('artist', ''))}".strip()
            if yt_q and yt_q != query:
                alt_queries.append(yt_q)
        short_q = " ".join(clean_t.split()[:4])
        if short_q and short_q != query:
            alt_queries.append(short_q)
        if not alt_queries:
            ai_q = _ai_clean_query_fast(title, artist)
            if ai_q and ai_q != query:
                alt_queries.append(ai_q)

        for aq in alt_queries[:1]:
            try:
                alt_cands = search_fn(aq, False, True) or []
                a_best, a_sec, a_cand = _score_candidates(clean_t, clean_a, isrc, alt_cands)
                if a_best > best_score:
                    best_score, second_score, best_cand = a_best, a_sec, a_cand
            except Exception:
                pass

    if best_score >= 75:
        if second_score >= 74 and (best_score - second_score) <= 3 and best_score < 92:
            res = {"matchStatus": "ambiguous", "confidence": best_score, "matchedBy": "closest_alternative", "matchedTrack": best_cand}
        else:
            res = {"matchStatus": "matched", "confidence": best_score, "matchedBy": "isrc" if best_score == 100 else ("exact" if best_score >= 95 else "fuzzy"), "matchedTrack": best_cand}
    elif best_score >= 42 and best_cand:
        res = {"matchStatus": "ambiguous", "confidence": best_score, "matchedBy": "closest_alternative", "matchedTrack": best_cand}
    else:
        res = {"matchStatus": "unmatched", "confidence": best_score, "matchedTrack": None}

    if len(_MATCH_CACHE) > 2000:
        _MATCH_CACHE.clear()
    _MATCH_CACHE[cache_key] = res
    return dict(res)


def _batch_match_tracks(raw_tracks: list, search_fn, yt_search_fn=None) -> list:
    """Match all tracks concurrently in <500ms budget using ThreadPoolExecutor."""
    if not raw_tracks:
        return []
    results = [None] * len(raw_tracks)
    with ThreadPoolExecutor(max_workers=min(16, len(raw_tracks))) as pool:
        fut_map = {
            pool.submit(
                _match_track_to_catalogue,
                tr.get("title", ""),
                tr.get("artist", ""),
                tr.get("isrc", ""),
                search_fn,
                yt_search_fn,
            ): idx
            for idx, tr in enumerate(raw_tracks)
        }
        for fut in as_completed(fut_map):
            idx = fut_map[fut]
            tr = raw_tracks[idx]
            try:
                m = fut.result()
            except Exception:
                m = {"matchStatus": "unmatched", "confidence": 0, "matchedTrack": None}
            results[idx] = {**tr, **m}
    return results


@yt_bp.route("/connect", methods=["GET"])
def yt_connect():
    user, err_resp = _require_auth()
    if err_resp:
        return err_resp

    platform = request.args.get("platform", "web").strip().lower()
    if platform not in ("web", "android"):
        platform = "web"

    cfg = _get_oauth_config(platform)
    if not cfg["web_client_id"] or not cfg["client_secret"]:
        return jsonify({
            "status": False,
            "error": "Google OAuth is not configured on the server. Set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET.",
        }), 503

    state_token = _sign_state({
        "uid": user["uid"],
        "email": user.get("email", ""),
        "platform": platform,
        "nonce": secrets.token_urlsafe(12),
        "exp": int(time.time()) + 600,
    })

    params = {
        "client_id": cfg["web_client_id"],
        "redirect_uri": cfg["redirect_uri"],
        "response_type": "code",
        "scope": YT_READONLY_SCOPE,
        "access_type": "offline",
        "prompt": "consent",
        "include_granted_scopes": "true",
        "state": state_token,
    }
    auth_url = f"{GOOGLE_AUTH_URL}?{urllib.parse.urlencode(params)}"
    if request.args.get("format") == "json":
        return jsonify({"status": True, "authUrl": auth_url})
    return redirect(auth_url)


@yt_bp.route("/callback", methods=["GET"])
def yt_callback():
    error = request.args.get("error")
    state_raw = request.args.get("state", "")
    state_data = _verify_state(state_raw)
    platform = (state_data or {}).get("platform", "web")

    def _finish_redirect(ok: bool, msg: str = ""):
        q = urllib.parse.urlencode({"yt_connected": "1" if ok else "0", "yt_msg": msg})
        if platform == "android":
            return redirect(f"vibetunes://auth?{q}")
        return redirect(f"/app?{q}")

    if error or not state_data:
        return _finish_redirect(False, error or "invalid_state")

    code = request.args.get("code", "")
    if not code:
        return _finish_redirect(False, "missing_code")

    cfg = _get_oauth_config(platform)
    try:
        r = requests.post(
            GOOGLE_TOKEN_URL,
            data={
                "code": code,
                "client_id": cfg["web_client_id"],
                "client_secret": cfg["client_secret"],
                "redirect_uri": cfg["redirect_uri"],
                "grant_type": "authorization_code",
            },
            timeout=10,
        )
        tok = r.json() if r.content else {}
        if r.status_code != 200 or not tok.get("access_token"):
            return _finish_redirect(False, "token_exchange_failed")
    except Exception:
        return _finish_redirect(False, "network_error")

    access_token = tok["access_token"]
    refresh_token = tok.get("refresh_token", "")
    expires_in = int(tok.get("expires_in", 3600))
    granted_scopes = (tok.get("scope") or YT_READONLY_SCOPE).split()

    # Fetch YouTube channel metadata for account badge
    ch_title = state_data.get("email") or "Google Account"
    ch_thumb = ""
    ch_id = ""
    ch_data, _, status = _yt_get("channels", access_token, {"part": "snippet", "mine": "true"})
    if status == 200 and ch_data and ch_data.get("items"):
        sn = ch_data["items"][0].get("snippet", {})
        ch_id = ch_data["items"][0].get("id", "")
        ch_title = sn.get("title") or ch_title
        ch_thumb = ((sn.get("thumbnails") or {}).get("default") or {}).get("url", "")

    uid = state_data["uid"]
    store = _load_store()
    prev = store.get("users", {}).get(uid, {})
    store.setdefault("users", {})[uid] = {
        "uid": uid,
        "connectionStatus": "connected",
        "accountName": ch_title,
        "accountEmail": state_data.get("email", ""),
        "channelId": ch_id,
        "channelThumb": ch_thumb,
        "grantedScopes": granted_scopes,
        "accessTokenEnc": _encrypt_secret(access_token),
        "refreshTokenEnc": _encrypt_secret(refresh_token) if refresh_token else prev.get("refreshTokenEnc", ""),
        "tokenExpiresAt": time.time() + expires_in - 60,
        "connectedAt": _utc_now_iso(),
        "lastSyncedAt": prev.get("lastSyncedAt"),
        "autoSyncEnabled": prev.get("autoSyncEnabled", True),
        "autoSyncHours": prev.get("autoSyncHours", 6),
        "importedPlaylists": prev.get("importedPlaylists", {}),
    }
    _save_store(store)
    return _finish_redirect(True, "connected")


@yt_bp.route("/status", methods=["GET"])
def yt_status():
    user, err_resp = _require_auth()
    if err_resp:
        return err_resp

    uid = user["uid"]
    store = _load_store()
    rec = store.get("users", {}).get(uid)
    if not rec or rec.get("connectionStatus") == "disconnected":
        return jsonify({
            "status": True,
            "connected": False,
            "connectionStatus": "disconnected",
            "apiLimitationNotice": "Official YouTube Data API v3 provides access to user playlists, not personalized YouTube Music mixes, listening history, or private collections.",
        })

    imported = list((rec.get("importedPlaylists") or {}).values())
    return jsonify({
        "status": True,
        "connected": rec.get("connectionStatus") == "connected",
        "connectionStatus": rec.get("connectionStatus", "disconnected"),
        "accountName": rec.get("accountName", ""),
        "accountEmail": rec.get("accountEmail", ""),
        "channelThumb": rec.get("channelThumb", ""),
        "grantedScopes": rec.get("grantedScopes", []),
        "connectedAt": rec.get("connectedAt"),
        "lastSyncedAt": rec.get("lastSyncedAt"),
        "autoSyncEnabled": rec.get("autoSyncEnabled", True),
        "autoSyncHours": rec.get("autoSyncHours", 6),
        "importedPlaylists": imported,
        "apiLimitationNotice": "Official YouTube Data API v3 provides access to user playlists, not personalized YouTube Music mixes, listening history, or private collections.",
    })


@yt_bp.route("/playlists", methods=["GET"])
def yt_playlists():
    user, err_resp = _require_auth()
    if err_resp:
        return err_resp

    uid = user["uid"]
    access_token, tok_err = _get_valid_access_token(uid)
    if tok_err:
        return jsonify({"status": False, "error": f"YouTube connection {tok_err}. Please reconnect.", "code": tok_err}), 401

    playlists = []
    page_token = ""
    while True:
        params = {"part": "snippet,contentDetails", "mine": "true", "maxResults": 50}
        if page_token:
            params["pageToken"] = page_token
        data, api_err, code = _yt_get("playlists", access_token, params)
        if api_err:
            return jsonify({"status": False, "error": f"YouTube API error: {api_err}", "code": api_err}), code
        for item in data.get("items", []):
            sn = item.get("snippet", {})
            thumbs = sn.get("thumbnails") or {}
            thumb_url = (thumbs.get("high") or thumbs.get("medium") or thumbs.get("default") or {}).get("url", "")
            playlists.append({
                "playlistId": item.get("id"),
                "title": sn.get("title", "Untitled Playlist"),
                "description": sn.get("description", ""),
                "thumbnail": thumb_url,
                "trackCount": (item.get("contentDetails") or {}).get("itemCount", 0),
                "publishedAt": sn.get("publishedAt"),
            })
        page_token = data.get("nextPageToken", "")
        if not page_token or len(playlists) >= 250:
            break

    return jsonify({
        "status": True,
        "playlists": playlists,
        "apiLimitationNotice": "Personalized mixes, listening history, and Liked Music may not appear via the official YouTube Data API.",
    })


def _fetch_playlist_items(access_token: str, playlist_id: str) -> tuple[list | None, str | None, int]:
    items = []
    page_token = ""
    while True:
        params = {"part": "snippet,contentDetails", "playlistId": playlist_id, "maxResults": 50}
        if page_token:
            params["pageToken"] = page_token
        data, api_err, code = _yt_get("playlistItems", access_token, params)
        if api_err:
            return None, api_err, code
        for idx, it in enumerate(data.get("items", [])):
            sn = it.get("snippet", {})
            vid = (sn.get("resourceId") or {}).get("videoId") or (it.get("contentDetails") or {}).get("videoId", "")
            raw_title = sn.get("title", "")
            if raw_title in ("Private video", "Deleted video"):
                continue
            owner_ch = sn.get("videoOwnerChannelTitle", "")
            title, artist = _parse_yt_title_artist(raw_title, owner_ch)
            thumbs = sn.get("thumbnails") or {}
            thumb_url = (thumbs.get("high") or thumbs.get("medium") or thumbs.get("default") or {}).get("url", "")
            items.append({
                "trackId": it.get("id") or f"{playlist_id}_{vid}_{len(items)}",
                "videoId": vid,
                "title": title,
                "artist": artist,
                "thumbnail": thumb_url,
                "position": sn.get("position", len(items)),
                "youtubeMusicUrl": f"https://music.youtube.com/watch?v={vid}" if vid else "https://music.youtube.com",
            })
        page_token = data.get("nextPageToken", "")
        if not page_token or len(items) >= 500:
            break
    return items, None, 200


@yt_bp.route("/import", methods=["POST"])
def yt_import():
    from jiosaavn import search_for_song as search_jiosaavn_catalogue

    user, err_resp = _require_auth()
    if err_resp:
        return err_resp

    body = request.get_json() or {}
    playlist_ids = body.get("playlistIds") or []
    if not isinstance(playlist_ids, list) or not playlist_ids:
        return jsonify({"status": False, "error": "playlistIds array is required"}), 400

    uid = user["uid"]
    access_token, tok_err = _get_valid_access_token(uid)
    if tok_err:
        return jsonify({"status": False, "error": f"YouTube connection {tok_err}", "code": tok_err}), 401

    store = _load_store()
    rec = store.get("users", {}).get(uid, {})
    imported_map = rec.setdefault("importedPlaylists", {})
    results = []

    for pid in playlist_ids[:15]:
        pid = str(pid).strip()
        if not pid:
            continue
        meta_data, meta_err, meta_code = _yt_get("playlists", access_token, {"part": "snippet,contentDetails", "id": pid})
        if meta_err:
            return jsonify({"status": False, "error": f"Failed to read playlist {pid}: {meta_err}"}), meta_code
        pl_item = (meta_data.get("items") or [{}])[0]
        sn = pl_item.get("snippet", {})
        thumbs = sn.get("thumbnails") or {}
        pl_cover = (thumbs.get("high") or thumbs.get("medium") or thumbs.get("default") or {}).get("url", "")

        raw_tracks, items_err, items_code = _fetch_playlist_items(access_token, pid)
        if items_err:
            return jsonify({"status": False, "error": f"Failed to fetch items for {pid}: {items_err}"}), items_code

        from ytmusic_client import search_songs as yt_search_songs
        processed_tracks = _batch_match_tracks(raw_tracks, search_jiosaavn_catalogue, yt_search_songs)
        matched_cnt = sum(1 for t in processed_tracks if t["matchStatus"] == "matched")
        ambiguous_cnt = sum(1 for t in processed_tracks if t["matchStatus"] == "ambiguous")
        unmatched_cnt = sum(1 for t in processed_tracks if t["matchStatus"] == "unmatched")

        now_iso = _utc_now_iso()
        pl_doc = {
            "playlistId": pid,
            "sourcePlaylistId": pid,
            "source": "youtube_music",
            "title": sn.get("title", "YouTube Music Playlist"),
            "description": sn.get("description", ""),
            "thumbnail": pl_cover,
            "totalTracks": len(processed_tracks),
            "matchedTracks": matched_cnt,
            "ambiguousTracks": ambiguous_cnt,
            "unmatchedTracks": unmatched_cnt,
            "importStatus": "imported",
            "lastSyncedAt": now_iso,
            "tracks": processed_tracks,
        }
        imported_map[pid] = pl_doc
        results.append(pl_doc)

    rec["lastSyncedAt"] = _utc_now_iso()
    store["users"][uid] = rec
    _save_store(store)
    return jsonify({"status": True, "imported": results})


@yt_bp.route("/sync", methods=["POST"])
def yt_sync():
    from jiosaavn import search_for_song as search_jiosaavn_catalogue

    user, err_resp = _require_auth()
    if err_resp:
        return err_resp

    body = request.get_json() or {}
    uid = user["uid"]
    store = _load_store()
    rec = store.get("users", {}).get(uid)
    if not rec or rec.get("connectionStatus") == "disconnected":
        return jsonify({"status": False, "error": "YouTube Music is not connected."}), 400

    # Allow updating sync settings without forcing a full sync if preferencesOnly=True
    if "autoSyncEnabled" in body:
        rec["autoSyncEnabled"] = bool(body["autoSyncEnabled"])
    if "autoSyncHours" in body:
        hrs = int(body["autoSyncHours"])
        rec["autoSyncHours"] = hrs if hrs in (6, 12) else 6
    if body.get("preferencesOnly"):
        _save_store(store)
        return jsonify({"status": True, "autoSyncEnabled": rec["autoSyncEnabled"], "autoSyncHours": rec["autoSyncHours"]})

    access_token, tok_err = _get_valid_access_token(uid)
    if tok_err:
        return jsonify({"status": False, "error": f"Token {tok_err}. Please reconnect.", "code": tok_err}), 401

    imported_map = rec.get("importedPlaylists") or {}
    target_pid = body.get("playlistId")
    pids = [target_pid] if target_pid and target_pid in imported_map else list(imported_map.keys())
    summary = []

    for pid in pids:
        old_pl = imported_map[pid]
        old_by_vid = {t.get("videoId"): t for t in old_pl.get("tracks", []) if t.get("videoId")}
        old_order = [t.get("videoId") for t in old_pl.get("tracks", [])]

        fresh_items, items_err, items_code = _fetch_playlist_items(access_token, pid)
        if items_err:
            return jsonify({"status": False, "error": f"Sync error: {items_err}", "code": items_err}), items_code

        new_order = [t.get("videoId") for t in fresh_items]
        added = [v for v in new_order if v not in old_by_vid]
        removed = [v for v in old_order if v not in set(new_order)]
        reordered = (len(added) == 0 and len(removed) == 0 and old_order != new_order)

        from ytmusic_client import search_songs as yt_search_songs
        to_match = [tr for tr in fresh_items if not (old_by_vid.get(tr.get("videoId")) and old_by_vid[tr.get("videoId")].get("matchStatus") in ("matched", "ambiguous"))]
        matched_new = {t.get("videoId"): t for t in _batch_match_tracks(to_match, search_jiosaavn_catalogue, yt_search_songs)}

        updated_tracks = []
        matched_cnt = ambiguous_cnt = unmatched_cnt = 0
        for tr in fresh_items:
            existing = old_by_vid.get(tr.get("videoId"))
            if existing and existing.get("matchStatus") in ("matched", "ambiguous"):
                merged = {**tr, "matchStatus": existing["matchStatus"], "confidence": existing.get("confidence", 0), "matchedTrack": existing.get("matchedTrack")}
            else:
                merged = matched_new.get(tr.get("videoId"), {**tr, "matchStatus": "unmatched", "confidence": 0, "matchedTrack": None})
            if merged["matchStatus"] == "matched":
                matched_cnt += 1
            elif merged["matchStatus"] == "ambiguous":
                ambiguous_cnt += 1
            else:
                unmatched_cnt += 1
            updated_tracks.append(merged)

        old_pl["tracks"] = updated_tracks
        old_pl["totalTracks"] = len(updated_tracks)
        old_pl["matchedTracks"] = matched_cnt
        old_pl["ambiguousTracks"] = ambiguous_cnt
        old_pl["unmatchedTracks"] = unmatched_cnt
        old_pl["lastSyncedAt"] = _utc_now_iso()
        summary.append({
            "playlistId": pid,
            "added": len(added),
            "removed": len(removed),
            "reordered": reordered,
            "totalTracks": len(updated_tracks),
        })

    rec["lastSyncedAt"] = _utc_now_iso()
    _save_store(store)
    return jsonify({
        "status": True,
        "lastSyncedAt": rec["lastSyncedAt"],
        "summary": summary,
        "importedPlaylists": list(imported_map.values()),
    })


@yt_bp.route("/disconnect", methods=["DELETE"])
def yt_disconnect():
    user, err_resp = _require_auth()
    if err_resp:
        return err_resp

    uid = user["uid"]
    delete_data = request.args.get("deleteData", "false").lower() == "true"
    store = _load_store()
    rec = store.get("users", {}).get(uid)
    if rec:
        tok = _decrypt_secret(rec.get("refreshTokenEnc", "")) or _decrypt_secret(rec.get("accessTokenEnc", ""))
        if tok:
            try:
                requests.post(GOOGLE_REVOKE_URL, params={"token": tok}, timeout=5)
            except Exception:
                pass
        if delete_data:
            store.get("users", {}).pop(uid, None)
        else:
            rec["connectionStatus"] = "disconnected"
            rec["accessTokenEnc"] = ""
            rec["refreshTokenEnc"] = ""
        _save_store(store)

    return jsonify({"status": True, "disconnected": True, "deletedImportedData": delete_data})


@yt_bp.route("/match-batch", methods=["POST"])
def yt_match_batch():
    """Parallel <500ms track matching using VibeTunes catalogue + YT Music metadata + AI fallback."""
    from jiosaavn import search_for_song as search_jiosaavn_catalogue
    from ytmusic_client import search_songs as yt_search_songs

    body = request.get_json() or {}
    tracks = body.get("tracks") or []
    if not isinstance(tracks, list) or not tracks:
        return jsonify({"status": False, "error": "tracks array required"}), 400

    t0 = time.perf_counter()
    matched = _batch_match_tracks(tracks[:100], search_jiosaavn_catalogue, yt_search_songs)
    elapsed_ms = int((time.perf_counter() - t0) * 1000)
    return jsonify({"status": True, "elapsedMs": elapsed_ms, "results": matched})
