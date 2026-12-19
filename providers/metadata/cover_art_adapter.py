"""Cover Art Archive MetadataProvider."""

from __future__ import annotations

import time
import urllib.parse
import urllib.request
from typing import Dict, List, Optional

from ..core.interfaces import MetadataProvider, ProviderCapabilities, ProviderHealth, Track


COVERART_BASE = "https://coverartarchive.org/release"
USER_AGENT = "VibeTunes/2.1 (https://github.com/ayantikmallick-arch/Vibetunes)"


class CoverArtArchiveProvider(MetadataProvider):
    name = "cover-art-archive"

    def __init__(self, cache_ttl: int = 1800) -> None:
        self.cache_ttl = cache_ttl
        self._cache: Dict[str, tuple[float, str]] = {}

    def get_capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(artwork_lookup=True)

    def search_tracks(self, query: str, limit: int = 10) -> List[Track]:
        return []

    def get_release_cover(self, release_mbid: str) -> Optional[str]:
        mbid = (release_mbid or "").strip()
        if not mbid:
            return None
        now = time.time()
        cached = self._cache.get(mbid)
        if cached and (now - cached[0] < self.cache_ttl):
            return cached[1] or None
        url = f"{COVERART_BASE}/{urllib.parse.quote(mbid)}/front-500"
        try:
            req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=3.5) as resp:
                if 200 <= resp.status < 400:
                    final_url = resp.geturl() or url
                    self._cache[mbid] = (now, final_url)
                    return final_url
        except Exception:
            pass
        self._cache[mbid] = (now, "")
        return None

    def health_check(self) -> ProviderHealth:
        t0 = time.time()
        try:
            req = urllib.request.Request("https://coverartarchive.org/", method="HEAD", headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=3.5) as resp:
                ok = 200 <= resp.status < 400
                return ProviderHealth(
                    provider=self.name,
                    status="healthy" if ok else "degraded",
                    latency_ms=round((time.time() - t0) * 1000, 2),
                    message="Cover Art Archive reachable" if ok else f"HTTP {resp.status}",
                    checked_at=time.time(),
                )
        except Exception as exc:
            return ProviderHealth(provider=self.name, status="unavailable", latency_ms=round((time.time() - t0) * 1000, 2), message=str(exc)[:160], checked_at=time.time())
