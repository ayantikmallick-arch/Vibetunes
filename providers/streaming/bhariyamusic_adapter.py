"""BhariyaMusic adapter stub — documents why the external unlicensed service is unavailable."""

from __future__ import annotations

import time
from typing import List, Optional

from ..core.interfaces import ProviderCapabilities, ProviderHealth, StreamingProvider, Track


class BhariyaMusicProvider(StreamingProvider):
    name = "bhariyamusic"

    def get_capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            metadata_search=False,
            audio_streaming=False,
            experimental=True,
        )

    def search_tracks(self, query: str, limit: int = 10) -> List[Track]:
        return []

    def resolve_stream(self, title: str, artist: str = "", duration_sec: int = 0, video_id: str = "") -> Optional[Track]:
        return None

    def health_check(self) -> ProviderHealth:
        return ProviderHealth(
            provider=self.name,
            status="unavailable",
            latency_ms=0.0,
            message="Unsuitable for production: unlicensed repository (LICENSE: None) relying on external bhindi1.ddns.net endpoint",
            checked_at=time.time(),
            experimental=True,
        )
