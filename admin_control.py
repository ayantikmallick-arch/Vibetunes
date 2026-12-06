import csv
import io
import json
import os
import time
from collections import Counter
from datetime import datetime, timezone
from functools import wraps
from pathlib import Path

import requests
from flask import Blueprint, Response, jsonify, render_template, request

admin_bp = Blueprint("admin_control", __name__)

BASE_DIR = Path(__file__).resolve().parent
ADMIN_STATE_PATH = os.environ.get("VT_ADMIN_STATE_PATH", "/tmp/vibetunes_admin_state.json")
AUDIT_LOG_PATH = os.environ.get("VT_ADMIN_AUDIT_PATH", "/tmp/vibetunes_admin_audit.jsonl")
SUPPORT_STORE_PATH = os.environ.get("VT_SUPPORT_PATH", "/tmp/vibetunes_support.json")

ROLES = ("SUPER_ADMIN", "MUSIC_MANAGER", "MODERATOR", "ANALYST")

ROLE_PERMISSIONS = {
    "SUPER_ADMIN": {"*"},
    "MUSIC_MANAGER": {"overview", "catalogue", "playlists", "cms", "analytics:read", "ai:read"},
    "MODERATOR": {"overview", "moderation", "users:read", "users:moderate", "analytics:read"},
    "ANALYST": {"overview", "analytics:read", "analytics:export"},
}

DEFAULT_STATE = {
    "admins": {},  # email_lower -> { role, addedBy, addedAt, status }
    "usersMeta": {},  # email_lower -> { status: 'active'|'suspended'|'deleted', notes }
    "cms": {
        "announcement": "",
        "heroTitle": "Feel Every Frequency",
        "heroBannerUrl": "",
        "featuredSectionOrder": ["quick_picks", "suggested", "curated", "discovery"],
        "featuredPlaylistIds": [],
        "scheduledAt": "",
        "updatedAt": None,
    },
    "settings": {
        "brandName": "VibeTunes",
        "registrationEnabled": True,
        "maintenanceMode": False,
        "defaultLanguage": "Hindi",
        "killSwitch": {
            "aiMoodDj": False,
            "personalityDna": False,
            "youtubeSync": False,
            "parallelAi": False,
        },
        "aiConfig": {
            "primaryModel": "gemini-flash-lite-latest",
            "rateLimitPerMin": 30,
            "dailyTokenCap": 250000,
            "moodDjEnabled": True,
            "personalityDnaEnabled": True,
            "smartSearchEnabled": True,
        },
    },
    "integrations": {},  # provider -> { enabled, priority, requests, errors, lastCheckedAt, lastLatencyMs, lastOk }
    "moderation": [],  # [{ id, type, target, reason, copyrightNotice, status, notes, createdAt, resolvedBy }]
    "catalogueOverrides": {"hiddenIds": [], "featuredIds": [], "customTracks": []},
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _load_state() -> dict:
    try:
        if os.path.exists(ADMIN_STATE_PATH):
            with open(ADMIN_STATE_PATH, "r", encoding="utf-8") as f:
                raw = json.load(f)
                merged = json.loads(json.dumps(DEFAULT_STATE))
                for k, v in raw.items():
                    if isinstance(v, dict) and isinstance(merged.get(k), dict):
                        merged[k].update(v)
                    else:
                        merged[k] = v
                return merged
    except Exception:
        pass
    return json.loads(json.dumps(DEFAULT_STATE))


def _save_state(st: dict) -> None:
    try:
        parent = os.path.dirname(ADMIN_STATE_PATH)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(ADMIN_STATE_PATH, "w", encoding="utf-8") as f:
            json.dump(st, f, indent=2)
    except Exception:
        pass


def _append_audit(admin_email: str, role: str, action: str, target: str, result: str, details: dict | None = None) -> None:
    rec = {
        "timestamp": _now_iso(),
        "admin": admin_email,
        "role": role,
        "action": action,
        "target": target,
        "result": result,
        "details": details or {},
    }
    try:
        parent = os.path.dirname(AUDIT_LOG_PATH)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(AUDIT_LOG_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec) + "\n")
    except Exception:
        pass


