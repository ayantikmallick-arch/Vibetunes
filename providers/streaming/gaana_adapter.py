"""Gaana StreamingProvider adapter with 403 fast-fail and honest health reporting."""

from __future__ import annotations

import time
from typing import List, Optional

from gaanapy import gaana_client

from ..core.interfaces import ProviderCapabilities, ProviderHealth, StreamingProvider, Track
from ..core.track_matcher import TrackMatcher, clean_track_title


class GaanaProvider(StreamingProvider):
    name = "gaana"

    def get_capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            metadata_search=True,
            artwork_lookup=True,
            audio_streaming=True,
        )

    def search_tracks(self, query: str, limit: int = 10) -> List[Track]:
        if not query or not query.strip():
            return []
        try:
            items = gaana_client.search_songs(query.strip(), limit=limit) or []
            out: List[Track] = []
            for item in items:
                u = (item.get("media_url") or "").strip()
                out.append(
                    Track(
                        id=str(item.get("id") or ""),
                        title=(item.get("title") or item.get("song") or "").strip(),
                        artist=(item.get("primary_artists") or item.get("singers") or "Artist").strip(),
                        album=(item.get("album") or "").strip(),
                        duration_sec=int(item.get("duration") or 0) if str(item.get("duration") or "").isdigit() else 0,
                        media_url=u,
                        is_hls=".m3u8" in u,
                        artwork_url=(item.get("image") or "").strip(),
                        provider=self.name,
                    )
                )
            return out
        except Exception:
            return []

    def resolve_stream(self, title: str, artist: str = "", duration_sec: int = 0, video_id: str = "") -> Optional[Track]:
        clean_t = clean_track_title(title)
        primary_a = artist.split(",")[0].strip() if artist else ""
        full_q = f"{clean_t or title} {primary_a}".strip()
        if not full_q:
            return None
        items = self.search_tracks(full_q, limit=5)
        best: Optional[Track] = None
        best_sc = TrackMatcher.MIN_ACCEPT_SCORE - 1
        for t in items:
            if not t.media_url:
                continue
            sc = TrackMatcher.score(
                cand_title=t.title,
                cand_artist=t.artist,
                cand_duration_sec=t.duration_sec,
                target_title=title or full_q,
                target_artist=artist,
                target_duration_sec=duration_sec,
                cand_album=t.album,
            )
            if sc > best_sc:
                best_sc = sc
                t.confidence = TrackMatcher.confidence_from_score(sc)
                t.extra["_match_score"] = sc
                best = t
        return best

    def health_check(self) -> ProviderHealth:
        t0 = time.time()
        res = self.search_tracks("Kesariya", limit=1)
        ms = (time.time() - t0) * 1000
        if res and res[0].media_url:
            return ProviderHealth(provider=self.name, status="healthy", latency_ms=round(ms, 2), message="Gaana stream endpoint reachable", checked_at=time.time())
        blocked = time.time() < getattr(gaana_client, "_forbidden_until", 0.0)
        return ProviderHealth(
            provider=self.name,
            status="unavailable" if blocked else "degraded",
            latency_ms=round(ms, 2),
            message="Gaana songDetail endpoint returned HTTP 403 Forbidden (cooldown active)" if blocked else "No stream URLs returned",
            checked_at=time.time(),
        )
