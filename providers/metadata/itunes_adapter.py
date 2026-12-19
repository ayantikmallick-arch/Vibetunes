"""iTunes Search API MetadataProvider (multilingual & Indian catalog metadata + high-res artwork)."""

from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request
from typing import Any, Dict, List

from ..core.interfaces import MetadataProvider, ProviderCapabilities, ProviderHealth, Track


ITUNES_SEARCH_URL = "https://itunes.apple.com/search"


class ITunesMetadataProvider(MetadataProvider):
    name = "itunes"

    def __init__(self, cache_ttl: int = 600) -> None:
        self.cache_ttl = cache_ttl
        self._cache: Dict[str, tuple[float, Any]] = {}

    def get_capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            metadata_search=True,
            artist_search=True,
            album_search=True,
            artwork_lookup=True,
        )

    def _fetch(self, term: str, entity: str = "song", limit: int = 10, country: str = "IN") -> List[Dict[str, Any]]:
        key = f"{entity}:{country}:{term.lower()}:{limit}"
        now = time.time()
        cached = self._cache.get(key)
        if cached and (now - cached[0] < self.cache_ttl):
            return cached[1]
        qs = urllib.parse.urlencode({"term": term, "media": "music", "entity": entity, "limit": limit, "country": country})
        try:
            req = urllib.request.Request(f"{ITUNES_SEARCH_URL}?{qs}", headers={"User-Agent": "VibeTunes/2.1"})
            with urllib.request.urlopen(req, timeout=3.5) as resp:
                if resp.status != 200:
                    return []
                data = json.loads(resp.read().decode("utf-8"))
                items = data.get("results") or []
                self._cache[key] = (now, items)
                return items
        except Exception:
            return []

    def search_tracks(self, query: str, limit: int = 10) -> List[Track]:
        if not query or not query.strip():
            return []
        raw = self._fetch(query.strip(), entity="song", limit=limit, country="IN")
        tracks: List[Track] = []
        for item in raw:
            tid = item.get("trackId")
            title = (item.get("trackName") or "").strip()
            if not tid or not title:
                continue
            art = (item.get("artworkUrl100") or "").replace("100x100bb", "500x500bb")
            rel_date = (item.get("releaseDate") or "")[:10]
            dur_ms = item.get("trackTimeMillis") or 0
            tracks.append(
                Track(
                    id=f"itunes_{tid}",
                    title=title,
                    artist=(item.get("artistName") or "Artist").strip(),
                    album=(item.get("collectionName") or "").strip(),
                    duration_sec=int(dur_ms / 1000) if dur_ms else 0,
                    release_date=rel_date,
                    year=rel_date[:4] if rel_date else "",
                    genres=[item["primaryGenreName"]] if item.get("primaryGenreName") else [],
                    artwork_url=art,
                    provider=self.name,
                    attribution="Metadata by iTunes Search API",
                )
            )
        return tracks

    def search_artists(self, query: str, limit: int = 10) -> List[Dict[str, Any]]:
        raw = self._fetch(query.strip(), entity="musicArtist", limit=limit, country="IN")
        return [
            {
                "id": f"itunes_artist_{a.get('artistId')}",
                "name": a.get("artistName") or "",
                "genre": a.get("primaryGenreName") or "",
                "provider": self.name,
            }
            for a in raw
            if a.get("artistId") and a.get("artistName")
        ]

    def search_albums(self, query: str, limit: int = 10) -> List[Dict[str, Any]]:
        raw = self._fetch(query.strip(), entity="album", limit=limit, country="IN")
        return [
            {
                "id": f"itunes_album_{al.get('collectionId')}",
                "title": al.get("collectionName") or "",
                "artist": al.get("artistName") or "",
                "release_date": (al.get("releaseDate") or "")[:10],
                "artwork_url": (al.get("artworkUrl100") or "").replace("100x100bb", "500x500bb"),
                "provider": self.name,
            }
            for al in raw
            if al.get("collectionId") and al.get("collectionName")
        ]

    def health_check(self) -> ProviderHealth:
        t0 = time.time()
        items = self._fetch("Arijit Singh", entity="song", limit=1, country="IN")
        ms = (time.time() - t0) * 1000
        return ProviderHealth(
            provider=self.name,
            status="healthy" if items else "degraded",
            latency_ms=round(ms, 2),
            message="iTunes Search API reachable" if items else "No results returned",
            checked_at=time.time(),
        )
