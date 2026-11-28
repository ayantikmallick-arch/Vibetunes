import json
import math
import re
from concurrent.futures import ThreadPoolExecutor
import requests

import jiosaavn
import ytmusic_client

DEFAULT_WEIGHTS = {
    "energy": 1.25,
    "happiness": 1.20,
    "rhythm": 1.15,
    "acousticness": 0.90,
    "tempo": 0.85,
}

MOOD_VECTORS = {
    "energetic": [0.88, 0.72, 0.85, 0.15, 0.82],
    "workout": [0.94, 0.75, 0.88, 0.10, 0.88],
    "party": [0.90, 0.86, 0.92, 0.12, 0.84],
    "dance": [0.87, 0.82, 0.94, 0.14, 0.80],
    "happy": [0.76, 0.92, 0.78, 0.28, 0.70],
    "romantic": [0.42, 0.65, 0.50, 0.68, 0.45],
    "love": [0.45, 0.68, 0.52, 0.65, 0.46],
    "sad": [0.26, 0.18, 0.34, 0.78, 0.32],
    "heartbreak": [0.24, 0.15, 0.32, 0.80, 0.30],
    "chill": [0.38, 0.55, 0.52, 0.66, 0.42],
    "lofi": [0.30, 0.48, 0.55, 0.75, 0.38],
    "soulful": [0.40, 0.52, 0.46, 0.74, 0.40],
    "acoustic": [0.35, 0.54, 0.44, 0.88, 0.40],
    "hiphop": [0.78, 0.58, 0.88, 0.18, 0.68],
    "rock": [0.86, 0.54, 0.72, 0.18, 0.78],
    "devotional": [0.44, 0.62, 0.48, 0.72, 0.42],
}


