import json
import os
import re
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone

import requests
from flask import Blueprint, jsonify, request

ai_bp = Blueprint("ai_features", __name__, url_prefix="/api/ai")

EVENTS_STORE_PATH = os.environ.get("VT_AI_EVENTS_PATH", "/tmp/vibetunes_ai_events.json")
FEEDBACK_STORE_PATH = os.environ.get("VT_AI_FEEDBACK_PATH", "/tmp/vibetunes_ai_feedback.json")
_DJ_PLAN_CACHE = {}
_DJ_CACHE_TTL = 180

MOOD_PRESETS = [
    "Happy", "Sad", "Nostalgic", "Romantic", "Energetic",
    "Peaceful", "Focus", "Melancholic", "Adventurous", "Late Night"
]


def _load_json(path: str, default: dict) -> dict:
    try:
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
    except Exception:
        pass
    return dict(default)


def _save_json(path: str, data: dict) -> None:
    try:
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f)
    except Exception:
        pass


def _get_optional_uid() -> str:
    auth_hdr = request.headers.get("Authorization", "")
    if auth_hdr.startswith("Bearer "):
        token = auth_hdr[7:].strip()
        try:
            from youtube_integration import _verify_firebase_id_token
            user = _verify_firebase_id_token(token)
            if user and user.get("uid"):
                return user["uid"]
        except Exception:
            pass
    return "guest"


def _call_gemini_json(prompt: str, timeout_sec: float = 4.5) -> str:
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if api_key:
        for model in ("gemini-flash-lite-latest", "gemini-2.5-flash"):
            try:
                r = requests.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}",
                    json={"contents": [{"parts": [{"text": prompt}]}]},
                    timeout=timeout_sec,
                )
                if r.status_code == 200:
                    data = r.json() if r.content else {}
                    txt = ((((data.get("candidates") or [{}])[0].get("content") or {}).get("parts") or [{}])[0].get("text") or "").strip()
                    if txt:
                        return txt
            except Exception:
                continue
    try:
        from ai_parallel import fast_ai_complete
        return fast_ai_complete(prompt, timeout_sec=2.5)
    except Exception:
        return ""


def _parse_json_array(raw_text: str) -> list:
    if not raw_text:
        return []
    m = re.search(r"\[.*\]", raw_text, re.S)
    if not m:
        return []
    try:
        arr = json.loads(m.group(0))
        return arr if isinstance(arr, list) else []
    except Exception:
        return []


def _call_groq_first(prompt: str, timeout_sec: float = 4.0, task: str = "mood_analysis") -> tuple[str, str]:
    """Route through central Rotato gateway first, falling back to direct Groq/Gemini."""
    try:
        from rotato_client import route_chat
        txt, used_provider = route_chat(prompt, task=task, timeout_sec=timeout_sec)
        if txt:
            return txt, f"rotato:{used_provider}"
    except Exception:
        pass

    groq_key = (os.environ.get("OPENAI_GROQ_API_KEYS") or os.environ.get("GROQ_API_KEY") or "").split(",")[0].strip()
    groq_url = (os.environ.get("OPENAI_GROQ_BASE_URL") or "https://api.groq.com/openai/v1").strip().rstrip("/")
    if groq_key:
        try:
            r = requests.post(
                f"{groq_url}/chat/completions",
                headers={"Authorization": f"Bearer {groq_key}", "Content-Type": "application/json"},
                json={
                    "model": os.environ.get("OPENAI_GROQ_MODEL", "llama-3.1-8b-instant"),
                    "messages": [{"role": "user", "content": prompt}],
                    "temperature": 0.3,
                    "max_tokens": 700,
                },
                timeout=timeout_sec,
            )
            if r.status_code == 200:
                choices = (r.json() or {}).get("choices") or []
                txt = ((choices[0].get("message") or {}).get("content") or "").strip() if choices else ""
                if txt:
                    return txt, "direct:groq"
        except Exception:
            pass
    gem = _call_gemini_json(prompt, timeout_sec=timeout_sec)
    return gem, ("direct:gemini" if gem else "fallback")