def _bootstrap_emails() -> set[str]:
    raw = os.environ.get("VIBETUNES_SUPER_ADMIN_EMAILS") or os.environ.get("ADMIN_BOOTSTRAP_EMAIL") or ""
    return {e.strip().lower() for e in raw.split(",") if e.strip()}


def _resolve_admin_role(email: str, state: dict) -> str | None:
    em = (email or "").strip().lower()
    if not em:
        return None
    if em in _bootstrap_emails():
        return "SUPER_ADMIN"
    rec = (state.get("admins") or {}).get(em)
    if rec and rec.get("status", "active") == "active" and rec.get("role") in ROLES:
        return rec["role"]
    return None


def _has_perm(role: str, perm: str) -> bool:
    perms = ROLE_PERMISSIONS.get(role, set())
    return "*" in perms or perm in perms


def require_admin(perm: str = "overview"):
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            auth_hdr = request.headers.get("Authorization", "")
            token = auth_hdr[7:].strip() if auth_hdr.startswith("Bearer ") else ""
            if not token:
                return jsonify({"status": False, "error": "Admin authentication required."}), 401
            from youtube_integration import _verify_firebase_id_token
            user = _verify_firebase_id_token(token)
            if not user or not user.get("email"):
                _append_audit("unknown", "NONE", "admin_auth_failed", request.path, "denied", {"reason": "invalid_token"})
                return jsonify({"status": False, "error": "Invalid or expired Firebase session."}), 401
            state = _load_state()
            role = _resolve_admin_role(user["email"], state)
            if not role:
                _append_audit(user["email"], "NONE", "admin_access_denied", request.path, "denied", {"reason": "not_admin"})
                return jsonify({"status": False, "error": "Insufficient administrator privileges."}), 403
            if not _has_perm(role, perm):
                _append_audit(user["email"], role, "admin_perm_denied", request.path, "denied", {"required": perm})
                return jsonify({"status": False, "error": f"Role {role} lacks permission '{perm}'."}), 403
            request.admin_user = user
            request.admin_role = role
            return fn(*args, **kwargs)
        return wrapper
    return decorator


def _discover_integrations(state: dict) -> list[dict]:
    from ai_parallel import get_configured_providers
    items = []
    # 1. Gemini API
    gem_set = bool(os.environ.get("GEMINI_API_KEY", "").strip())
    saved_map = state.get("integrations", {})

    def _entry(key: str, name: str, kind: str, configured: bool, default_prio: int):
        ov = saved_map.get(key, {})
        return {
            "id": key,
            "name": name,
            "kind": kind,
            "configured": configured,
            "enabled": ov.get("enabled", configured),
            "priority": ov.get("priority", default_prio),
            "requests": ov.get("requests", 0),
            "errors": ov.get("errors", 0),
            "lastCheckedAt": ov.get("lastCheckedAt"),
            "lastLatencyMs": ov.get("lastLatencyMs"),
            "lastOk": ov.get("lastOk"),
        }

    items.append(_entry("gemini", "Google Gemini API", "AI", gem_set, 1))
    # 2-7. OpenAI-compatible providers from ai_parallel
    configured_names = {p["name"] for p in get_configured_providers()}
    for idx, (pid, label) in enumerate([
        ("groq", "Groq (OpenAI Compat)"),
        ("sambanova", "SambaNova (OpenAI Compat)"),
        ("cloudflare", "Cloudflare Workers AI"),
        ("deepseek", "DeepSeek AI"),
        ("openrouter", "OpenRouter"),
        ("huggingface", "HuggingFace Router"),
    ], start=2):
        items.append(_entry(pid, label, "AI", pid in configured_names, idx))

    items.append(_entry("youtube_oauth", "YouTube Data API v3", "Integration", bool(os.environ.get("GOOGLE_CLIENT_ID") or os.environ.get("GOOGLE_OAUTH_CLIENT_ID")), 8))
    items.append(_entry("firebase_auth", "Firebase Authentication", "Auth", True, 9))
    items.append(_entry("jiosaavn_catalogue", "VibeTunes Catalogue Engine", "Music", True, 10))
    return items


@admin_bp.route("/admin")
def admin_ui_page():
    return render_template("admin.html")


