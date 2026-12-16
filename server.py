import os
import re
import sys
import json
import html
import random
import time
import math
import unicodedata
from difflib import SequenceMatcher
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from flask import Flask, request, jsonify, render_template
from flask_cors import CORS
import requests
try:
    from rapidfuzz import fuzz
except ImportError:
    fuzz = None

# Add repo to sys.path
REPO_DIR = Path(__file__).resolve().parent / "repo"
if str(REPO_DIR) not in sys.path:
    sys.path.insert(0, str(REPO_DIR))

import jiosaavn
from gaanapy import gaana_client
from musicbrainz import musicbrainz_client
import ytmusic_client
import vibe_engine

# In-memory high-speed cache
SEARCH_CACHE = {}
SUGGESTION_CACHE = {}
PROVIDER_SEARCH_PRIORITY = {"yt": 20.0, "jio": 4.0, "gaana": 3.0, "mb": 1.0}
FEED_CACHE = {}
LYRICS_CACHE = {}
CACHE_TTL = 300  # 5 minutes in-memory cache

BASE_DIR = Path(__file__).resolve().parent
_env_file = BASE_DIR / ".env"
if _env_file.exists():
    for _line in _env_file.read_text(encoding="utf-8").splitlines():
        _line = _line.strip()
        if _line and not _line.startswith("#") and "=" in _line:
            _k, _v = _line.split("=", 1)
            os.environ.setdefault(_k.strip(), _v.strip())
app = Flask(
    __name__,
    template_folder=str(BASE_DIR / "templates"),
    # Vercel serves public/ files from its CDN. Keep Flask's local static
    # handler for python server.py, but don't register it in production.
    static_folder=None if os.environ.get("VERCEL") else str(BASE_DIR / "static"),
)
app.secret_key = os.environ.get("SECRET", "vibetunes_ultra_session_key_8821")
app.config['TEMPLATES_AUTO_RELOAD'] = True
app.jinja_env.auto_reload = True
CORS(app, resources={r"/*": {"origins": "*"}})

from youtube_integration import yt_bp
app.register_blueprint(yt_bp)

from ai_features import ai_bp
app.register_blueprint(ai_bp)

from admin_control import admin_bp
app.register_blueprint(admin_bp)


@app.after_request
def ensure_universal_cors(response):
    response.headers["Access-Control-Allow-Origin"] = "*"
    response.headers["Access-Control-Allow-Headers"] = "Content-Type, Authorization"
    response.headers["Access-Control-Allow-Methods"] = "GET, POST, DELETE, OPTIONS"
    response.headers["Cross-Origin-Opener-Policy"] = "same-origin-allow-popups"
    return response

# Gemini API configuration (kept securely in backend)
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")
SEARCH_QUERY_CACHE = {}

# User playback state persistence file (use /tmp on read-only Vercel serverless filesystem)
_BUNDLED_SESSIONS_FILE = Path(__file__).resolve().parent / "user_sessions.json"
_TMP_SESSIONS_FILE = Path("/tmp/user_sessions.json")
USER_SESSIONS_FILE = _TMP_SESSIONS_FILE if os.environ.get("VERCEL") else _BUNDLED_SESSIONS_FILE