def _parse_dj_object(raw_text: str) -> dict:
    if not raw_text:
        return {}
    m_obj = re.search(r"\{.*\}", raw_text, re.S)
    if m_obj:
        try:
            obj = json.loads(m_obj.group(0))
            if isinstance(obj, dict) and isinstance(obj.get("tracks"), list):
                return obj
        except Exception:
            pass
    arr = _parse_json_array(raw_text)
    return {"tracks": arr} if arr else {}


def _infer_mood_from_prompt(text: str) -> str:
    t = (text or "").lower()
    if any(k in t for k in ("nostalg", "old", "childhood", "90s", "2000s", "retro", "memory")):
        return "Nostalgic"
    if any(k in t for k in ("sad", "cry", "heartbreak", "lonely", "miss", "pain", "melanchol")):
        return "Melancholic"
    if any(k in t for k in ("rain", "peace", "calm", "sleep", "relax", "lofi", "chill", "quiet")):
        return "Peaceful"
    if any(k in t for k in ("gym", "workout", "party", "run", "hype", "energy", "energetic", "pump")):
        return "Energetic"
    if any(k in t for k in ("love", "romantic", "date", "crush", "heart")):
        return "Romantic"
    if any(k in t for k in ("study", "focus", "work", "code", "deep")):
        return "Focus"
    if any(k in t for k in ("night", "midnight", "drive", "late")):
        return "Late Night"
    if any(k in t for k in ("mountain", "travel", "road", "trip", "adventure")):
        return "Adventurous"
    return "Feel-Good"
def _infer_mood_from_track(track: dict) -> str:
    text = f"{track.get('title', '')} {track.get('album', '')} {track.get('genre', '')}".lower()
    if any(k in text for k in ("lofi", "lo-fi", "chill", "ambient", "acoustic", "rain")):
        return "Peaceful"
    if any(k in text for k in ("party", "dance", "club", "bass", "remix", "workout", "dj")):
        return "Energetic"
    if any(k in text for k in ("sad", "dard", "bewafa", "broken", "judai", "alone", "hurt")):
        return "Melancholic"
    if any(k in text for k in ("love", "ishq", "pyar", "mohabbat", "romance", "dil")):
        return "Romantic"
    if any(k in text for k in ("90s", "retro", "classic", "old", "yaad")):
        return "Nostalgic"
    return "Happy"