@admin_bp.route("/api/cms/homepage", methods=["GET"])
def public_homepage_cms():
    st = _load_state()
    return jsonify({"status": True, "cms": st.get("cms", {}), "settings": {
        "brandName": st["settings"].get("brandName", "VibeTunes"),
        "maintenanceMode": st["settings"].get("maintenanceMode", False),
        "registrationEnabled": st["settings"].get("registrationEnabled", True),
        "killSwitch": st["settings"].get("killSwitch", {}),
    }})


@admin_bp.route("/api/admin/me", methods=["GET"])
@require_admin("overview")
def admin_me():
    _append_audit(request.admin_user["email"], request.admin_role, "admin_login", "/admin", "ok")
    return jsonify({
        "status": True,
        "user": request.admin_user,
        "role": request.admin_role,
        "permissions": sorted(list(ROLE_PERMISSIONS.get(request.admin_role, set()))),
    })


def _load_curated_list() -> list:
    curated_file = BASE_DIR / "curated_playlists.json"
    if not curated_file.exists():
        return []
    try:
        raw = json.loads(curated_file.read_text(encoding="utf-8"))
        if isinstance(raw, list):
            return raw
        if isinstance(raw, dict):
            return raw.get("playlists") or []
    except Exception:
        pass
    return []


@admin_bp.route("/api/admin/overview", methods=["GET"])
@require_admin("overview")
def admin_overview():
    from server import FEED_CACHE, SEARCH_CACHE, load_user_sessions
    from ai_features import EVENTS_STORE_PATH

    st = _load_state()
    sessions = load_user_sessions()
    curated = _load_curated_list()
    events_store = {}
    if os.path.exists(EVENTS_STORE_PATH):
        try:
            events_store = json.loads(Path(EVENTS_STORE_PATH).read_text(encoding="utf-8")).get("users", {})
        except Exception:
            events_store = {}

    all_events = [e for arr in events_store.values() for e in arr]
    now_ms = int(time.time() * 1000)
    dau_users = {uid for uid, arr in events_store.items() if any(int(e.get("timestamp", 0)) >= now_ms - 86400000 for e in arr)}
    mau_users = {uid for uid, arr in events_store.items() if any(int(e.get("timestamp", 0)) >= now_ms - 30 * 86400000 for e in arr)}

    artist_c = Counter(str(e.get("artist", "Unknown")).split(",")[0].strip() for e in all_events)
    song_c = Counter(str(e.get("title", "Untitled")) for e in all_events)
    total_tracks = sum(len(pl.get("songs", [])) for pl in curated)

    audits = []
    if os.path.exists(AUDIT_LOG_PATH):
        with open(AUDIT_LOG_PATH, "r", encoding="utf-8") as f:
            audits = [json.loads(line) for line in f.read().splitlines()[-12:] if line.strip()]

    return jsonify({
        "status": True,
        "metrics": {
            "registeredUsers": len(sessions),
            "dailyActiveUsers": len(dau_users),
            "monthlyActiveUsers": len(mau_users),
            "totalCatalogueTracks": total_tracks,
            "totalPlaylists": len(curated),
            "totalListeningEvents": len(all_events),
            "searchCacheEntries": len(SEARCH_CACHE),
            "feedCacheEntries": len(FEED_CACHE),
            "openModerationCases": sum(1 for m in st.get("moderation", []) if m.get("status") != "resolved"),
        },
        "topArtists": [{"name": k, "plays": v} for k, v in artist_c.most_common(5)],
        "topSongs": [{"title": k, "plays": v} for k, v in song_c.most_common(5)],
        "recentActivity": list(reversed(audits)),
        "integrations": _discover_integrations(st),
    })