def load_user_sessions():
    for path in (USER_SESSIONS_FILE, _BUNDLED_SESSIONS_FILE):
        if path.exists():
            try:
                with open(path, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                continue
    return {}

def save_user_sessions(data):
    try:
        with open(USER_SESSIONS_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
    except Exception:
        try:
            with open(_TMP_SESSIONS_FILE, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
        except Exception as e:
            print("Error saving user sessions:", e)


def clean_track_name(name: str) -> str:
    """Clean track title for better search matching in lyric/reco databases."""
    if not name:
        return ""
    name = re.sub(r'\(From\s+[^)]+\)', '', name, flags=re.IGNORECASE)
    name = re.sub(r'\[From\s+[^\]]+\]', '', name, flags=re.IGNORECASE)
    name = re.sub(r'\(feat\.[^)]+\)', '', name, flags=re.IGNORECASE)
    name = re.sub(r'\(with\s+[^)]+\)', '', name, flags=re.IGNORECASE)
    name = re.sub(r'-\s*(Original|From|Soundtrack|Remix|Slowed|Lofi).*$', '', name, flags=re.IGNORECASE)
    return name.strip()


def correct_search_query(query: str) -> str:
    """Ask Gemini to correct likely typos without changing valid song queries."""
    if not GEMINI_API_KEY or len(query) < 4:
        return query
    cache_key = query.casefold()
    cached = SEARCH_QUERY_CACHE.get(cache_key)
    if cached and time.time() - cached[0] < CACHE_TTL:
        return cached[1]
    prompt = (
        "You normalize music search queries. Correct only clear spelling mistakes in song, artist, "
        "album, or soundtrack names. Preserve language, intent, and all already-correct words. "
        "If uncertain or already correct, return the input unchanged. Return only JSON: "
        '{"query":"..."}. Input: ' + json.dumps(query, ensure_ascii=False)
    )
    corrected = query
    try:
        url = "https://generativelanguage.googleapis.com/v1beta/models/gemini-flash-lite-latest:generateContent"
        response = requests.post(
            url, params={"key": GEMINI_API_KEY},
            json={"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"temperature": 0, "maxOutputTokens": 100}},
            timeout=3.5,
        )
        if response.ok:
            raw = response.json()["candidates"][0]["content"]["parts"][0]["text"]
            parsed = json.loads(re.sub(r"```(?:json)?|```", "", raw).strip())
            candidate = str(parsed.get("query", "")).strip()
            if candidate and len(candidate) <= max(100, len(query) * 3):
                corrected = candidate
    except Exception:
        pass
    SEARCH_QUERY_CACHE[cache_key] = (time.time(), corrected)
    return corrected


def parse_lrc(lrc_text: str):
    """Parse standard LRC synchronized lyrics into structured JSON with second timestamps."""
    lines = []
    if not lrc_text:
        return lines

    for line in lrc_text.splitlines():
        line = line.strip()
        match = re.match(r'^\[(\d+):(\d+(?:\.\d+)?)\](.*)', line)
        if match:
            minutes, seconds, text = match.groups()
            total_seconds = int(minutes) * 60 + float(seconds)
            text = text.strip()
            lines.append({
                "time": round(total_seconds, 2),
                "text": text if text else "..."
            })
    return lines


# ==========================================
# INTELLIGENT AI VIBE & PLAYLIST ENGINES
# ==========================================

def get_gemini_vibe(title: str, artist: str, requested_mood: str = ""):
    """
    Calls Gemini API to analyze the musical vibe of the song
    and suggest songs sharing that exact mood and emotion.
    """
    models = ["gemini-flash-lite-latest", "gemini-3.8-flash"]
    mood_instruction = (
        f"The listener wants the next song to fit this mood: '{requested_mood}'. Prioritize it while keeping a similar musical style. "
        if requested_mood else ""
    )
    prompt = (
        f"Analyze the song '{title}' by '{artist}'. {mood_instruction}"
        "1. Describe its sonic vibe and emotional mood in 3 to 5 words. "
        "2. Suggest 4 well-known songs matching the requested mood and musical style. "
        "Output strictly valid JSON with no markdown wrapping: "
        '{"vibe": "...", "songs": [{"title": "...", "artist": "..."}]}'
    )

    for m in models:
        try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent?key={GEMINI_API_KEY}"
            resp = requests.post(url, json={"contents": [{"parts": [{"text": prompt}]}]}, timeout=6)
            if resp.status_code == 200:
                raw = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
                clean = re.sub(r"```(?:json)?", "", raw).strip()
                data = json.loads(clean)
                return data
        except Exception:
            continue

    return {
        "vibe": "Acoustic, melodic, and soulful",
        "songs": []
    }


def get_reccobeats_recommendations(title: str):
    """
    Queries Reccobeats audio-feature recommendation API.
    """
    try:
        clean = clean_track_name(title)
        search_url = f"https://api.reccobeats.com/v1/track/search?searchText={clean}"
        s_resp = requests.get(search_url, timeout=4)
        if s_resp.status_code == 200:
            s_data = s_resp.json()
            content = s_data.get("content", [])
            if content and len(content) > 0:
                seed_id = content[0].get("id")
                reco_url = f"https://api.reccobeats.com/v1/track/recommendation?seeds={seed_id}&size=4"
                r_resp = requests.get(reco_url, timeout=4)
                if r_resp.status_code == 200:
                    r_data = r_resp.json()
                    results = []
                    for t in r_data.get("content", []):
                        artists = ", ".join(a["name"] for a in t.get("artists", []))
                        results.append({
                            "title": t.get("trackTitle"),
                            "artist": artists
                        })
                    return results
    except Exception:
        pass
    return []


# ==========================================
# PAGE ROUTES
# ==========================================

@app.route("/")
@app.route("/api")
@app.route("/api/index")
@app.route("/api/index.py")
def landing():
    """Landing Page for VibeTunes"""
    return render_template("landing.html")


@app.route("/apk-phone-auth")
def apk_phone_auth_page():
    """Phone.Email Mobile OTP Bridge Page for Android APK & iOS IPA"""
    return render_template("apk_phone_auth.html")


@app.route("/apk-google-auth")
def apk_google_auth_page():
    """Google OAuth Bridge Page for Android APK"""
    return render_template("apk_google_auth.html")


@app.route("/login")
def login_page():
    """Sign In & Registration Page"""
    return render_template("login.html")


@app.route("/verify-otp")
def verify_otp_page():
    """OTP Verification Page"""
    email = request.args.get("email", "")
    return render_template("verify_otp.html", email=email)


@app.route("/app")
@app.route("/api/app")
def app_player():
    """The Main VibeTunes Music Player Application"""
    return render_template("app.html")


@app.route("/privacy")
def privacy_page():
    """Public Privacy Policy for Web, Android APK & Google OAuth verification"""
    return render_template("privacy.html")


@app.route("/terms")
def terms_page():
    """Public Terms of Service for Web, Android APK & Google OAuth verification"""
    return render_template("terms.html")


# ==========================================
# INTELLIGENT PLAYLIST & VIBE APIS
# ==========================================

@app.route("/api/recommendations/vibe")
def recommendations_vibe():
    """
    Spotify-grade song matching engine combining Gemini AI, Embeat-style radio
    co-occurrence, SongSense weighted cosine similarity, and MoodTune vectors.
    """
    title = request.args.get("title", "").strip()
    artist = request.args.get("artist", "").strip()
    mood = request.args.get("mood", "").strip()[:80]
    video_id = request.args.get("videoId", "").strip()
    exclude_raw = request.args.get("exclude", "").strip()
    exclude_titles = {x.strip() for x in exclude_raw.split(",") if x.strip()} if exclude_raw else set()

    if not title:
        return jsonify({"status": False, "error": "Song title is required"}), 400

    weights = dict(vibe_engine.DEFAULT_WEIGHTS)
    for k, param in (("energy", "w_energy"), ("happiness", "w_happiness"), ("rhythm", "w_rhythm"), ("acousticness", "w_acousticness")):
        val = request.args.get(param)
        if val is not None:
            try:
                weights[k] = max(0.0, min(3.0, float(val)))
            except ValueError:
                pass

    result = vibe_engine.recommend_next_tracks(
        title=title,
        artist=artist,
        mood=mood,
        video_id=video_id,
        exclude_titles=exclude_titles,
        weights=weights,
        gemini_api_key=GEMINI_API_KEY,
        clean_fn=clean_track_name,
    )
    return jsonify(result)


@app.route("/api/playlists/curated")
def get_curated_playlists():
    """Returns the daily-rotated curated genre playlists with verified tracks."""
    curated_file = Path(__file__).resolve().parent / "curated_playlists.json"
    if curated_file.exists():
        try:
            with open(curated_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            return jsonify({"status": True, "playlists": data})
        except Exception as e:
            return jsonify({"status": False, "error": str(e)}), 500
    return jsonify({"status": False, "error": "Playlists database not found"}), 404


@app.route("/api/playlists/made-for-you", methods=["POST"])
def generate_made_for_you_playlists():
    """
    Intelligently analyzes the user's liked or recently listened songs.
    Suggests individual popular songs tailored to the listener's tastes,
    plus curated collection playlists.
    """
    data = request.get_json() or {}
    songs = data.get("songs", [])

    if not songs or len(songs) < 2:
        return jsonify({"status": False, "message": "Listen to or like at least 2 songs to generate recommendations."}), 200

    # Extract sample titles & artists
    song_summaries = []
    for s in songs[:8]:
        t = s.get("song") or s.get("title") or ""
        a = s.get("primary_artists") or s.get("singers") or ""
        if t:
            song_summaries.append(f"{t} by {a}")

    summary_str = "; ".join(song_summaries)

    prompt = (
        f"A music listener has enjoyed these tracks: {summary_str}. "
        f"Analyze their musical preferences (favorite artists, language, mood, genre). "
        f"1. Suggest 6 specific popular individual songs that this listener will love right now. "
        f"2. Suggest 2 custom playlists for them with title and brief description. "
        f"Output strictly valid JSON with no markdown wrapping: "
        f'{{"suggested_songs": [{{"title": "...", "artist": "..."}}], "playlists": [{{"title": "...", "description": "...", "songs": [{{"title": "...", "artist": "..."}}]}}]}}'
    )

    suggested_raw = []
    playlists_raw = []
    try:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-flash-lite-latest:generateContent?key={GEMINI_API_KEY}"
        resp = requests.post(url, json={"contents": [{"parts": [{"text": prompt}]}]}, timeout=7)
        if resp.status_code == 200:
            raw = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
            clean = re.sub(r"```(?:json)?", "", raw).strip()
            parsed = json.loads(clean)
            suggested_raw = parsed.get("suggested_songs", [])
            playlists_raw = parsed.get("playlists", [])
    except Exception as e:
        print("Recommendation generation error:", e)

    # Fallbacks if AI fails or returns empty
    if not suggested_raw:
        first_artist = songs[0].get("primary_artists") or songs[0].get("singers") or "Arijit Singh"
        clean_art = first_artist.split(",")[0].strip()
        suggested_raw = [
            {"title": "Tum Hi Ho", "artist": clean_art},
            {"title": "Kesariya", "artist": clean_art},
            {"title": "Raataan Lambiyan", "artist": "Jubin Nautiyal"},
            {"title": "Apna Bana Le", "artist": clean_art},
            {"title": "Heeriye", "artist": "Arijit Singh, Jasleen Royal"},
            {"title": "Chaleya", "artist": clean_art}
        ]

    # Resolve individual suggested songs via JioSaavn
    resolved_suggested_songs = []
    seen_ids = {s.get("id") for s in songs if s.get("id")}

    for s_item in suggested_raw:
        q = f"{s_item.get('title', '')} {s_item.get('artist', '')}".strip()
        if not q:
            continue
        try:
            res = jiosaavn.search_for_song(q, False, True)
            if res and len(res) > 0:
                top = res[0]
                if top.get("id") not in seen_ids and top.get("media_url"):
                    seen_ids.add(top.get("id"))
                    resolved_suggested_songs.append(top)
        except Exception:
            continue

    # Resolve playlists if available
    resolved_playlists = []
    for pl in playlists_raw:
        pl_songs = []
        for song_item in pl.get("songs", []):
            q = f"{song_item.get('title', '')} {song_item.get('artist', '')}".strip()
            try:
                res = jiosaavn.search_for_song(q, False, True)
                if res and len(res) > 0 and res[0].get("media_url"):
                    pl_songs.append(res[0])
            except Exception:
                continue

        if pl_songs:
            resolved_playlists.append({
                "title": pl.get("title"),
                "description": pl.get("description"),
                "cover": pl_songs[0].get("image") or "/static/fallback_cover.svg",
                "songs": pl_songs
            })

    return jsonify({
        "status": True,
        "suggested_songs": resolved_suggested_songs,
        "playlists": resolved_playlists
    })


@app.route("/api/songs/random-feed")
def get_random_feed():
    """
    Returns a rich, diversified random collection of songs across languages
    and genres concurrently at high speed.
    """
    cat = request.args.get("category", "").strip()
    now = time.time()
    
    # Check if category has freshly cached tracks
    if cat and cat not in ["Discover Songs", "Discover Mix", "Suggested Songs"]:
        if cat in FEED_CACHE:
            cached_time, cached_songs = FEED_CACHE[cat]
            if now - cached_time < CACHE_TTL:
                return jsonify({"status": True, "songs": cached_songs})
        chosen_queries = [cat, f"{cat} hits", f"{cat} popular"]
    else:
        query_pools = [
            "Arijit Singh", "Bollywood Romance", "Punjabi Hits", "English Pop", "Shubh", 
            "Diljit Dosanjh", "Indie Chill", "Bollywood Top 50", "Retro Classics", "Lofi Beats", 
            "Karan Aujla", "Anuv Jain", "Sidhu Moose Wala", "AP Dhillon", "Atif Aslam", 
            "Pritam Hits", "Armaan Malik", "Darshan Raval", "Badshah", "Yo Yo Honey Singh",
            "Taylor Swift", "The Weeknd", "Ed Sheeran", "Dua Lipa", "Post Malone", "Coldplay",
            "Bollywood Dance", "Hindi Acoustic", "Coke Studio", "Pakistani Hits"
        ]
        chosen_queries = random.sample(query_pools, min(4, len(query_pools)))

    all_tracks = []
    seen_ids = set()

    # Query all chosen queries concurrently in parallel
    with ThreadPoolExecutor(max_workers=min(4, len(chosen_queries))) as executor:
        futures = {executor.submit(jiosaavn.search_for_song, q, False, True): q for q in chosen_queries}
        for future in as_completed(futures):
            try:
                tracks = future.result() or []
                for track in tracks:
                    if track.get("id") not in seen_ids and track.get("media_url"):
                        seen_ids.add(track.get("id"))
                        all_tracks.append(track)
            except Exception:
                continue

    random.shuffle(all_tracks)
    final_songs = all_tracks[:20]

    if cat and cat not in ["Discover Songs", "Discover Mix", "Suggested Songs"] and final_songs:
        FEED_CACHE[cat] = (now, final_songs)

    return jsonify({
        "status": True,
        "songs": final_songs
    })


# ==========================================
# AUTH & USER STATE API
# ==========================================

@app.route("/api/auth/firebase-config")
def get_firebase_config():
    return jsonify({
        "apiKey": os.environ.get("FIREBASE_API_KEY", "AIzaSyDpGukNnPm-6RBq_fKpHb9vOYpJ05cgex8"),
        "authDomain": os.environ.get("FIREBASE_AUTH_DOMAIN", "vibetunes-fb6a7.firebaseapp.com"),
        "projectId": os.environ.get("FIREBASE_PROJECT_ID", "vibetunes-fb6a7"),
        "storageBucket": os.environ.get("FIREBASE_STORAGE_BUCKET", "vibetunes-fb6a7.firebasestorage.app"),
        "messagingSenderId": os.environ.get("FIREBASE_MESSAGING_SENDER_ID", "1097349828620"),
        "appId": os.environ.get("FIREBASE_APP_ID", "1:1097349828620:web:dcbfeb539fefa159e15e29"),
        "measurementId": os.environ.get("FIREBASE_MEASUREMENT_ID", "G-6EWGELYER4")
    })


RESEND_API_KEY = os.environ.get("RESEND_API_KEY", "")
OTP_STORE = {}
REGISTERED_EMAILS = set()


def _sign_otp_token(email: str, otp: str, exp: int) -> str:
    import hashlib
    import hmac
    msg = f"{email}:{otp}:{exp}".encode("utf-8")
    sig = hmac.new(str(app.secret_key).encode("utf-8"), msg, hashlib.sha256).hexdigest()
    return f"{exp}.{sig}"


def _verify_otp_token(email: str, otp: str, token: str) -> bool:
    import hashlib
    import hmac
    try:
        exp_str, sig = token.split(".", 1)
        exp = int(exp_str)
        if time.time() > exp:
            return False
        msg = f"{email}:{otp}:{exp}".encode("utf-8")
        expected = hmac.new(str(app.secret_key).encode("utf-8"), msg, hashlib.sha256).hexdigest()
        return hmac.compare_digest(sig, expected)
    except Exception:
        return False


@app.route("/api/auth/send-otp", methods=["POST"])
def send_otp():
    data = request.get_json() or {}
    email = data.get("email", "").strip().lower()
    if not email or "@" not in email:
        return jsonify({"status": False, "error": "Valid email is required"}), 400

    sessions = load_user_sessions()
    if email in REGISTERED_EMAILS or (email in sessions and sessions[email].get("verified")):
        return jsonify({"status": False, "error": "This email is already signed up. Please sign in instead."}), 409

    otp = str(random.randint(100000, 999999))
    exp = int(time.time()) + 600
    OTP_STORE[email] = {"otp": otp, "exp": exp}
    otp_token = _sign_otp_token(email, otp, exp)

    email_sent = False
    resend_err = ""
    if RESEND_API_KEY:
        try:
            r = requests.post(
                "https://api.resend.com/emails",
                headers={
                    "Authorization": f"Bearer {RESEND_API_KEY}",
                    "Content-Type": "application/json",
                },
                json={
                    "from": "VibeTunes <onboarding@resend.dev>",
                    "to": [email],
                    "subject": f"Your VibeTunes security code: {otp}",
                    "html": (
                        f"<div style='font-family:-apple-system,BlinkMacSystemFont,Segoe UI,Roboto,sans-serif;max-width:460px;padding:24px;color:#111827;'>"
                        f"<p style='font-size:15px;line-height:1.5;margin:0 0 16px;'>We received a request to verify your VibeTunes account. Use this code:</p>"
                        f"<div style='font-size:28px;font-weight:700;letter-spacing:4px;margin:0 0 16px;color:#000;'>{otp}</div>"
                        f"<p style='font-size:13px;color:#6b7280;margin:0;'>This code expires in 10 minutes. If you did not request it, you can safely ignore this email.</p>"
                        f"</div>"
                    ),
                },
                timeout=8,
            )
            if r.status_code in (200, 201):
                email_sent = True
            else:
                resend_err = r.text
        except Exception as e:
            resend_err = str(e)

    if not RESEND_API_KEY:
        return jsonify({"status": False, "error": "Email OTP requires RESEND_API_KEY in Vercel Environment Variables."}), 503
    if not email_sent:
        return jsonify({
            "status": False,
            "error": f"Could not send verification email via Resend: {resend_err or 'Unknown error'}"
        }), 502

    return jsonify({
        "status": True,
        "message": f"Verification code sent to {email}",
        "otp_token": otp_token
    })


@app.route("/api/auth/verify-otp", methods=["POST"])
def verify_otp():
    data = request.get_json() or {}
    email = data.get("email", "").strip().lower()
    otp = data.get("otp", "").strip()
    otp_token = data.get("otp_token", "").strip()

    if not email or not otp:
        return jsonify({"status": False, "error": "Email and OTP are required"}), 400

    valid = False
    if otp_token and _verify_otp_token(email, otp, otp_token):
        valid = True
    else:
        entry = OTP_STORE.get(email)
        if entry and entry["otp"] == otp and time.time() <= entry["exp"]:
            valid = True

    if valid:
        OTP_STORE.pop(email, None)
        REGISTERED_EMAILS.add(email)
        sessions = load_user_sessions()
        entry = sessions.get(email, {})
        entry["verified"] = True
        sessions[email] = entry
        save_user_sessions(sessions)
        name = email.split("@")[0].capitalize()
        return jsonify({
            "status": True,
            "user": {"email": email, "name": name, "loggedIn": True}
        })

    return jsonify({"status": False, "error": "Invalid or expired verification code."}), 400


@app.route("/api/auth/phone-email-verify", methods=["POST"])
def verify_phone_email():
    data = request.get_json() or {}
    user_json_url = (data.get("user_json_url") or "").strip()
    if not user_json_url.startswith("https://user.phone.email/"):
        return jsonify({"status": False, "error": "Invalid Phone.Email verification URL"}), 400

    try:
        r = requests.get(user_json_url, timeout=8)
        if r.status_code != 200:
            return jsonify({"status": False, "error": "Failed to fetch verified phone details"}), 502
        info = r.json()
    except Exception as e:
        return jsonify({"status": False, "error": f"Phone verification lookup failed: {e}"}), 502

    cc = str(info.get("user_country_code") or "").strip()
    num = str(info.get("user_phone_number") or "").strip()
    if not num:
        return jsonify({"status": False, "error": "Verified phone number missing in response"}), 400

    full_phone = f"{cc}{num}"
    first_name = str(info.get("user_first_name") or "").strip()
    last_name = str(info.get("user_last_name") or "").strip()
    display_name = f"{first_name} {last_name}".strip() or f"User {num[-4:]}"
    uid = f"phone_{re.sub(r'[^0-9]', '', full_phone)}"

    sessions = load_user_sessions()
    entry = sessions.get(uid, {})
    entry["verified"] = True
    entry["phone"] = full_phone
    entry["name"] = display_name
    sessions[uid] = entry
    save_user_sessions(sessions)

    return jsonify({
        "status": True,
        "user": {
            "uid": uid,
            "phone": full_phone,
            "email": full_phone,
            "name": display_name,
            "loggedIn": True
        }
    })


@app.route("/api/user/save-state", methods=["POST"])
def save_playback_state():
    data = request.get_json() or {}
    email = data.get("email", "").strip().lower()
    track = data.get("track")
    current_time = data.get("currentTime", 0)

    if not email or not track:
        return jsonify({"status": False, "error": "Email and track data required"}), 400

    sessions = load_user_sessions()
    if email not in sessions:
        sessions[email] = {}
    sessions[email]["track"] = track
    sessions[email]["currentTime"] = float(current_time)
    sessions[email]["updatedAt"] = request.headers.get("Date", "")
    save_user_sessions(sessions)
    return jsonify({"status": True, "message": "State saved successfully"})


@app.route("/api/user/get-state")
def get_playback_state():
    email = request.args.get("email", "").strip().lower()
    if not email:
        return jsonify({"status": False, "error": "Email is required"}), 400

    sessions = load_user_sessions()
    user_state = sessions.get(email)
    if user_state:
        return jsonify({"status": True, "state": user_state})
    return jsonify({"status": False, "message": "No previous state found"})


@app.route("/api/user/save-search", methods=["POST"])
def save_user_search():
    """Saves search query to signed-in user's persistent search history."""
    data = request.get_json() or {}
    email = data.get("email", "").strip().lower()
    query = data.get("query", "").strip()

    if not email or not query:
        return jsonify({"status": False, "error": "Email and query are required"}), 400

    sessions = load_user_sessions()
    if email not in sessions:
        sessions[email] = {}

    history = sessions[email].get("search_history", [])
    # Case-insensitive deduplication, prepend latest
    history = [q for q in history if q.lower() != query.lower()]
    history.insert(0, query)
    sessions[email]["search_history"] = history[:25]
    save_user_sessions(sessions)

    return jsonify({
        "status": True,
        "history": sessions[email]["search_history"]
    })


@app.route("/api/user/get-search-history")
def get_user_search_history():
    """Fetches persistent search history for signed-in user."""
    email = request.args.get("email", "").strip().lower()
    if not email:
        return jsonify({"status": False, "error": "Email is required"}), 400

    sessions = load_user_sessions()
    history = sessions.get(email, {}).get("search_history", [])
    return jsonify({"status": True, "history": history})


@app.route("/api/user/clear-search", methods=["POST"])
def clear_user_search():
    """Removes a specific search item or clears entire search history."""
    data = request.get_json() or {}
    email = data.get("email", "").strip().lower()
    query = data.get("query", "").strip()

    if not email:
        return jsonify({"status": False, "error": "Email is required"}), 400

    sessions = load_user_sessions()
    if email in sessions:
        if query:
            sessions[email]["search_history"] = [
                q for q in sessions[email].get("search_history", []) if q.lower() != query.lower()
            ]
        else:
            sessions[email]["search_history"] = []
        save_user_sessions(sessions)
        return jsonify({"status": True, "history": sessions[email].get("search_history", [])})

    return jsonify({"status": True, "history": []})


@app.route("/api/search/suggestions")
def search_suggestions():
    """
    Search all music catalogs concurrently and rank suggestions with the same
    relevance scoring used for full search results.
    """
    query = request.args.get("q", "").strip()
    if not query:
        return jsonify({"status": True, "suggestions": []})
    cache_key = query.casefold()
    cached = SUGGESTION_CACHE.get(cache_key)
    if cached and time.time() - cached[0] < 45:
        return jsonify({"status": True, "suggestions": cached[1]})

    def saavn_autocomplete():
        url = "https://www.jiosaavn.com/api.php"
        response = requests.get(url, params={
            "__call": "autocomplete.get", "_format": "json", "_marker": "0",
            "cc": "in", "includeMetaTags": "1", "query": query,
        }, headers={"User-Agent": "Mozilla/5.0"}, timeout=4)
        response.raise_for_status()
        songs = response.json().get("songs", {}).get("data", [])
        rows = []
        for item in songs:
            description = html.unescape(item.get("description", ""))
            artist = item.get("more_info", {}).get("primary_artists") or description
            rows.append({
                "id": item.get("id"),
                "song": re.sub(r"\(From\s+[^)]+\)", "", html.unescape(item.get("title", "")), flags=re.I).strip(),
                "primary_artists": html.unescape(artist),
                "image": item.get("image", "").replace("50x50", "500x500"),
                "_provider": "jio",
            })
        return rows

    # Keep typeahead light: the submitted full search still fans out to every
    # catalog, while autocomplete only waits on the two fastest music sources.
    providers = [
        ("jio", saavn_autocomplete),
        ("yt", lambda: ytmusic_client.search_songs(query, limit=8)),
    ]
    candidates = []
    executor = ThreadPoolExecutor(max_workers=len(providers))
    futures = {executor.submit(fetch): name for name, fetch in providers}
    try:
        for future in as_completed(futures, timeout=1.5):
            provider = futures[future]
            try:
                for rank, row in enumerate(future.result() or []):
                    if row:
                        candidate = dict(row)
                        candidate["_provider"] = provider
                        candidate["_provider_rank"] = rank
                        candidates.append(candidate)
            except Exception:
                continue
    except TimeoutError:
        pass
    finally:
        executor.shutdown(wait=False, cancel_futures=True)

    for candidate in candidates:
        candidate["_provider_bonus"] = PROVIDER_SEARCH_PRIORITY.get(candidate.get("_provider"), 0) + max(
            0, 2.0 - candidate.get("_provider_rank", 99) * 0.25
        )
    candidates.sort(key=lambda row: _score_track(row, query), reverse=True)

    suggestions = []
    seen = set()
    for item in candidates:
        title = (item.get("song") or item.get("title") or "").strip()
        artist = (item.get("primary_artists") or item.get("singers") or item.get("artist") or "").strip()
        identity = (_normalize_search_text(title), _normalize_search_text(artist))
        if not title or identity in seen or is_podcast_or_spoken(item):
            continue
        seen.add(identity)
        suggestions.append({
            "id": item.get("id"), "title": title, "artist": artist or "Artist",
            "image": item.get("image") or "/static/fallback_cover.svg",
        })
        if len(suggestions) == 8:
            break
    SUGGESTION_CACHE[cache_key] = (time.time(), suggestions)
    return jsonify({"status": True, "suggestions": suggestions})


# ==========================================
# JIOSAAVN CORE ENDPOINTS
# ==========================================

NON_MUSIC_KEYWORDS = [
    'podcast', 'shadowing', 'lesson', 'episode', 'audiobook',
    'meditation', 'spoken', 'lecture', 'satsang', 'katha',
    'motivation', 'church of nebula', 'spacewoman', 'hypnosis',
    'sound effect', 'white noise', 'sleep sound', 'binaural',
    'english shadowing', 'study with me', 'ambient noise',
    'karaoke', 'originally performed by', 'originally perfomed by',
    'instrumental version', 'piano instrumental', 'marimba instrumental',
    'zzang karaoke', 'cover songs collective', 'rock a bye',
    'lullaby', 'music box', 'ringtone', 'backing track', 'minus one'
]

def is_podcast_or_spoken(item):
    title = (item.get("song") or item.get("title") or "").lower()
    album = (item.get("album") or "").lower()
    artist = (item.get("primary_artists") or item.get("singers") or "").lower()
    for kw in NON_MUSIC_KEYWORDS:
        if kw in title or kw in album or kw in artist:
            return True
    try:
        dur = int(item.get("duration", 0))
        if dur > 660 or (0 < dur < 45):
            return True
    except:
        pass
    return False

def _normalize_search_text(value):
    """Normalize titles and artists for language-aware relevance matching."""
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(char for char in text if not unicodedata.combining(char))
    return " ".join(re.findall(r"[^\W_]+", text.casefold(), flags=re.UNICODE))


def _norm_tokens(s):
    return set(_normalize_search_text(s).split())

def _tracks_conflict_or_match(a, b):
    t1 = clean_track_name(a.get("song") or a.get("title") or "").lower()
    t2 = clean_track_name(b.get("song") or b.get("title") or "").lower()
    if not t1 or not t2 or t1 != t2:
        return False
    a1 = _norm_tokens(a.get("primary_artists") or a.get("singers") or a.get("artist") or "")
    a2 = _norm_tokens(b.get("primary_artists") or b.get("singers") or b.get("artist") or "")
    if not a1 or not a2:
        return True
    # Match if any artist token overlaps
    return len(a1 & a2) > 0

def _score_track(track, query):
    """Rank by query relevance first; availability and metadata break ties."""
    score = 0.0
    query_text = _normalize_search_text(query)
    query_tokens = set(query_text.split())
    title_text = _normalize_search_text(track.get("song") or track.get("title") or "")
    artist_text = _normalize_search_text(
        track.get("primary_artists") or track.get("singers") or track.get("artist") or ""
    )
    title_tokens = set(title_text.split())
    artist_tokens = set(artist_text.split())

    if query_text and (title_text or artist_text):
        # Fuzzy scoring catches spelling slips even when a provider returns the
        # candidate for the raw query. Gemini correction remains a separate,
        # optional expansion rather than a requirement for a usable result.
        if fuzz:
            similarity = max(
                fuzz.WRatio(query_text, title_text) if title_text else 0,
                fuzz.WRatio(query_text, artist_text) if artist_text else 0,
            )
        else:
            similarity = max(
                SequenceMatcher(None, query_text, title_text).ratio() * 100 if title_text else 0,
                SequenceMatcher(None, query_text, artist_text).ratio() * 100 if artist_text else 0,
            )
        score += max(0.0, similarity - 55.0) * 0.45

    if query_text and title_text:
        if title_text == query_text:
            score += 50.0
        elif title_text.startswith(query_text + " "):
            score += 36.0
        elif f" {query_text} " in f" {title_text} ":
            score += 26.0

    if query_text and artist_text:
        if artist_text == query_text:
            score += 42.0
        elif f" {query_text} " in f" {artist_text} ":
            score += 34.0

    if query_tokens:
        title_coverage = len(query_tokens & title_tokens) / len(query_tokens)
        artist_coverage = len(query_tokens & artist_tokens) / len(query_tokens)
        combined_coverage = len(query_tokens & (title_tokens | artist_tokens)) / len(query_tokens)
        score += title_coverage * 18.0
        score += artist_coverage * 14.0
        if combined_coverage == 1.0 and len(query_tokens) > 1:
            score += 12.0

    if track.get("media_url"):
        score += 1.5
    if track.get("image") and "fallback" not in track["image"]:
        score += 0.5
    try:
        popularity = max(0, int(track.get("play_count") or 0))
        if popularity > 0:
            score += min(45.0, math.log10(popularity + 1) * 4.8)
    except (TypeError, ValueError):
        pass
    try:
        score += float(track.get("_itunes_boost", 0))
    except (TypeError, ValueError):
        pass
    try:
        score += float(track.get("_provider_bonus", 0))
    except (TypeError, ValueError):
        pass
    score += min(max(track.get("_consensus", 0) - 1, 0), 4) * 0.8
    return score

def _fetch_itunes_popularity(query, limit=15):
    """Fast public chart-popularity oracle (ordered by Apple/iTunes popularity)."""
    try:
        r = requests.get(
            f"https://itunes.apple.com/search?term={requests.utils.quote(query)}&entity=song&limit={limit}",
            timeout=3.0,
        )
        if r.status_code == 200:
            items = r.json().get("results", [])
            out = []
            for idx, it in enumerate(items):
                t = (it.get("trackName") or "").strip()
                a = (it.get("artistName") or "").strip()
                if t and a:
                    out.append({
                        "title": t,
                        "artist": a,
                        "boost": max(2.0, (limit - idx) * 1.4),
                        "album": it.get("collectionName") or "",
                        "image": (it.get("artworkUrl100") or "").replace("100x100bb", "500x500bb"),
                    })
            return out
    except Exception:
        pass
    return []

@app.route("/song/")
def search():
    lyrics = request.args.get("lyrics", "false").lower() == "true"
    songdata = request.args.get("songdata", "true").lower() == "true"
    query = request.args.get("query", "").strip()

    if not query:
        return jsonify({"status": False, "error": "Query is required to search songs!"}), 400

    smart_search = request.args.get("smart", "true").lower() != "false"
    original_query = query
    corrected_query = correct_search_query(query) if smart_search else query
    query = corrected_query
    cache_key = f"{original_query.lower()}_{smart_search}_{lyrics}_{songdata}"
    now = time.time()
    if cache_key in SEARCH_CACHE:
        cached_time, cached_results = SEARCH_CACHE[cache_key]
        if now - cached_time < CACHE_TTL:
            return jsonify(cached_results)

    jio_results = []
    gaana_results = []
    yt_results = []
    mb_results = []

    # Simplify long full-song queries so multi-word titles never return 0 results
    clean_q = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", query)
    clean_q = re.sub(r"\b(full song|official video|official audio|lyrics|lyrical|4k|hd|video|audio|feat\.?|ft\.?)\b", " ", clean_q, flags=re.IGNORECASE)
    clean_q = re.sub(r"\s+", " ", clean_q).strip()
    q_words = clean_q.split()
    short_q = " ".join(q_words[:4]) if len(q_words) > 4 else (clean_q if clean_q.lower() != query.lower() else "")

    # Run all catalog & streaming sources simultaneously in parallel
    with ThreadPoolExecutor(max_workers=8) as executor:
        f_jio = executor.submit(lambda: jiosaavn.search_for_song(query, lyrics, songdata))
        f_gaana = executor.submit(lambda: gaana_client.search_songs(query, limit=12))
        f_yt = executor.submit(lambda: ytmusic_client.search_songs(query, limit=18))
        f_mb = executor.submit(lambda: musicbrainz_client.search_recordings(query, limit=8))
        f_jio_short = executor.submit(lambda: jiosaavn.search_for_song(short_q, lyrics, songdata)) if short_q else None
        f_yt_short = executor.submit(lambda: ytmusic_client.search_songs(short_q, limit=12)) if short_q else None
        f_jio_original = executor.submit(lambda: jiosaavn.search_for_song(original_query, lyrics, songdata)) if original_query.casefold() != query.casefold() else None
        f_yt_original = executor.submit(lambda: ytmusic_client.search_songs(original_query, limit=12)) if original_query.casefold() != query.casefold() else None

        for fut, target_name in ((f_jio, "jio"), (f_gaana, "gaana"), (f_yt, "yt"), (f_mb, "mb")):
            try:
                res = fut.result(timeout=6.0) or []
                if target_name == "jio":
                    jio_results = res
                elif target_name == "gaana":
                    gaana_results = res
                elif target_name == "yt":
                    yt_results = res
                elif target_name == "mb":
                    mb_results = res
            except Exception:
                pass

        try:
            itunes_popular = f_itunes.result(timeout=3.2) or []
        except Exception:
            itunes_popular = []

        if f_jio_short:
            try:
                jio_results = jio_results + (f_jio_short.result(timeout=4.0) or [])
            except Exception:
                pass
        if f_yt_short:
            try:
                yt_results = yt_results + (f_yt_short.result(timeout=4.0) or [])
            except Exception:
                pass
        for original_future, target in ((f_jio_original, "jio"), (f_yt_original, "yt")):
            if original_future:
                try:
                    extra = original_future.result(timeout=4.0) or []
                    if target == "jio":
                        jio_results.extend(extra)
                    else:
                        yt_results.extend(extra)
                except Exception:
                    pass

    merged = []
    provider_priority = PROVIDER_SEARCH_PRIORITY

    def merge_candidate(track, provider_name, provider_rank):
        if is_podcast_or_spoken(track):
            return
        title = (track.get("song") or track.get("title") or "").strip()
        if not title:
            return
        provider_bonus = provider_priority[provider_name] + max(0.0, 2.0 - provider_rank * 0.25)

        # Check for conflicting/matching existing entry
        for existing in merged:
            if _tracks_conflict_or_match(existing, track):
                existing["_consensus"] = existing.get("_consensus", 1) + 1
                existing["_provider_rank"] = min(existing.get("_provider_rank", provider_rank), provider_rank)
                existing["_provider_bonus"] = max(existing.get("_provider_bonus", 0), provider_bonus)
                # Prefer direct playable media_url
                if not existing.get("media_url") and track.get("media_url"):
                    existing["media_url"] = track["media_url"]
                # Enrich missing album, duration, year, or higher-quality cover
                if not existing.get("album") and track.get("album"):
                    existing["album"] = track["album"]
                if (not existing.get("duration") or str(existing.get("duration")) == "0") and track.get("duration"):
                    existing["duration"] = track["duration"]
                if not existing.get("year") and track.get("year"):
                    existing["year"] = track["year"]
                if (not existing.get("image") or "default" in existing["image"].lower()) and track.get("image"):
                    existing["image"] = track["image"]
                if not existing.get("language") and track.get("language"):
                    existing["language"] = track["language"]
                if not existing.get("videoId") and track.get("videoId"):
                    existing["videoId"] = track["videoId"]
                try:
                    ep = int(existing.get("play_count") or 0)
                    np_ = int(track.get("play_count") or 0)
                    if np_ > ep:
                        existing["play_count"] = np_
                except Exception:
                    pass
                return

        entry = dict(track)
        entry["_consensus"] = 1
        entry["_provider_rank"] = provider_rank
        entry["_provider_bonus"] = provider_bonus
        entry.pop("source", None)
        merged.append(entry)

    for provider_name, src_list in (("jio", jio_results), ("gaana", gaana_results), ("yt", yt_results), ("mb", mb_results)):
        for provider_rank, item in enumerate(src_list):
            merge_candidate(item, provider_name, provider_rank)

    ranking_queries = [query]
    if original_query.casefold() != query.casefold():
        ranking_queries.append(original_query)
    merged.sort(key=lambda t: max(_score_track(t, q) for q in ranking_queries), reverse=True)

    # Clean internal scoring field before returning
    final_results = []
    for t in merged[:45]:
        t.pop("_consensus", None)
        t.pop("_provider_rank", None)
        t.pop("_provider_bonus", None)
        t.pop("_itunes_boost", None)
        t.pop("source", None)
        final_results.append(t)

    if final_results:
        SEARCH_CACHE[cache_key] = (now, final_results)

    return jsonify(final_results)


@app.route("/song/get/")
def get_song():
    lyrics = request.args.get("lyrics", "false").lower() == "true"
    song_id = request.args.get("id", "").strip()

    if not song_id:
        return jsonify({"status": False, "error": "Song ID is required!"}), 400

    try:
        resp = jiosaavn.get_song(song_id, lyrics)
        if not resp:
            return jsonify({"status": False, "error": "Invalid Song ID or song not found!"}), 404
        return jsonify(resp)
    except Exception as e:
        return jsonify({"status": False, "error": str(e)}), 500


@app.route("/playlist/")
def playlist():
    lyrics = request.args.get("lyrics", "false").lower() == "true"
    query = request.args.get("query", "").strip()

    if not query:
        return jsonify({"status": False, "error": "Query or playlist URL is required!"}), 400

    try:
        p_id = jiosaavn.get_playlist_id(query)
        songs = jiosaavn.get_playlist(p_id, lyrics)
        return jsonify(songs)
    except Exception as e:
        return jsonify({"status": False, "error": str(e)}), 500


@app.route("/album/")
def album():
    lyrics = request.args.get("lyrics", "false").lower() == "true"
    query = request.args.get("query", "").strip()

    if not query:
        return jsonify({"status": False, "error": "Query or album URL is required!"}), 400

    try:
        a_id = jiosaavn.get_album_id(query)
        songs = jiosaavn.get_album(a_id, lyrics)
        return jsonify(songs)
    except Exception as e:
        return jsonify({"status": False, "error": str(e)}), 500


@app.route("/lyrics/")
def lyrics():
    query = request.args.get("query", "").strip()
    if not query:
        return jsonify({"status": False, "error": "Query or Song ID is required!"}), 400

    try:
        if "http" in query and "saavn" in query:
            song_id = jiosaavn.get_song_id(query)
            lyric_text = jiosaavn.get_lyrics(song_id)
        else:
            lyric_text = jiosaavn.get_lyrics(query)
        return jsonify({"status": True, "lyrics": lyric_text})
    except Exception as e:
        return jsonify({"status": False, "error": str(e)}), 500


@app.route("/api/lyrics/synced")
def get_synced_lyrics():
    title = request.args.get("title", "").strip()
    artist = request.args.get("artist", "").strip()
    duration = request.args.get("duration", "0").strip()
    song_id = request.args.get("id", "").strip()

    l_cache_key = f"{title.lower()}_{artist.lower()}"
    if l_cache_key in LYRICS_CACHE:
        return jsonify(LYRICS_CACHE[l_cache_key])

    cleaned_title = clean_track_name(title)
    first_artist = artist.split(",")[0].strip() if artist else ""

    headers = {"User-Agent": "VibeTunesApp/3.0"}

    # Race LRCLIB (exact + search), Lyrica, and JioSaavn simultaneously
    def _fetch_lrclib_get():
        try:
            params = {"track_name": cleaned_title or title}
            if first_artist:
                params["artist_name"] = first_artist
            if duration and duration.isdigit() and int(duration) > 0:
                params["duration"] = int(duration)
            res = requests.get("https://lrclib.net/api/get", params=params, headers=headers, timeout=3.5)
            if res.status_code == 200:
                data = res.json()
                if data.get("syncedLyrics"):
                    parsed = parse_lrc(data["syncedLyrics"])
                    if parsed:
                        return {"status": True, "synced": True, "source": "lrclib", "lines": parsed}
                if data.get("plainLyrics"):
                    return {"status": True, "synced": False, "source": "lrclib", "plain": data["plainLyrics"]}
        except Exception:
            pass
        return None

    def _fetch_lrclib_search():
        q = f"{cleaned_title} {first_artist}".strip() or title
        if not q:
            return None
        try:
            res = requests.get("https://lrclib.net/api/search", params={"q": q}, headers=headers, timeout=3.5)
            if res.status_code == 200 and isinstance(res.json(), list):
                results = res.json()
                for item in results:
                    if item.get("syncedLyrics"):
                        parsed = parse_lrc(item["syncedLyrics"])
                        if parsed:
                            return {"status": True, "synced": True, "source": "lrclib_search", "lines": parsed}
                for item in results:
                    if item.get("plainLyrics"):
                        return {"status": True, "synced": False, "source": "lrclib_search", "plain": item["plainLyrics"]}
        except Exception:
            pass
        return None

    def _fetch_lyrica():
        if not (cleaned_title or title):
            return None
        for url, params in (
            ("https://lyrica-api.vercel.app/lyrics", {"song": cleaned_title or title, "artist": first_artist}),
            (f"https://api.lyrics.ovh/v1/{requests.utils.quote(first_artist or 'unknown')}/{requests.utils.quote(cleaned_title or title)}", None),
        ):
            try:
                res = requests.get(url, params=params, headers=headers, timeout=3.5)
                if res.status_code == 200:
                    d = res.json() if res.content else {}
                    raw = d.get("syncedLyrics") or d.get("lrc") or d.get("lyrics") or (d.get("data") or {}).get("lyrics")
                    if isinstance(raw, str) and raw.strip():
                        parsed = parse_lrc(raw)
                        if parsed:
                            return {"status": True, "synced": True, "source": "lyrica", "lines": parsed}
                        return {"status": True, "synced": False, "source": "lyrica", "plain": raw.strip()}
            except Exception:
                continue
        return None

    def _fetch_jio():
        if not song_id:
            return None
        try:
            jio_lyric = jiosaavn.get_lyrics(song_id)
            if jio_lyric:
                return {"status": True, "synced": False, "source": "jiosaavn", "plain": jio_lyric.replace("<br>", "\n").replace("<br/>", "\n")}
        except Exception:
            pass
        return None

    best_plain = None
    with ThreadPoolExecutor(max_workers=4) as pool:
        futs = [pool.submit(fn) for fn in (_fetch_lrclib_get, _fetch_lrclib_search, _fetch_lyrica, _fetch_jio)]
        for fut in futs:
            try:
                r = fut.result(timeout=4.0)
                if r and r.get("synced"):
                    LYRICS_CACHE[l_cache_key] = r
                    return jsonify(r)
                if r and not best_plain:
                    best_plain = r
            except Exception:
                continue

    if best_plain:
        LYRICS_CACHE[l_cache_key] = best_plain
        return jsonify(best_plain)

    return jsonify({
        "status": False,
        "synced": False,
        "error": "No lyrics available for this song."
    }), 404


@app.errorhandler(404)
def handle_404(e):
    req_p = (request.path or "").rstrip("/")
    if req_p in ("", "/api/index", "/api/index.py", "/index.py", "/api"):
        return render_template("landing.html")
    if req_p in ("/app", "/api/app"):
        return render_template("app.html")
    return jsonify({
        "status": False,
        "error": "Not Found",
        "path": request.path,
        "url": request.url
    }), 404

import time as _vt_stream_time

STREAM_RESOLVE_CACHE = {}

def _extract_ytdlp_audio(video_id: str = "", query: str = "", target_title: str = "", target_artist: str = "", target_dur: int = 0) -> tuple:
    vid = (video_id or "").strip()
    caller_had_vid = bool(vid)
    best_hit_score = 120 if caller_had_vid else -100
    if not vid and (query or target_title):
        search_queries = [q for q in (query, target_title) if q and q.strip()]
        seen_q = set()
        for sq in search_queries:
            sq_low = sq.strip().lower()
            if sq_low in seen_q:
                continue
            seen_q.add(sq_low)
            try:
                yt_hits = ytmusic_client.search_songs(sq.strip(), limit=5) or []
                for hit in yt_hits:
                    h_vid = hit.get("videoId") or ""
                    if not h_vid:
                        continue
                    h_sc = _score_stream_match(
                        hit.get("title") or hit.get("song") or "",
                        hit.get("artist") or hit.get("primary_artists") or hit.get("singers") or "",
                        int(hit.get("duration") or 0) if str(hit.get("duration") or "").isdigit() else 0,
                        target_title or query,
                        target_artist,
                        target_dur,
                    )
                    if h_sc >= 70 and h_sc > best_hit_score:
                        best_hit_score = h_sc
                        vid = h_vid
                if vid:
                    break
            except Exception:
                pass

    if not vid:
        return ("", "", "no_matching_yt_hit", -100)

    try:
        import yt_dlp
    except Exception:
        return ("", vid, "yt_dlp_missing", best_hit_score)

    target_url = f"https://www.youtube.com/watch?v={vid}"
    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "skip_download": True,
        "ignore_no_formats_error": True,
        "socket_timeout": 2.5,
    }
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(target_url, download=False)
            if info and "entries" in info and info["entries"]:
                info = info["entries"][0]
            if not info:
                return ("", vid, "empty_info", -100)
            if not caller_had_vid and (target_title or query):
                info_sc = _score_stream_match(
                    info.get("track") or info.get("title") or "",
                    info.get("artist") or info.get("uploader") or info.get("channel") or "",
                    int(info.get("duration") or 0) if info.get("duration") else 0,
                    target_title or query,
                    target_artist,
                    target_dur,
                )
                final_sc = max(best_hit_score, info_sc)
                if final_sc < 70:
                    return ("", "", "yt_mismatch", final_sc)
            else:
                final_sc = best_hit_score
            direct_url = ""
            if isinstance(info.get("formats"), list):
                audio_fmts = [
                    f for f in info["formats"]
                    if f.get("url") and f.get("acodec") not in (None, "none") and "manifest" not in str(f.get("url", ""))
                ]
                audio_fmts.sort(
                    key=lambda f: (
                        1 if f.get("vcodec") in (None, "none") else 0,
                        1 if f.get("ext") in ("m4a", "mp4") else 0,
                        float(f.get("abr") or f.get("tbr") or 0),
                    ),
                    reverse=True,
                )
                if audio_fmts:
                    direct_url = audio_fmts[0]["url"]
            if not direct_url:
                direct_url = info.get("url") or ""
            return (direct_url, info.get("id") or vid, "", final_sc)
    except Exception as e:
        return ("", vid, str(e)[:200], best_hit_score)


_BAD_MODIFIERS = ("lofi", "slowed", "reverb", "remix", "karaoke", "instrumental", "cover", "8d", "mashup", "ringtone")

def _score_stream_match(cand_title: str, cand_artist: str, cand_dur: int, target_title: str, target_artist: str, target_dur: int) -> int:
    ct = clean_track_name(cand_title).lower().strip()
    tt = clean_track_name(target_title).lower().strip()
    if not ct or not tt:
        return -100
    ct_norm = re.sub(r"[^a-z0-9\s]", " ", ct).strip()
    ct_norm = re.sub(r"\s+", " ", ct_norm)
    tt_norm = re.sub(r"[^a-z0-9\s]", " ", tt).strip()
    tt_norm = re.sub(r"\s+", " ", tt_norm)
    if not ct_norm or not tt_norm:
        return -100

    score = 0
    if ct_norm == tt_norm:
        score += 100
    else:
        tt_words = [w for w in tt_norm.split() if len(w) > 1]
        ct_words = set(ct_norm.split())
        if tt_words and all(w in ct_words for w in tt_words):
            score += 75
        elif len(tt_norm) >= 6 and re.search(rf"\b{re.escape(tt_norm)}\b", ct_norm):
            score += 55
        elif len(ct_norm) >= 6 and len(ct_words) >= max(2, int(len(tt_words) * 0.7)) and re.search(rf"\b{re.escape(ct_norm)}\b", tt_norm):
            score += 50
        else:
            return -100

    for mod in _BAD_MODIFIERS:
        if mod in ct_norm and mod not in tt_norm:
            score -= 140

    ta_low = (target_artist or "").lower()
    ca_low = (cand_artist or "").lower()
    if ta_low and ta_low not in ("artist", "unknown artist", "various artists"):
        a_tokens = [w for w in re.findall(r"[a-z0-9]{2,}", ta_low) if w not in ("artist", "feat", "ft", "and", "the")]
        if a_tokens:
            hits = sum(1 for tok in a_tokens if tok in ca_low)
            if hits > 0:
                score += min(60, hits * 35)
            else:
                score -= 120

    if target_dur > 0 and cand_dur > 0:
        diff = abs(target_dur - cand_dur)
        if diff <= 5:
            score += 30
        elif diff <= 12:
            score += 10
        elif diff > 25:
            score -= 50

    return score


@app.route("/api/stream/resolve", methods=["GET", "POST"])
def resolve_playable_stream_api():
    payload = request.get_json(silent=True) or {}
    title = str(request.args.get("title") or payload.get("title") or "").strip()
    artist = str(request.args.get("artist") or payload.get("artist") or "").strip()
    video_id = str(request.args.get("videoId") or payload.get("videoId") or "").strip()
    query = str(request.args.get("query") or payload.get("query") or "").strip()
    try:
        target_dur = int(float(request.args.get("duration") or payload.get("duration") or 0))
    except Exception:
        target_dur = 0

    clean_t = clean_track_name(title)
    primary_a = artist.split(",")[0].strip() if artist else ""
    full_q = query or f"{clean_t or title} {primary_a}".strip()
    if not full_q and not video_id:
        return jsonify({"status": False, "error": "title, query, or videoId required"}), 400

    cache_key = f"{video_id}|{full_q.lower()}|{target_dur}"
    cached = STREAM_RESOLVE_CACHE.get(cache_key)
    if cached and (_vt_stream_time.time() - cached["ts"] < 1500):
        return jsonify({"status": True, **cached["data"]})

    def _pick_best_from_list(items, prov):
        best_item = None
        best_sc = 69
        for s in (items or []):
            u = s.get("media_url") or ""
            if not u:
                continue
            sc = _score_stream_match(
                s.get("song") or s.get("title") or "",
                s.get("primary_artists") or s.get("singers") or s.get("artist") or "",
                int(s.get("duration") or 0) if str(s.get("duration") or "").isdigit() else 0,
                title or full_q,
                artist,
                target_dur,
            )
            if sc > best_sc:
                best_sc = sc
                best_item = (prov, u, video_id, sc)
        return best_item

    yt_debug = {}
    def _from_yt():
        u, vid, err, sc = _extract_ytdlp_audio(video_id, full_q, title or full_q, artist, target_dur)
        yt_debug["vid"] = vid
        if err:
            yt_debug["err"] = err
        return ("ytmusic+yt-dlp", u, vid, sc) if u and sc >= 70 else None

    def _from_jio():
        try:
            res = jiosaavn.search_for_song(full_q, lyrics=False, songdata=True) or []
            return _pick_best_from_list(res, "jiosaavn")
        except Exception:
            return None

    def _from_jio_title():
        if not clean_t or clean_t.lower() == full_q.lower():
            return None
        try:
            res = jiosaavn.search_for_song(clean_t, lyrics=False, songdata=True) or []
            return _pick_best_from_list(res, "jiosaavn-title")
        except Exception:
            return None

    def _from_gaana():
        try:
            res = gaana_client.search_songs(full_q, limit=5) or []
            return _pick_best_from_list(res, "gaana")
        except Exception:
            return None

    # Phase 1: JioSaavn & Gaana first (lowest latency, zero YouTube overhead)
    best = None
    best_score = -1
    pool = ThreadPoolExecutor(max_workers=3)
    futs = [pool.submit(fn) for fn in (_from_jio, _from_gaana, _from_jio_title)]
    try:
        for fut in as_completed(futs, timeout=1.5):
            try:
                r = fut.result()
                if r and r[1] and r[3] > best_score:
                    prov, url, vid, sc = r
                    best_score = sc
                    best = {"media_url": url, "provider": prov, "videoId": vid, "isHls": ".m3u8" in url, "score": sc}
                    if sc >= 95:
                        break
            except Exception:
                continue
    except Exception:
        pass
    finally:
        pool.shutdown(wait=False, cancel_futures=True)

    if best:
        STREAM_RESOLVE_CACHE[cache_key] = {"ts": _vt_stream_time.time(), "data": best}
        return jsonify({"status": True, **best})

    # Phase 2: YouTube Music + yt-dlp fallback only when JioSaavn & Gaana have no match
    yt_res = _from_yt()
    if yt_res and yt_res[1]:
        prov, url, vid, sc = yt_res
        best = {"media_url": url, "provider": prov, "videoId": vid, "isHls": ".m3u8" in url, "score": sc}
        STREAM_RESOLVE_CACHE[cache_key] = {"ts": _vt_stream_time.time(), "data": best}
        return jsonify({"status": True, **best})

    fallback_vid = yt_debug.get("vid") or video_id
    if fallback_vid:
        res_vid = {"media_url": "", "provider": "ytmusic-embed", "videoId": fallback_vid, "isHls": False}
        STREAM_RESOLVE_CACHE[cache_key] = {"ts": _vt_stream_time.time(), "data": res_vid}
        return jsonify({"status": True, **res_vid})

    return jsonify({
        "status": False,
        "error": "No stream found",
        "videoId": "",
        "yt_err": yt_debug.get("err", "") if request.args.get("debug") else "",
    }), 404


@app.route("/api/health")
def health():
    return jsonify({"status": "ok", "app": "VibeTunes"})


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    print(f"\n==================================================")
    print(f" VibeTunes Web Server Running!")
    print(f" URL: http://127.0.0.1:{port}")
    print(f"==================================================\n")
    app.run(host="0.0.0.0", port=port, debug=False)