@ai_bp.route("/mood-dj", methods=["POST"])
def ai_mood_dj():
    from jiosaavn import search_for_song

    uid = _get_optional_uid()
    body = request.get_json() or {}
    prompt_text = str(body.get("prompt", "")).strip()
    mood_preset = str(body.get("moodPreset", "")).strip()
    recent_ids = set(str(x) for x in (body.get("recentTrackIds") or []))
    liked_tracks = body.get("likedTracks") or []
    skipped_tracks = body.get("skippedTracks") or []
    languages = body.get("languages") or []
    energy_step = str(body.get("energyStep", "balanced")).strip()

    if not prompt_text and not mood_preset:
        return jsonify({"status": False, "error": "Provide a mood prompt or select a mood preset."}), 400

    fb_store = _load_json(FEEDBACK_STORE_PATH, {"users": {}}).get("users", {}).get(uid, {})
    disliked_ids = set(fb_store.get("dislikedIds", [])) | set(str(x.get("id", x) if isinstance(x, dict) else x) for x in skipped_tracks)
    liked_artists = [str(t.get("artist") or t.get("primary_artists") or "") for t in liked_tracks[:8] if isinstance(t, dict)]

    cache_key = f"{mood_preset.lower()}|{prompt_text.lower()}|{','.join(languages)}|{energy_step}"
    cached = _DJ_PLAN_CACHE.get(cache_key)
    ai_used = False
    inferred_mood = mood_preset or _infer_mood_from_prompt(prompt_text)
    energy_arc = "Balanced"
    plan = []

    if cached and time.time() - cached[0] < _DJ_CACHE_TTL:
        cached_obj = cached[1]
        plan = cached_obj.get("tracks", []) if isinstance(cached_obj, dict) else cached_obj
        inferred_mood = cached_obj.get("inferredMood", inferred_mood) if isinstance(cached_obj, dict) else inferred_mood
        energy_arc = cached_obj.get("energyArc", energy_arc) if isinstance(cached_obj, dict) else energy_arc
        ai_used = True
    else:
        ai_prompt = (
            "You are VibeTunes Mood DJ. Infer the best mood and energy arc from the user's request, "
            "and return ONLY valid JSON: "
            "{\"inferredMood\":\"1-2 words\",\"energyArc\":\"e.g. Warm -> Uplifting\",\"tracks\":[{\"query\":\"song title artist\",\"reason\":\"concise 1-sentence reason\"}]}\n"
            f"User request: {prompt_text or mood_preset}\n"
            f"Preferred languages: {', '.join(languages) if languages else 'Hindi, English, Punjabi'}\n"
            f"Liked artists context: {', '.join(a for a in liked_artists if a) or 'varied'}\n"
            "Provide 7 real, popular, searchable song queries."
        )
        raw_ai, provider_used = _call_groq_first(ai_prompt, timeout_sec=4.5, task="playlist_generation")
        parsed_obj = _parse_dj_object(raw_ai)
        plan = parsed_obj.get("tracks") or []
        if plan:
            ai_used = True
            inferred_mood = str(parsed_obj.get("inferredMood") or inferred_mood).strip()
            energy_arc = str(parsed_obj.get("energyArc") or energy_arc).strip()
            _DJ_PLAN_CACHE[cache_key] = (time.time(), {"inferredMood": inferred_mood, "energyArc": energy_arc, "tracks": plan})

    if not plan:
        seed = f"{mood_preset} {prompt_text}".strip()
        plan = [
            {"query": f"{seed} top songs", "reason": f"Selected to match your {mood_preset or 'requested'} vibe."},
            {"query": f"{seed} acoustic", "reason": "Matches the emotional texture and tempo of your request."},
            {"query": f"{seed} hindi hits", "reason": "Blends familiar melodic vocals with your mood."},
            {"query": f"{seed} chill mix", "reason": "Smooth transition track for continuous listening."},
            {"query": f"{seed} indie", "reason": "Fresh discovery aligned with your current mood."},
        ]

    resolved_tracks = []
    seen_ids = set(recent_ids) | disliked_ids

    def _resolve_item(item: dict):
        q = str(item.get("query", "")).strip()
        if not q:
            return None
        try:
            hits = search_for_song(q, False, True) or []
        except Exception:
            hits = []
        for h in hits:
            hid = str(h.get("id") or "")
            if not hid or hid in seen_ids or not h.get("media_url"):
                continue
            return {
                **h,
                "aiReason": str(item.get("reason") or f"Recommended for your {mood_preset or 'custom'} mood."),
            }
        return None

    with ThreadPoolExecutor(max_workers=min(8, max(1, len(plan)))) as pool:
        futs = [pool.submit(_resolve_item, it) for it in plan[:8]]
        for fut in as_completed(futs):
            try:
                tr = fut.result()
                if tr and str(tr.get("id")) not in seen_ids:
                    seen_ids.add(str(tr.get("id")))
                    resolved_tracks.append(tr)
            except Exception:
                continue

    return jsonify({
        "status": True,
        "aiPowered": ai_used,
        "providerUsed": locals().get("provider_used", "cache"),
        "mood": inferred_mood,
        "energyArc": energy_arc,
        "prompt": prompt_text,
        "tracks": resolved_tracks,
    })


@ai_bp.route("/mood-dj/feedback", methods=["POST"])
def ai_mood_feedback():
    uid = _get_optional_uid()
    body = request.get_json() or {}
    track_id = str(body.get("trackId", "")).strip()
    action = str(body.get("action", "")).strip().lower()
    if not track_id or action not in ("like", "dislike", "skip"):
        return jsonify({"status": False, "error": "trackId and valid action required"}), 400

    store = _load_json(FEEDBACK_STORE_PATH, {"users": {}})
    u = store.setdefault("users", {}).setdefault(uid, {"likedIds": [], "dislikedIds": []})
    if action == "like" and track_id not in u["likedIds"]:
        u["likedIds"].append(track_id)
        u["likedIds"] = u["likedIds"][-200:]
    elif action in ("dislike", "skip") and track_id not in u["dislikedIds"]:
        u["dislikedIds"].append(track_id)
        u["dislikedIds"] = u["dislikedIds"][-200:]
    _save_json(FEEDBACK_STORE_PATH, store)
    return jsonify({"status": True, "action": action, "trackId": track_id})