@admin_bp.route("/api/admin/users", methods=["GET", "PATCH", "DELETE"])
@require_admin("users:read")
def admin_users():
    from server import load_user_sessions, save_user_sessions
    st = _load_state()
    sessions = load_user_sessions()

    if request.method == "GET":
        q = request.args.get("q", "").strip().lower()
        rows = []
        for email, info in sessions.items():
            meta = st["usersMeta"].get(email, {})
            role = _resolve_admin_role(email, st) or "USER"
            row = {
                "email": email,
                "role": role,
                "status": meta.get("status", "active"),
                "lastTrack": (info.get("track") or {}).get("title") or (info.get("track") or {}).get("song") or "",
                "updatedAt": info.get("updatedAt", ""),
            }
            if not q or q in email or q in role.lower():
                rows.append(row)
        return jsonify({"status": True, "users": rows[:200], "total": len(rows)})

    body = request.get_json() or {}
    target_email = str(body.get("email", "")).strip().lower()
    if not target_email:
        return jsonify({"status": False, "error": "email required"}), 400

    if request.method == "PATCH":
        if "role" in body:
            if not _has_perm(request.admin_role, "*"):
                return jsonify({"status": False, "error": "Only SUPER_ADMIN can assign roles."}), 403
            new_role = str(body["role"]).upper()
            if new_role == "USER":
                st["admins"].pop(target_email, None)
            elif new_role in ROLES:
                st["admins"][target_email] = {"role": new_role, "addedBy": request.admin_user["email"], "addedAt": _now_iso(), "status": "active"}
            else:
                return jsonify({"status": False, "error": "Invalid role"}), 400
            _append_audit(request.admin_user["email"], request.admin_role, "role_change", target_email, "ok", {"role": new_role})
        if "status" in body:
            if not _has_perm(request.admin_role, "users:moderate"):
                return jsonify({"status": False, "error": "Missing users:moderate permission"}), 403
            st["usersMeta"].setdefault(target_email, {})["status"] = body["status"]
            _append_audit(request.admin_user["email"], request.admin_role, "user_status_change", target_email, "ok", {"status": body["status"]})
        _save_state(st)
        return jsonify({"status": True})

    if not _has_perm(request.admin_role, "*"):
        return jsonify({"status": False, "error": "Only SUPER_ADMIN can delete users."}), 403
    sessions.pop(target_email, None)
    save_user_sessions(sessions)
    st["usersMeta"].pop(target_email, None)
    st["admins"].pop(target_email, None)
    _save_state(st)
    _append_audit(request.admin_user["email"], request.admin_role, "user_delete", target_email, "ok")
    return jsonify({"status": True})


@admin_bp.route("/api/admin/catalogue", methods=["GET", "POST", "DELETE"])
@require_admin("catalogue")
def admin_catalogue():
    st = _load_state()
    curated = _load_curated_list()
    q = request.args.get("q", "").strip().lower()

    if request.method == "GET":
        tracks = []
        seen_ids = set()
        dups = 0
        broken = 0
        for pl in curated:
            for s in pl.get("songs", []):
                sid = str(s.get("id", ""))
                if sid in seen_ids:
                    dups += 1
                    continue
                seen_ids.add(sid)
                if not s.get("media_url"):
                    broken += 1
                if not q or q in str(s.get("title", "")).lower() or q in str(s.get("artist", "")).lower():
                    tracks.append({
                        "id": sid,
                        "title": s.get("title") or s.get("song") or "",
                        "artist": s.get("artist") or s.get("primary_artists") or "",
                        "language": s.get("language", ""),
                        "image": s.get("image", ""),
                        "playlist": pl.get("title", ""),
                        "hasStream": bool(s.get("media_url")),
                        "featured": sid in st["catalogueOverrides"].get("featuredIds", []),
                        "hidden": sid in st["catalogueOverrides"].get("hiddenIds", []),
                    })
        return jsonify({"status": True, "tracks": tracks[:150], "total": len(tracks), "duplicates": dups, "brokenSources": broken})

    body = request.get_json() or {}
    tid = str(body.get("id", "")).strip()
    action = str(body.get("action", "")).strip()
    if tid and action in ("feature", "unfeature", "hide", "unhide"):
        ov = st["catalogueOverrides"]
        if action == "feature" and tid not in ov["featuredIds"]:
            ov["featuredIds"].append(tid)
        elif action == "unfeature" and tid in ov["featuredIds"]:
            ov["featuredIds"].remove(tid)
        elif action == "hide" and tid not in ov["hiddenIds"]:
            ov["hiddenIds"].append(tid)
        elif action == "unhide" and tid in ov["hiddenIds"]:
            ov["hiddenIds"].remove(tid)
        _save_state(st)
        _append_audit(request.admin_user["email"], request.admin_role, f"catalogue_{action}", tid, "ok")
        return jsonify({"status": True})
    return jsonify({"status": False, "error": "Invalid catalogue operation"}), 400


