import re
import threading
from ytmusicapi import YTMusic

_yt_instance = None
_yt_lock = threading.Lock()


def get_ytmusic():
    global _yt_instance
    if _yt_instance is None:
        with _yt_lock:
            if _yt_instance is None:
                _yt_instance = YTMusic()
    return _yt_instance


def _upgrade_thumb(thumbnails):
    if not thumbnails or not isinstance(thumbnails, list):
        return ""
    url = thumbnails[-1].get("url", "")
    if not url:
        return ""
    url = re.sub(r"=w\d+-h\d+", "=w544-h544", url)
    return url


def _parse_views(v):
    if not v:
        return 0
    s = str(v).strip().upper().replace(",", "")
    m = re.match(r"([0-9.]+)\s*([KMB]?)", s)
    if not m:
        return 0
    num = float(m.group(1))
    suf = m.group(2)
    mult = {"K": 1_000, "M": 1_000_000, "B": 1_000_000_000}.get(suf, 1)
    return int(num * mult)

def _parse_yt_items(raw):
    results = []
    seen_vids = set()
    for item in raw:
        rtype = item.get("resultType")
        if rtype not in ("song", "video", None):
            continue
        video_id = item.get("videoId")
        title = (item.get("title") or "").strip()
        if not video_id or not title or video_id in seen_vids:
            continue
        seen_vids.add(video_id)

        artists_list = item.get("artists") or []
        artist_names = ", ".join(a.get("name", "") for a in artists_list if a.get("name")).strip()
        if not artist_names:
            artist_names = "Artist"

        album_obj = item.get("album")
        album_name = album_obj.get("name", "") if isinstance(album_obj, dict) else ""

        dur_sec = item.get("duration_seconds")
        if not dur_sec and item.get("duration"):
            parts = str(item["duration"]).split(":")
            try:
                if len(parts) == 2:
                    dur_sec = int(parts[0]) * 60 + int(parts[1])
                elif len(parts) == 3:
                    dur_sec = int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2])
            except Exception:
                dur_sec = 0

        img = _upgrade_thumb(item.get("thumbnails"))

        results.append({
            "id": f"yt_{video_id}",
            "videoId": video_id,
            "song": title,
            "title": title,
            "primary_artists": artist_names,
            "singers": artist_names,
            "artist": artist_names,
            "album": album_name,
            "duration": str(dur_sec or 0),
            "year": str(item.get("year") or ""),
            "language": "",
            "image": img,
            "play_count": _parse_views(item.get("views")),
            "media_url": ""
        })
    return results


def search_songs(query, limit=18):
    """Search songs (and fallback to music videos) via ytmusicapi."""
    if not query:
        return []
    yt = get_ytmusic()
    raw_songs = []
    try:
        raw_songs = yt.search(query, filter="songs", limit=limit) or []
    except Exception:
        raw_songs = []

    parsed = _parse_yt_items(raw_songs)

    # If few song matches (e.g. full long title / rare track), also search unfiltered
    if len(parsed) < 5:
        try:
            raw_all = yt.search(query, limit=limit) or []
            existing_vids = {p["videoId"] for p in parsed}
            for item in _parse_yt_items(raw_all):
                if item["videoId"] not in existing_vids:
                    parsed.append(item)
                    existing_vids.add(item["videoId"])
        except Exception:
            pass

    return parsed[:limit]


def get_suggestions(query, limit=6):
    """Fetch instant search autocomplete suggestions."""
    if not query:
        return []
    try:
        yt = get_ytmusic()
        suggs = yt.get_search_suggestions(query) or []
        return [s for s in suggs if isinstance(s, str)][:limit]
    except Exception:
        return []



def get_up_next_recommendations(title, artist="", video_id="", limit=12):
    """
    Playlist/radio co-occurrence recommendations (Embeat-style Up-Next graph).
    Resolves videoId if omitted, then fetches watch-playlist tracks.
    """
    try:
        yt = get_ytmusic()
        vid = (video_id or "").strip()
        if not vid:
            q = f"{title} {artist}".strip()
            if not q:
                return []
            found = search_songs(q, limit=3)
            if not found:
                return []
            vid = found[0].get("videoId", "")
        if not vid:
            return []

        wp = yt.get_watch_playlist(videoId=vid, limit=limit + 3) or {}
        tracks = wp.get("tracks") or []
        results = []
        for t in tracks:
            t_vid = (t.get("videoId") or "").strip()
            t_title = (t.get("title") or "").strip()
            if not t_vid or not t_title or t_vid == vid:
                continue
            artists_list = t.get("artists") or []
            t_artist = ", ".join(
                a.get("name", "").strip() for a in artists_list if isinstance(a, dict) and a.get("name")
            )
            thumb = _upgrade_thumb(t.get("thumbnail") or t.get("thumbnails") or [])
            dur_str = str(t.get("length") or "")
            dur_sec = 0
            if ":" in dur_str:
                try:
                    parts = [int(p) for p in dur_str.split(":")]
                    if len(parts) == 2:
                        dur_sec = parts[0] * 60 + parts[1]
                    elif len(parts) == 3:
                        dur_sec = parts[0] * 3600 + parts[1] * 60 + parts[2]
                except Exception:
                    dur_sec = 0
            results.append({
                "title": t_title,
                "artist": t_artist,
                "videoId": t_vid,
                "image": thumb,
                "duration": str(dur_sec) if dur_sec else "",
                "source": "embeat_radio",
            })
            if len(results) >= limit:
                break
        return results
    except Exception:
        return []