@ai_bp.route("/events", methods=["POST"])
def record_listening_event():
    uid = _get_optional_uid()
    body = request.get_json() or {}
    event_id = str(body.get("eventId", "")).strip()
    track_id = str(body.get("trackId", "")).strip()
    if not track_id:
        return jsonify({"status": False, "error": "trackId required"}), 400

    now_ms = int(time.time() * 1000)
    if not event_id:
        event_id = f"{track_id}_{now_ms // 60000}"

    store = _load_json(EVENTS_STORE_PATH, {"users": {}})
    events = store.setdefault("users", {}).setdefault(uid, [])
    if any(e.get("eventId") == event_id for e in events):
        return jsonify({"status": True, "deduplicated": True})

    events.append({
        "eventId": event_id,
        "trackId": track_id,
        "title": str(body.get("title", "Unknown"))[:120],
        "artist": str(body.get("artist", "Unknown"))[:120],
        "album": str(body.get("album", ""))[:120],
        "language": str(body.get("language", "Hindi")).title(),
        "genre": str(body.get("genre", "Pop / Filmi")),
        "mood": str(body.get("mood") or _infer_mood_from_track(body)),
        "year": str(body.get("year", ""))[:4],
        "timestamp": int(body.get("timestamp") or now_ms),
    })
    store["users"][uid] = events[-1500:]
    _save_json(EVENTS_STORE_PATH, store)
    return jsonify({"status": True, "eventId": event_id})


def _classify_personality(stats: dict) -> tuple[str, str]:
    moods = stats.get("moodDistribution") or {}
    genres = stats.get("genreDistribution") or {}
    langs = stats.get("languageDistribution") or {}
    disc_ratio = stats.get("discoveryRatio", 0.5)
    night_share = stats.get("nightListeningShare", 0.0)
    top_mood = max(moods, key=moods.get) if moods else "Happy"

    if night_share >= 0.30 or top_mood in ("Peaceful", "Late Night"):
        return "The Night Listener", "High share of late-night or calm, atmospheric sessions."
    if len(genres) >= 3 and len(langs) >= 2 and disc_ratio >= 0.55:
        return "The Genre Explorer", "High discovery ratio across multiple genres and languages."
    if top_mood in ("Melancholic", "Romantic") and disc_ratio >= 0.45:
        return "The Emotional Explorer", "Strong affinity for expressive, emotional tracks balanced with new discoveries."
    if top_mood == "Nostalgic":
        return "The Nostalgia Collector", "Consistent preference for classic eras and nostalgic melodies."
    if top_mood == "Energetic":
        return "The Rhythm Seeker", "Dominated by high-energy, upbeat, and rhythmic tracks."
    return "The Melodic Soul", "Steady focus on melodic vocals and familiar comfort favourites."