@admin_bp.route("/api/admin/playlists", methods=["GET", "POST", "DELETE"])
@require_admin("playlists")
def admin_playlists():
    curated_file = BASE_DIR / "curated_playlists.json"
    curated = _load_curated_list()

    if request.method == "GET":
        return jsonify({"status": True, "playlists": [
            {"id": p.get("id"), "title": p.get("title"), "subtitle": p.get("subtitle", ""), "count": len(p.get("songs", [])), "image": p.get("image", "")}
            for p in curated
        ]})

    body = request.get_json() or {}
    if request.method == "POST":
        title = str(body.get("title", "")).strip()
        if not title:
            return jsonify({"status": False, "error": "title required"}), 400
        pid = body.get("id") or f"editorial_{int(time.time())}"
        curated.insert(0, {"id": pid, "title": title, "subtitle": body.get("subtitle", "Editorial"), "image": body.get("image", "/static/fallback_cover.svg"), "songs": []})
        curated_file.write_text(json.dumps(curated, indent=2), encoding="utf-8")
        _append_audit(request.admin_user["email"], request.admin_role, "playlist_create", pid, "ok", {"title": title})
        return jsonify({"status": True, "id": pid})

    pid = str(request.args.get("id") or body.get("id") or "").strip()
    curated = [p for p in curated if str(p.get("id")) != pid]
    curated_file.write_text(json.dumps(curated, indent=2), encoding="utf-8")
    _append_audit(request.admin_user["email"], request.admin_role, "playlist_delete", pid, "ok")
    return jsonify({"status": True})


@admin_bp.route("/api/admin/rotato", methods=["GET", "POST"])
@require_admin("ai:read")
def admin_rotato_providers():
    from rotato_client import get_admin_snapshot, update_provider_config
    if request.method == "GET":
        return jsonify({"status": True, "gateway": os.environ.get("ROTATO_BASE_URL", "https://rotato-kg3t.onrender.com"), "providers": get_admin_snapshot()})
    if not _has_perm(request.admin_role, "*"):
        return jsonify({"status": False, "error": "Only SUPER_ADMIN can update Rotato providers."}), 403
    body = request.get_json() or {}
    pid = str(body.get("id", "")).strip()
    ok = update_provider_config(pid, active=body.get("active"), default_model=body.get("defaultModel"), priority=body.get("priority"))
    if not ok:
        return jsonify({"status": False, "error": "Unknown provider"}), 404
    _append_audit(request.admin_user["email"], request.admin_role, "rotato_provider_update", pid, "ok", body)
    return jsonify({"status": True, "providers": get_admin_snapshot()})


@admin_bp.route("/api/admin/rotato/test", methods=["POST"])
@require_admin("ai:read")
def admin_rotato_test():
    from rotato_client import call_provider, list_provider_models
    body = request.get_json() or {}
    pid = str(body.get("id", "groq")).strip()
    models = list_provider_models(pid, timeout_sec=6.0)
    txt, err, ms = call_provider(pid, "Reply OK.", task="fast_query", timeout_sec=6.0, max_tokens=16)
    _append_audit(request.admin_user["email"], request.admin_role, "rotato_provider_test", pid, "ok" if txt else "fail", {"latencyMs": ms, "error": err})
    return jsonify({"status": True, "id": pid, "ok": bool(txt), "latencyMs": ms, "error": err, "modelsCount": len(models), "sampleModels": models[:6]})


@admin_bp.route("/api/admin/ai", methods=["GET", "POST"])
@require_admin("ai:read")
def admin_ai_center():
    st = _load_state()
    if request.method == "GET":
        return jsonify({
            "status": True,
            "aiConfig": st["settings"]["aiConfig"],
            "killSwitch": st["settings"]["killSwitch"],
            "providers": [p for p in _discover_integrations(st) if p["kind"] == "AI"],
        })
    if not _has_perm(request.admin_role, "*"):
        return jsonify({"status": False, "error": "Only SUPER_ADMIN can update AI settings."}), 403
    body = request.get_json() or {}
    st["settings"]["aiConfig"].update({k: v for k, v in body.items() if k in st["settings"]["aiConfig"]})
    _save_state(st)
    _append_audit(request.admin_user["email"], request.admin_role, "ai_config_update", "aiConfig", "ok", body)
    return jsonify({"status": True, "aiConfig": st["settings"]["aiConfig"]})