def _norm_text(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def _clamp01(v, default=0.5) -> float:
    try:
        val = float(v)
        if math.isnan(val) or math.isinf(val):
            return default
        return max(0.0, min(1.0, val))
    except Exception:
        return default


def extract_mood_vector(title: str, artist: str = "", mood: str = "", raw_features: dict = None) -> list:
    """
    MoodTune-style 5D feature vector:
    [energy, happiness/valence, rhythm/danceability, acousticness, tempo_norm]
    """
    if isinstance(raw_features, dict) and any(k in raw_features for k in ("energy", "valence", "happiness", "danceability", "rhythm")):
        e = _clamp01(raw_features.get("energy", 0.55), 0.55)
        h = _clamp01(raw_features.get("happiness", raw_features.get("valence", 0.55)), 0.55)
        r = _clamp01(raw_features.get("rhythm", raw_features.get("danceability", 0.58)), 0.58)
        a = _clamp01(raw_features.get("acousticness", 0.40), 0.40)
        bpm = raw_features.get("tempo_bpm", raw_features.get("tempo", 108))
        try:
            t = _clamp01((float(bpm) - 60.0) / 120.0, 0.5)
        except Exception:
            t = 0.5
        return [e, h, r, a, t]

    hay = f"{title} {artist} {mood}".lower()
    matched = [vec for kw, vec in MOOD_VECTORS.items() if kw in hay]
    if matched:
        n = len(matched)
        return [sum(v[i] for v in matched) / n for i in range(5)]

    # Deterministic balanced baseline slightly nudged by remix/unplugged hints
    vec = [0.56, 0.56, 0.60, 0.45, 0.52]
    if any(k in hay for k in ("unplugged", "acoustic", "reprise", "slowed", "reverb")):
        vec = [0.34, 0.46, 0.42, 0.82, 0.36]
    elif any(k in hay for k in ("remix", "dj", "club", "mashup", "phonk", "bass")):
        vec = [0.90, 0.74, 0.92, 0.12, 0.84]
    return vec


def weighted_cosine_similarity(vec_a: list, vec_b: list, weights: dict = None) -> float:
    """SongSense-style weighted cosine similarity in [0, 1]."""
    w = weights or DEFAULT_WEIGHTS
    w_list = [
        float(w.get("energy", 1.25)),
        float(w.get("happiness", 1.20)),
        float(w.get("rhythm", 1.15)),
        float(w.get("acousticness", 0.90)),
        float(w.get("tempo", 0.85)),
    ]
    wa = [vec_a[i] * w_list[i] for i in range(5)]
    wb = [vec_b[i] * w_list[i] for i in range(5)]
    dot = sum(wa[i] * wb[i] for i in range(5))
    na = math.sqrt(sum(x * x for x in wa))
    nb = math.sqrt(sum(x * x for x in wb))
    if na <= 1e-9 or nb <= 1e-9:
        return 0.5
    return max(0.0, min(1.0, dot / (na * nb)))


def get_gemini_vibe_profile(title: str, artist: str, requested_mood: str, api_key: str) -> dict:
    """Calls Gemini AI to extract seed acoustic/mood features & 8 matching tracks."""
    if not api_key:
        return {"vibe": "", "seed_features": {}, "songs": []}

    models = ["gemini-2.5-flash", "gemini-2.0-flash", "gemini-flash-lite-latest"]
    mood_inst = (
        f"Prioritize the listener's requested mood '{requested_mood}' while staying faithful to the musical style. "
        if requested_mood else ""
    )
    prompt = (
        f"Act as a Spotify-grade music recommendation engine for '{title}' by '{artist}'. {mood_inst}"
        "1. Estimate the seed song's audio features in [0,1]: energy, happiness, rhythm, acousticness, and tempo_bpm (60-180), plus a 3-5 word vibe label and primary language.\n"
        "2. Suggest 8 real, popular songs (mix of same artist and closely matching artists in the same language/vibe) with their estimated energy, happiness, rhythm, acousticness, and tempo_bpm.\n"
        "Return STRICT valid JSON only, no markdown:\n"
        '{"vibe":"...","language":"...","seed_features":{"energy":0.6,"happiness":0.5,"rhythm":0.6,"acousticness":0.4,"tempo_bpm":110},'
        '"songs":[{"title":"...","artist":"...","energy":0.6,"happiness":0.5,"rhythm":0.6,"acousticness":0.4,"tempo_bpm":110}]}'
    )
    for model in models:
        try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
            resp = requests.post(
                url,
                json={"contents": [{"parts": [{"text": prompt}]}]},
                timeout=6,
            )
            if resp.status_code == 200:
                raw = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
                clean = re.sub(r"```(?:json)?", "", raw).strip()
                data = json.loads(clean)
                if isinstance(data, dict):
                    return data
        except Exception:
            continue
    return {"vibe": "", "seed_features": {}, "songs": []}


def get_reccobeats_candidates(title: str, clean_fn) -> list:
    """Queries ReccoBeats audio-feature recommendation API."""
    try:
        clean = clean_fn(title)
        s_resp = requests.get(
            f"https://api.reccobeats.com/v1/track/search?searchText={clean}",
            timeout=3.5,
        )
        if s_resp.status_code == 200:
            content = s_resp.json().get("content", [])
            if content:
                seed_id = content[0].get("id")
                r_resp = requests.get(
                    f"https://api.reccobeats.com/v1/track/recommendation?seeds={seed_id}&size=6",
                    timeout=3.5,
                )
                if r_resp.status_code == 200:
                    out = []
                    for t in r_resp.json().get("content", []):
                        artists = ", ".join(a.get("name", "") for a in t.get("artists", []) if a.get("name"))
                        if t.get("trackTitle"):
                            out.append({
                                "title": t.get("trackTitle"),
                                "artist": artists,
                                "energy": t.get("energy"),
                                "happiness": t.get("valence"),
                                "rhythm": t.get("danceability"),
                                "acousticness": t.get("acousticness"),
                                "tempo_bpm": t.get("tempo"),
                                "source": "reccobeats",
                            })
                    return out
    except Exception:
        pass
    return []


def _resolve_playable(candidate: dict) -> dict:
    """Resolves a ranked candidate into a playable JioSaavn/YTMusic track dict."""
    title = candidate.get("title", "")
    artist = candidate.get("artist", "")
    query = f"{title} {artist}".strip()
    if not query:
        return None
    try:
        results = jiosaavn.search_for_song(query, False, True)
        if results:
            for r in results[:3]:
                if r.get("media_url"):
                    r["vibe_score"] = candidate.get("vibe_score", 90)
                    r["mood_vector"] = candidate.get("mood_vector")
                    r["match_source"] = candidate.get("source", "vibe_engine")
                    return r
    except Exception:
        pass

    # Fallback to YTMusic videoId if JioSaavn had no stream
    if candidate.get("videoId"):
        return {
            "id": candidate["videoId"],
            "videoId": candidate["videoId"],
            "title": title,
            "song": title,
            "primary_artists": artist,
            "singers": artist,
            "image": candidate.get("image") or "/static/fallback_cover.svg",
            "duration": candidate.get("duration") or "",
            "media_url": "",
            "vibe_score": candidate.get("vibe_score", 88),
            "mood_vector": candidate.get("mood_vector"),
            "match_source": candidate.get("source", "embeat_radio"),
        }
    return None


def recommend_next_tracks(
    title: str,
    artist: str = "",
    mood: str = "",
    video_id: str = "",
    exclude_titles: set = None,
    weights: dict = None,
    gemini_api_key: str = "",
    clean_fn=None,
) -> dict:
    """
    Unified Gemini + Embeat (Up-Next co-occurrence) + SongSense (weighted cosine)
    + MoodTune (energy/happiness/rhythm) recommendation pipeline.
    """
    clean_fn = clean_fn or (lambda s: s)
    exclude_norm = {_norm_text(x) for x in (exclude_titles or set()) if x}
    seed_norm = _norm_text(clean_fn(title))
    if seed_norm:
        exclude_norm.add(seed_norm)
    seed_artists = {a.strip().lower() for a in re.split(r"[,&/]+", artist or "") if a.strip()}

    with ThreadPoolExecutor(max_workers=3) as pool:
        f_gemini = pool.submit(get_gemini_vibe_profile, title, artist, mood, gemini_api_key)
        f_embeat = pool.submit(ytmusic_client.get_up_next_recommendations, title, artist, video_id, 12)
        f_recco = pool.submit(get_reccobeats_candidates, title, clean_fn)

        gemini_data = f_gemini.result()
        embeat_list = f_embeat.result()
        recco_list = f_recco.result()

    seed_vec = extract_mood_vector(title, artist, mood, gemini_data.get("seed_features"))
    vibe_label = gemini_data.get("vibe") or (f"{mood.title()} & Melodic" if mood else "Spotify-Synced Acoustic Vibe")

    raw_pool = []
    for s in gemini_data.get("songs", []) or []:
        if isinstance(s, dict) and s.get("title"):
            s = dict(s)
            s.setdefault("source", "gemini")
            raw_pool.append(s)
    raw_pool.extend(embeat_list or [])
    raw_pool.extend(recco_list or [])

    if not raw_pool and artist:
        first_artist = artist.split(",")[0].strip()
        for yt_song in ytmusic_client.search_songs(f"{first_artist} top songs", limit=8):
            raw_pool.append({
                "title": yt_song.get("title", ""),
                "artist": yt_song.get("artist", ""),
                "videoId": yt_song.get("videoId", ""),
                "image": yt_song.get("image", ""),
                "duration": yt_song.get("duration", ""),
                "source": "artist_fallback",
            })

    # Deduplicate and rank using SongSense + MoodTune weighted cosine similarity
    dedup = {}
    for idx, item in enumerate(raw_pool):
        t_title = (item.get("title") or "").strip()
        t_artist = (item.get("artist") or "").strip()
        key = _norm_text(clean_fn(t_title))
        if not key or key in exclude_norm:
            continue

        cand_vec = extract_mood_vector(t_title, t_artist, mood, item)
        cos_sim = weighted_cosine_similarity(seed_vec, cand_vec, weights)

        # Source & artist affinity boosts
        src = item.get("source", "embeat_radio")
        src_bonus = {"gemini": 0.16, "embeat_radio": 0.15, "reccobeats": 0.13}.get(src, 0.08)
        # Preserve Embeat/Gemini ordering subtly for earlier co-occurring hits
        rank_decay = max(0.0, 0.05 - idx * 0.003)

        cand_artists = {a.strip().lower() for a in re.split(r"[,&/]+", t_artist) if a.strip()}
        artist_bonus = 0.06 if (seed_artists and cand_artists and (seed_artists & cand_artists)) else 0.0

        final_score = cos_sim + src_bonus + rank_decay + artist_bonus
        cand_entry = {
            **item,
            "vibe_score": int(round(min(99, max(62, final_score * 82)))),
            "mood_vector": {
                "energy": round(cand_vec[0], 2),
                "happiness": round(cand_vec[1], 2),
                "rhythm": round(cand_vec[2], 2),
                "acousticness": round(cand_vec[3], 2),
            },
            "_rank": final_score,
        }
        if key not in dedup or final_score > dedup[key]["_rank"]:
            dedup[key] = cand_entry

    ranked = sorted(dedup.values(), key=lambda x: x["_rank"], reverse=True)[:10]

    playable = []
    seen_ids = set()
    with ThreadPoolExecutor(max_workers=6) as pool:
        for resolved in pool.map(_resolve_playable, ranked):
            if not resolved:
                continue
            rid = str(resolved.get("id") or resolved.get("videoId") or "")
            if rid and rid in seen_ids:
                continue
            if rid:
                seen_ids.add(rid)
            playable.append(resolved)

    return {
        "status": True,
        "vibe": vibe_label,
        "engine": "gemini+embeat+songsense+moodtune",
        "seed_vector": {
            "energy": round(seed_vec[0], 2),
            "happiness": round(seed_vec[1], 2),
            "rhythm": round(seed_vec[2], 2),
            "acousticness": round(seed_vec[3], 2),
        },
        "recommendations": playable,
    }