@ai_bp.route("/personality-dna", methods=["POST"])
def ai_personality_dna():
    uid = _get_optional_uid()
    body = request.get_json() or {}
    time_range = str(body.get("range", "all")).strip().lower()
    client_events = body.get("events") or []

    server_events = _load_json(EVENTS_STORE_PATH, {"users": {}}).get("users", {}).get(uid, [])
    merged_by_id = {}
    for ev in server_events + (client_events if isinstance(client_events, list) else []):
        if not isinstance(ev, dict) or not ev.get("trackId"):
            continue
        eid = str(ev.get("eventId") or f"{ev.get('trackId')}_{int(ev.get('timestamp', 0)) // 60000}")
        merged_by_id[eid] = ev

    now_ms = int(time.time() * 1000)
    cutoffs = {
        "7d": now_ms - 7 * 86400 * 1000,
        "30d": now_ms - 30 * 86400 * 1000,
        "6m": now_ms - 180 * 86400 * 1000,
        "all": 0,
    }
    cutoff = cutoffs.get(time_range, 0)
    filtered = [e for e in merged_by_id.values() if int(e.get("timestamp") or now_ms) >= cutoff]
    filtered.sort(key=lambda x: int(x.get("timestamp") or 0))

    if not filtered:
        return jsonify({
            "status": True,
            "hasData": False,
            "range": time_range,
            "message": "Play a few songs first to unlock your Music Personality DNA.",
        })

    artist_c = Counter()
    song_c = Counter()
    song_meta = {}
    genre_c = Counter()
    lang_c = Counter()
    mood_c = Counter()
    period_c = Counter()
    activity_c = Counter()
    night_plays = 0

    for e in filtered:
        artist = str(e.get("artist") or "Unknown").split(",")[0].strip() or "Unknown"
        tid = str(e.get("trackId"))
        title = str(e.get("title") or "Untitled")
        artist_c[artist] += 1
        song_c[tid] += 1
        song_meta[tid] = {"trackId": tid, "title": title, "artist": artist}
        genre_c[str(e.get("genre") or "Pop / Filmi")] += 1
        lang_c[str(e.get("language") or "Hindi")] += 1
        mood_c[str(e.get("mood") or _infer_mood_from_track(e))] += 1
        yr = str(e.get("year") or "")
        if yr.isdigit() and len(yr) == 4:
            decade = f"{(int(yr) // 10) * 10}s"
            period_c[decade] += 1
        ts = int(e.get("timestamp") or now_ms) / 1000.0
        dt = datetime.fromtimestamp(ts, tz=timezone.utc)
        activity_c[dt.strftime("%Y-%m-%d")] += 1
        if dt.hour >= 22 or dt.hour <= 4:
            night_plays += 1

    total = len(filtered)
    discovery_ratio = round(len(song_c) / max(1, total), 2)
    stats = {
        "totalPlays": total,
        "uniqueTracks": len(song_c),
        "uniqueArtists": len(artist_c),
        "discoveryRatio": discovery_ratio,
        "familiarRatio": round(1.0 - discovery_ratio, 2),
        "nightListeningShare": round(night_plays / max(1, total), 2),
        "topArtists": [{"name": k, "plays": v} for k, v in artist_c.most_common(5)],
        "topSongs": [{**song_meta[k], "plays": v} for k, v in song_c.most_common(5)],
        "genreDistribution": dict(genre_c.most_common(6)),
        "languageDistribution": dict(lang_c.most_common(6)),
        "moodDistribution": dict(mood_c.most_common(6)),
        "favouritePeriods": dict(period_c.most_common(5)),
        "activityOverTime": [{"date": d, "plays": c} for d, c in sorted(activity_c.items())[-14:]],
        "newlyDiscoveredArtists": [k for k, v in artist_c.items() if v == 1][:6],
    }

    personality_name, criteria = _classify_personality(stats)
    ai_desc = ""
    raw_desc = _call_gemini_json(
        f"Write a concise 2-sentence Music Personality DNA summary for a listener classified as '{personality_name}'. "
        f"Measured stats: totalPlays={total}, topArtists={[a['name'] for a in stats['topArtists'][:3]]}, "
        f"languages={list(stats['languageDistribution'].keys())[:3]}, moods={list(stats['moodDistribution'].keys())[:3]}, "
        f"discoveryRatio={discovery_ratio}. Do not invent numbers or artists not listed.",
        timeout_sec=3.0,
    )
    if raw_desc:
        ai_desc = raw_desc.replace('"', "").strip()
    if not ai_desc:
        top_a = ", ".join(a["name"] for a in stats["topArtists"][:2]) or "your favourite artists"
        top_l = next(iter(stats["languageDistribution"]), "diverse")
        ai_desc = f"Your music personality is {personality_name}. Across {total} plays, you gravitate toward {top_l} tracks from artists like {top_a} with a {int(discovery_ratio * 100)}% discovery rate."

    return jsonify({
        "status": True,
        "hasData": True,
        "range": time_range,
        "personality": {
            "title": personality_name,
            "criteria": criteria,
            "aiDescription": ai_desc,
        },
        "measuredStats": stats,
    })