@admin_bp.route("/api/admin/ai/test", methods=["POST"])
@require_admin("ai:read")
def admin_ai_test():
    body = request.get_json() or {}
    prompt = str(body.get("prompt", "Say OK in 3 words.")).strip()[:400]
    t0 = time.perf_counter()
    from ai_features import _call_gemini_json
    out = _call_gemini_json(prompt, timeout_sec=4.0)
    ms = int((time.perf_counter() - t0) * 1000)
    _append_audit(request.admin_user["email"], request.admin_role, "ai_playground_test", "gemini", "ok" if out else "empty", {"latencyMs": ms})
    return jsonify({"status": True, "latencyMs": ms, "response": out or "(No response — check provider quota or key)"})


@admin_bp.route("/api/admin/integrations", methods=["GET", "POST"])
@require_admin("overview")
def admin_integrations():
    st = _load_state()
    if request.method == "GET":
        return jsonify({"status": True, "integrations": _discover_integrations(st)})
    if not _has_perm(request.admin_role, "*"):
        return jsonify({"status": False, "error": "Only SUPER_ADMIN can modify integrations."}), 403
    body = request.get_json() or {}
    pid = str(body.get("id", "")).strip()
    if not pid:
        return jsonify({"status": False, "error": "id required"}), 400
    ov = st["integrations"].setdefault(pid, {})
    if "enabled" in body:
        ov["enabled"] = bool(body["enabled"])
    if "priority" in body:
        ov["priority"] = int(body["priority"])
    _save_state(st)
    _append_audit(request.admin_user["email"], request.admin_role, "integration_update", pid, "ok", ov)
    return jsonify({"status": True})


@admin_bp.route("/api/admin/integrations/test", methods=["POST"])
@require_admin("overview")
def admin_integrations_test():
    body = request.get_json() or {}
    pid = str(body.get("id", "")).strip()
    st = _load_state()
    t0 = time.perf_counter()
    ok = False
    detail = ""
    try:
        if pid == "gemini":
            key = os.environ.get("GEMINI_API_KEY", "").strip()
            r = requests.get(f"https://generativelanguage.googleapis.com/v1beta/models?key={key}", timeout=5)
            ok = r.status_code == 200
            detail = f"HTTP {r.status_code}"
        elif pid in ("groq", "sambanova", "cloudflare", "deepseek", "openrouter", "huggingface"):
            from ai_parallel import get_configured_providers
            prov = next((p for p in get_configured_providers() if p["name"] == pid), None)
            if prov:
                r = requests.get(f"{prov['base_url']}/models", headers={"Authorization": f"Bearer {prov['api_key']}"}, timeout=5)
                ok = r.status_code in (200, 404)
                detail = f"HTTP {r.status_code}"
            else:
                detail = "Not configured"
        elif pid == "jiosaavn_catalogue":
            from jiosaavn import search_for_song
            ok = bool(search_for_song("Arijit", False, True))
            detail = "Catalogue reachable"
        else:
            ok = True
            detail = "Configured"
    except Exception as e:
        detail = str(e)[:100]

    ms = int((time.perf_counter() - t0) * 1000)
    ov = st["integrations"].setdefault(pid, {})
    ov["lastCheckedAt"] = _now_iso()
    ov["lastLatencyMs"] = ms
    ov["lastOk"] = ok
    ov["requests"] = ov.get("requests", 0) + 1
    if not ok:
        ov["errors"] = ov.get("errors", 0) + 1
    _save_state(st)
    return jsonify({"status": True, "id": pid, "ok": ok, "latencyMs": ms, "detail": detail})


@admin_bp.route("/api/admin/cms", methods=["GET", "POST"])
@require_admin("cms")
def admin_cms():
    st = _load_state()
    if request.method == "GET":
        return jsonify({"status": True, "cms": st["cms"]})
    body = request.get_json() or {}
    for k in ("announcement", "heroTitle", "heroBannerUrl", "featuredSectionOrder", "featuredPlaylistIds", "scheduledAt"):
        if k in body:
            st["cms"][k] = body[k]
    st["cms"]["updatedAt"] = _now_iso()
    _save_state(st)
    _append_audit(request.admin_user["email"], request.admin_role, "cms_publish", "homepage", "ok")
    return jsonify({"status": True, "cms": st["cms"]})


