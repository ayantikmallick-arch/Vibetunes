"""
MusicBrainz API Client for VibeTunes
Enriches tracks with open music encyclopedia metadata, release details,
artist credits, MBIDs, and Cover Art Archive integration.
Runs concurrently alongside JioSaavn and GaanaPy.
"""

import urllib.request
import urllib.parse
import json
import time

MUSICBRAINZ_BASE = "https://musicbrainz.org/ws/2"
COVERART_BASE = "https://coverartarchive.org/release"
USER_AGENT = "VibeTunes/2.0 ( https://github.com/ayantikmallick-arch/Vibetunes; ayantik@vibetunes.local )"

# In-memory cache for ultra-fast response
MB_CACHE = {}
MB_CACHE_TTL = 600  # 10 minutes


class MusicBrainzClient:
    def __init__(self):
        self.headers = {
            "User-Agent": USER_AGENT,
            "Accept": "application/json"
        }

    def search_recordings(self, query: str, limit: int = 10):
        if not query or not query.strip():
            return []

        clean_q = query.strip()
        cache_key = f"mb_{clean_q.lower()}_{limit}"
        now = time.time()

        if cache_key in MB_CACHE:
            ts, cached = MB_CACHE[cache_key]
            if now - ts < MB_CACHE_TTL:
                return cached

        encoded_q = urllib.parse.quote(clean_q)
        url = f"{MUSICBRAINZ_BASE}/recording/?query={encoded_q}&fmt=json&limit={limit}"

        try:
            req = urllib.request.Request(url, headers=self.headers)
            with urllib.request.urlopen(req, timeout=4) as resp:
                if resp.status != 200:
                    return []
                data = json.loads(resp.read().decode("utf-8"))

            recordings = data.get("recordings", [])
            formatted = []

            for rec in recordings:
                title = rec.get("title", "").strip()
                if not title:
                    continue

                # Artist credits
                artist_credits = rec.get("artist-credit", [])
                artist_names = []
                for ac in artist_credits:
                    if isinstance(ac, dict):
                        a_name = ac.get("name") or ac.get("artist", {}).get("name", "")
                        join_phrase = ac.get("joinphrase", "")
                        artist_names.append(a_name + join_phrase)
                    elif isinstance(ac, str):
                        artist_names.append(ac)
                artist = "".join(artist_names).strip() or "Artist"

                # Releases & Cover Art Archive
                releases = rec.get("releases", [])
                album = "Single"
                release_mbid = None
                release_date = ""
                if releases:
                    first_rel = releases[0]
                    album = first_rel.get("title", "Single")
                    release_mbid = first_rel.get("id")
                    release_date = first_rel.get("date", "")

                cover_url = ""
                if release_mbid:
                    cover_url = f"{COVERART_BASE}/{release_mbid}/front-500"

                # Duration
                dur_ms = rec.get("length") or 0
                dur_sec = int(dur_ms / 1000) if dur_ms else 0

                # Disambiguation / Tags
                tags = [t.get("name") for t in rec.get("tags", []) if isinstance(t, dict)]
                disambiguation = rec.get("disambiguation", "")

                formatted.append({
                    "id": f"mb_{rec.get('id')}",
                    "mbid": rec.get("id"),
                    "release_mbid": release_mbid,
                    "song": title,
                    "title": title,
                    "primary_artists": artist,
                    "artist": artist,
                    "album": album,
                    "year": release_date[:4] if release_date else "",
                    "duration": dur_sec,
                    "image": cover_url or "/static/fallback_cover.svg",
                    "media_url": "",  # Stream URL resolved from audio pool
                    "source": "musicbrainz",
                    "tags": tags[:3],
                    "disambiguation": disambiguation
                })

            MB_CACHE[cache_key] = (now, formatted)
            return formatted

        except Exception as e:
            # MusicBrainz is non-blocking metadata provider
            return []


musicbrainz_client = MusicBrainzClient()
