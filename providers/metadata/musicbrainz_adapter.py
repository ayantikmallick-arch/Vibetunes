"""MusicBrainz API v2 MetadataProvider with rate limiting, caching, and Cover Art Archive support."""

from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional

from ..core.interfaces import MetadataProvider, ProviderCapabilities, ProviderHealth, Track


MUSICBRAINZ_BASE = "https://musicbrainz.org/ws/2"
COVERART_BASE = "https://coverartarchive.org/release"
USER_AGENT = "VibeTunes/2.1 (https://github.com/ayantikmallick-arch/Vibetunes)"


class MusicBrainzProvider(MetadataProvider):
    name = "musicbrainz"

    def __init__(self, cache_ttl: int = 600) -> None:
        self.cache_ttl = cache_ttl
        self._cache: Dict[str, tuple[float, Any]] = {}
        self._inflight: Dict[str, threading.Event] = {}
        self._lock = threading.Lock()
        self._rate_lock = threading.Lock()
        self._last_req_ts = 0.0
        self.headers = {
            "User-Agent": USER_AGENT,
            "Accept": "application/json",
        }

    def get_capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            metadata_search=True,
            track_lookup=True,
            artist_search=True,
            album_search=True,
            artist_discography=True,
            isrc_lookup=True,
            artwork_lookup=True,
        )

    def _get_json(self, path_and_query: str, timeout: float = 4.5, retries: int = 2) -> Optional[Dict[str, Any]]:
        now = time.time()
        with self._lock:
            cached = self._cache.get(path_and_query)
            if cached and (now - cached[0] < self.cache_ttl):
                return cached[1]
            ev = self._inflight.get(path_and_query)
            if ev is None:
                ev = threading.Event()
                self._inflight[path_and_query] = ev
                leader = True
            else:
                leader = False

        if not leader:
            ev.wait(timeout=timeout + 2.0)
            with self._lock:
                cached = self._cache.get(path_and_query)
                return cached[1] if cached else None

        url = f"{MUSICBRAINZ_BASE}{path_and_query}"
        result = None
        try:
            for attempt in range(retries + 1):
                with self._rate_lock:
                    wait_sec = 1.05 - (time.time() - self._last_req_ts)
                    if wait_sec > 0:
                        time.sleep(wait_sec)
                    self._last_req_ts = time.time()
                try:
                    req = urllib.request.Request(url, headers=self.headers)
                    with urllib.request.urlopen(req, timeout=timeout) as resp:
                        if resp.status == 200:
                            result = json.loads(resp.read().decode("utf-8"))
                            break
                except urllib.error.HTTPError as e:
                    if e.code in (429, 503) and attempt < retries:
                        time.sleep(1.2 * (attempt + 1))
                        continue
                    break
                except Exception:
                    if attempt < retries:
                        time.sleep(0.5 * (attempt + 1))
                        continue
                    break
            if result is not None:
                with self._lock:
                    self._cache[path_and_query] = (time.time(), result)
            return result
        finally:
            with self._lock:
                done_ev = self._inflight.pop(path_and_query, None)
                if done_ev:
                    done_ev.set()

    @staticmethod
    def _format_artist_credits(credits: Any) -> str:
        parts: List[str] = []
        for ac in credits or []:
            if isinstance(ac, dict):
                name = ac.get("name") or (ac.get("artist") or {}).get("name") or ""
                parts.append(name + (ac.get("joinphrase") or ""))
            elif isinstance(ac, str):
                parts.append(ac)
        return "".join(parts).strip() or "Artist"

    def _recording_to_track(self, rec: Dict[str, Any]) -> Optional[Track]:
        title = (rec.get("title") or "").strip()
        mbid = rec.get("id") or ""
        if not title or not mbid:
            return None
        artist = self._format_artist_credits(rec.get("artist-credit"))
        releases = rec.get("releases") or []
        album = "Single"
        release_mbid = ""
        release_date = ""
        if releases:
            rel = releases[0]
            album = rel.get("title") or "Single"
            release_mbid = rel.get("id") or ""
            release_date = rel.get("date") or ""
        isrcs = rec.get("isrcs") or []
        isrc = isrcs[0] if isinstance(isrcs, list) and isrcs else ""
        tags = [t.get("name") for t in (rec.get("tags") or []) if isinstance(t, dict) and t.get("name")]
        genres = [g.get("name") for g in (rec.get("genres") or []) if isinstance(g, dict) and g.get("name")]
        dur_ms = rec.get("length") or 0
        dur_sec = int(dur_ms / 1000) if dur_ms else 0
        artwork_url = f"{COVERART_BASE}/{release_mbid}/front-500" if release_mbid else ""
        return Track(
            id=f"mb_{mbid}",
            title=title,
            artist=artist,
            album=album,
            duration_sec=dur_sec,
            release_date=release_date,
            year=release_date[:4] if release_date else "",
            genres=list(dict.fromkeys(genres + tags))[:6],
            isrc=isrc,
            mbid=mbid,
            release_mbid=release_mbid,
            artwork_url=artwork_url,
            provider=self.name,
            attribution="Metadata by MusicBrainz & Cover Art Archive",
        )

    def search_tracks(self, query: str, limit: int = 10) -> List[Track]:
        if not query or not query.strip():
            return []
        q = urllib.parse.quote(query.strip())
        data = self._get_json(f"/recording/?query={q}&fmt=json&limit={limit}")
        if not data:
            return []
        tracks: List[Track] = []
        for rec in data.get("recordings") or []:
            t = self._recording_to_track(rec)
            if t:
                tracks.append(t)
        return tracks

    def search_by_isrc(self, isrc: str) -> List[Track]:
        if not isrc or not isrc.strip():
            return []
        q = urllib.parse.quote(isrc.strip())
        data = self._get_json(f"/isrc/{q}?inc=artists+releases&fmt=json")
        if not data:
            return []
        tracks: List[Track] = []
        for rec in data.get("recordings") or []:
            t = self._recording_to_track(rec)
            if t:
                t.isrc = isrc.strip().upper()
                tracks.append(t)
        return tracks

    def get_track(self, track_id: str) -> Optional[Track]:
        mbid = (track_id or "").replace("mb_", "").strip()
        if not mbid:
            return None
        data = self._get_json(f"/recording/{urllib.parse.quote(mbid)}?inc=artists+releases+isrcs+tags+genres&fmt=json")
        if not data:
            return None
        return self._recording_to_track(data)

    def search_artists(self, query: str, limit: int = 10) -> List[Dict[str, Any]]:
        if not query or not query.strip():
            return []
        q = urllib.parse.quote(query.strip())
        data = self._get_json(f"/artist/?query={q}&fmt=json&limit={limit}")
        if not data:
            return []
        return [
            {
                "id": f"mb_artist_{a.get('id')}",
                "mbid": a.get("id") or "",
                "name": a.get("name") or "",
                "country": a.get("country") or "",
                "disambiguation": a.get("disambiguation") or "",
                "tags": [t.get("name") for t in (a.get("tags") or []) if isinstance(t, dict) and t.get("name")][:6],
                "provider": self.name,
            }
            for a in (data.get("artists") or [])
            if a.get("id") and a.get("name")
        ]

    def search_albums(self, query: str, limit: int = 10) -> List[Dict[str, Any]]:
        if not query or not query.strip():
            return []
        q = urllib.parse.quote(query.strip())
        data = self._get_json(f"/release/?query={q}&fmt=json&limit={limit}")
        if not data:
            return []
        out: List[Dict[str, Any]] = []
        for rel in data.get("releases") or []:
            rid = rel.get("id") or ""
            if not rid:
                continue
            out.append({
                "id": f"mb_release_{rid}",
                "release_mbid": rid,
                "title": rel.get("title") or "",
                "artist": self._format_artist_credits(rel.get("artist-credit")),
                "release_date": rel.get("date") or "",
                "country": rel.get("country") or "",
                "artwork_url": f"{COVERART_BASE}/{rid}/front-500",
                "provider": self.name,
            })
        return out

    def get_artist_discography(self, artist_id: str, limit: int = 20) -> List[Dict[str, Any]]:
        mbid = (artist_id or "").replace("mb_artist_", "").strip()
        if not mbid:
            return []
        data = self._get_json(f"/release-group?artist={urllib.parse.quote(mbid)}&type=album|single|ep&fmt=json&limit={limit}")
        if not data:
            return []
        return [
            {
                "id": f"mb_rg_{rg.get('id')}",
                "release_group_mbid": rg.get("id") or "",
                "title": rg.get("title") or "",
                "primary_type": rg.get("primary-type") or "",
                "first_release_date": rg.get("first-release-date") or "",
                "provider": self.name,
            }
            for rg in (data.get("release-groups") or [])
            if rg.get("id") and rg.get("title")
        ]

    def health_check(self) -> ProviderHealth:
        t0 = time.time()
        data = self._get_json("/recording/?query=kesariya&fmt=json&limit=1", timeout=4.5, retries=1)
        ms = (time.time() - t0) * 1000
        if data and "recordings" in data:
            return ProviderHealth(provider=self.name, status="healthy", latency_ms=round(ms, 2), message="MusicBrainz API v2 reachable", checked_at=time.time())
        return ProviderHealth(provider=self.name, status="degraded", latency_ms=round(ms, 2), message="MusicBrainz request failed or rate-limited", checked_at=time.time())