@admin_bp.route("/api/admin/analytics", methods=["GET"])
@require_admin("analytics:read")
def admin_analytics():
    from ai_features import EVENTS_STORE_PATH
    events_store = {}
    if os.path.exists(EVENTS_STORE_PATH):
        try:
            events_store = json.loads(Path(EVENTS_STORE_PATH).read_text(encoding="utf-8")).get("users", {})
        except Exception:
            pass
    all_events = [e for arr in events_store.values() for e in arr]
    genres = Counter(e.get("genre", "Pop / Filmi") for e in all_events)
    langs = Counter(e.get("language", "Hindi") for e in all_events)
    artists = Counter(str(e.get("artist", "Unknown")).split(",")[0].strip() for e in all_events)
    return jsonify({
        "status": True,
        "totalEvents": len(all_events),
        "popularGenres": dict(genres.most_common(8)),
        "popularLanguages": dict(langs.most_common(8)),
        "topArtists": dict(artists.most_common(10)),
        "skipRate": None,
        "unavailableNote": "Skip-rate and device telemetry require client telemetry events not yet recorded.",
    })


@admin_bp.route("/api/admin/analytics/export", methods=["GET"])
@require_admin("analytics:export")
def admin_analytics_export():
    from ai_features import EVENTS_STORE_PATH
    events_store = {}
    if os.path.exists(EVENTS_STORE_PATH):
        events_store = json.loads(Path(EVENTS_STORE_PATH).read_text(encoding="utf-8")).get("users", {})
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["uid", "trackId", "title", "artist", "language", "genre", "timestamp"])
    for uid, arr in events_store.items():
        for e in arr:
            w.writerow([uid, e.get("trackId"), e.get("title"), e.get("artist"), e.get("language"), e.get("genre"), e.get("timestamp")])
    _append_audit(request.admin_user["email"], request.admin_role, "analytics_export_csv", "listening_events", "ok")
    return Response(buf.getvalue(), mimetype="text/csv", headers={"Content-Disposition": "attachment; filename=vibetunes_analytics.csv"})


@admin_bp.route("/api/admin/moderation", methods=["GET", "POST", "PATCH"])
@require_admin("moderation")
def admin_moderation():
    st = _load_state()
    if request.method == "GET":
        return jsonify({"status": True, "cases": st.get("moderation", [])})
    body = request.get_json() or {}
    if request.method == "POST":
        case = {
            "id": f"mod_{int(time.time())}",
            "type": body.get("type", "copyright"),
            "target": body.get("target", ""),
            "reason": body.get("reason", ""),
            "copyrightNotice": bool(body.get("copyrightNotice")),
            "status": "open",
            "notes": body.get("notes", ""),
            "createdAt": _now_iso(),
        }
        st["moderation"].insert(0, case)
        _save_state(st)
        _append_audit(request.admin_user["email"], request.admin_role, "moderation_create", case["id"], "ok")
        return jsonify({"status": True, "case": case})
    cid = str(body.get("id", ""))
    for c in st["moderation"]:
        if c["id"] == cid:
            if "status" in body:
                c["status"] = body["status"]
            if "notes" in body:
                c["notes"] = body["notes"]
            c["resolvedBy"] = request.admin_user["email"]
            _save_state(st)
            _append_audit(request.admin_user["email"], request.admin_role, "moderation_update", cid, "ok", {"status": c["status"]})
            return jsonify({"status": True, "case": c})
    return jsonify({"status": False, "error": "Case not found"}), 404


