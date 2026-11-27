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
    # Upgrade GoogleUserContent / YT Music square thumbnails to 544x544
    url = re.sub(r"=w\d+-h\d+", "=w544-h544", url)
    return url


def search_songs(query, limit=15):
    """Search songs via ytmusicapi and return normalized VibeTunes track objects."""
    if not query:
        return []
    try:
        yt = get_ytmusic()
        raw = yt.search(query, filter="songs", limit=limit) or []
    except Exception:
        return []

    results = []
    for item in raw:
        if item.get("resultType") not in ("song", "video", None):
            continue
        video_id = item.get("videoId")
        title = (item.get("title") or "").strip()
        if not video_id or not title:
            continue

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
            "media_url": ""
        })
    return results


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
