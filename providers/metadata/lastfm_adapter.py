"""Last.fm MetadataProvider (optional, requires LASTFM_API_KEY)."""

from __future__ import annotations

import json
import os
import time
import urllib.parse
import urllib.request
from typing import Any, Dict, List

from ..core.interfaces import MetadataProvider, ProviderCapabilities, ProviderHealth, Track


LASTFM_BASE = "https://ws.audioscrobbler.com/2.0/"


class LastFmMetadataProvider(MetadataProvider):
    name = "lastfm"

    def __init__(self) -> None:
        self.api_key = os.environ.get("LASTFM_API_KEY", "").strip()

    def get_capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            metadata_search=True,
            artist_search=True,
            requires_credentials=True,
        )

    def search_tracks(self, query: str, limit: int = 10) -> List[Track]:
        if not self.api_key or not query or not query.strip():
            return []
        qs = urllib.parse.urlencode({
            "method": "track.search",
            "track": query.strip(),
            "api_key": self.api_key,
            "format": "json",
            "limit": limit,
        })
        try:
            req = urllib.request.Request(f"{LASTFM_BASE}?{qs}", headers={"User-Agent": "VibeTunes/2.1"})
            with urllib.request.urlopen(req, timeout=3.5) as resp:
                if resp.status != 200:
                    return []
                data = json.loads(resp.read().decode("utf-8"))
            matches = (((data.get("results") or {}).get("trackmatches") or {}).get("track")) or []
            out: List[Track] = []
            for m in matches:
                title = (m.get("name") or "").strip()
                artist = (m.get("artist") or "Artist").strip()
                if not title:
                    continue
                imgs = m.get("image") or []
                art = imgs[-1].get("#text", "") if isinstance(imgs, list) and imgs else ""
                out.append(
                    Track(
                        id=f"lastfm_{urllib.parse.quote(title + '_' + artist)}",
                        title=title,
                        artist=artist,
                        artwork_url=art,
                        provider=self.name,
                        attribution="Metadata by Last.fm",
                    )
                )
            return out
        except Exception:
            return []

    def health_check(self) -> ProviderHealth:
        if not self.api_key:
            return ProviderHealth(
                provider=self.name,
                status="unconfigured",
                latency_ms=0.0,
                message="LASTFM_API_KEY not configured",
                checked_at=time.time(),
            )
        t0 = time.time()
        res = self.search_tracks("Kesariya", limit=1)
        ms = (time.time() - t0) * 1000
        return ProviderHealth(
            provider=self.name,
            status="healthy" if res else "degraded",
            latency_ms=round(ms, 2),
            message="Last.fm API reachable" if res else "Last.fm returned no matches",
            checked_at=time.time(),
        )