@admin_bp.route("/api/admin/settings", methods=["GET", "POST"])
@require_admin("overview")
def admin_settings():
    from server import FEED_CACHE, SEARCH_CACHE
    st = _load_state()
    if request.method == "GET":
        return jsonify({"status": True, "settings": st["settings"]})
    if not _has_perm(request.admin_role, "*"):
        return jsonify({"status": False, "error": "Only SUPER_ADMIN can update platform settings."}), 403
    body = request.get_json() or {}
    if body.get("clearCache"):
        SEARCH_CACHE.clear()
        FEED_CACHE.clear()
        _append_audit(request.admin_user["email"], request.admin_role, "cache_clear", "search_feed", "ok")
        return jsonify({"status": True, "message": "In-memory search & feed caches cleared."})
    for k in ("brandName", "registrationEnabled", "maintenanceMode", "defaultLanguage"):
        if k in body:
            st["settings"][k] = body[k]
    _save_state(st)
    _append_audit(request.admin_user["email"], request.admin_role, "platform_settings_update", "settings", "ok")
    return jsonify({"status": True, "settings": st["settings"]})


@admin_bp.route("/api/admin/kill-switch", methods=["POST"])
@require_admin("*")
def admin_kill_switch():
    st = _load_state()
    body = request.get_json() or {}
    key = str(body.get("feature", "")).strip()
    if key not in st["settings"]["killSwitch"]:
        return jsonify({"status": False, "error": "Invalid killSwitch key"}), 400
    st["settings"]["killSwitch"][key] = bool(body.get("disabled"))
    _save_state(st)
    _append_audit(request.admin_user["email"], request.admin_role, "kill_switch_toggle", key, "ok", {"disabled": st["settings"]["killSwitch"][key]})
    return jsonify({"status": True, "killSwitch": st["settings"]["killSwitch"]})


@admin_bp.route("/api/support", methods=["POST"])
def submit_support_message():
    body = request.get_json() or {}
    msg = str(body.get("message", "")).strip()
    if not msg:
        return jsonify({"status": False, "error": "Support message cannot be empty."}), 400
    tickets = []
    try:
        if os.path.exists(SUPPORT_STORE_PATH):
            tickets = json.loads(Path(SUPPORT_STORE_PATH).read_text(encoding="utf-8"))
    except Exception:
        tickets = []
    ticket = {
        "id": f"sup_{int(time.time() * 1000)}",
        "name": str(body.get("name", "Listener"))[:80],
        "email": str(body.get("email", ""))[:120],
        "subject": str(body.get("subject", "In-App Support"))[:120],
        "message": msg[:1500],
        "source": str(body.get("source", "web"))[:16],
        "status": "open",
        "adminReply": "",
        "createdAt": _now_iso(),
    }
    tickets.insert(0, ticket)
    try:
        Path(SUPPORT_STORE_PATH).write_text(json.dumps(tickets[:500], indent=2), encoding="utf-8")
    except Exception:
        pass
    return jsonify({"status": True, "id": ticket["id"]})


@admin_bp.route("/api/admin/support", methods=["GET", "PATCH"])
@require_admin("moderation")
def admin_support_inbox():
    tickets = []
    try:
        if os.path.exists(SUPPORT_STORE_PATH):
            tickets = json.loads(Path(SUPPORT_STORE_PATH).read_text(encoding="utf-8"))
    except Exception:
        tickets = []
    if request.method == "GET":
        return jsonify({"status": True, "tickets": tickets})
    body = request.get_json() or {}
    tid = str(body.get("id", "")).strip()
    for t in tickets:
        if t.get("id") == tid:
            if "status" in body:
                t["status"] = str(body["status"])
            if "adminReply" in body:
                t["adminReply"] = str(body["adminReply"])[:1000]
            t["handledBy"] = request.admin_user["email"]
            Path(SUPPORT_STORE_PATH).write_text(json.dumps(tickets[:500], indent=2), encoding="utf-8")
            _append_audit(request.admin_user["email"], request.admin_role, "support_ticket_update", tid, "ok", {"status": t["status"]})
            return jsonify({"status": True, "ticket": t})
    return jsonify({"status": False, "error": "Ticket not found"}), 404


@admin_bp.route("/api/admin/audit-logs", methods=["GET"])
@require_admin("overview")
def admin_audit_logs():
    logs = []
    if os.path.exists(AUDIT_LOG_PATH):
        with open(AUDIT_LOG_PATH, "r", encoding="utf-8") as f:
            logs = [json.loads(line) for line in f.read().splitlines()[-200:] if line.strip()]
    return jsonify({"status": True, "logs": list(reversed(logs))})
