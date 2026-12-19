"""ProviderFallback: two-phase stream resolution (JioSaavn + Gaana first, YouTube Music fallback)."""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Dict, Optional

from .interfaces import Track
from .registry import ProviderRegistry
from .track_matcher import TrackMatcher, clean_track_title


class ProviderFallback:
    def __init__(self, registry: ProviderRegistry, cache_ttl: int = 1500) -> None:
        self.registry = registry
        self.cache_ttl = cache_ttl
        self._cache: Dict[str, tuple[float, Dict[str, Any]]] = {}

    def resolve_stream(
        self,
        title: str = "",
        artist: str = "",
        duration_sec: int = 0,
        video_id: str = "",
        query: str = "",
    ) -> Optional[Dict[str, Any]]:
        clean_t = clean_track_title(title)
        primary_a = artist.split(",")[0].strip() if artist else ""
        full_q = query.strip() or f"{clean_t or title} {primary_a}".strip()
        if not full_q and not video_id:
            return None

        cache_key = f"{video_id}|{full_q.lower()}|{duration_sec}"
        now = time.time()
        cached = self._cache.get(cache_key)
        if cached and (now - cached[0] < self.cache_ttl):
            return dict(cached[1])

        jio = self.registry.get_streaming("jiosaavn")
        gaana = self.registry.get_streaming("gaana")
        ytm = self.registry.get_streaming("youtube-music")

        # Phase 1: JioSaavn & Gaana first (lowest latency, direct MP4/HLS)
        phase1_tasks = []
        if jio and not self.registry.health_monitor.is_in_cooldown("jiosaavn"):
            phase1_tasks.append(("jiosaavn", lambda: jio.resolve_stream(title or full_q, artist, duration_sec, video_id)))
        if gaana and not self.registry.health_monitor.is_in_cooldown("gaana"):
            phase1_tasks.append(("gaana", lambda: gaana.resolve_stream(title or full_q, artist, duration_sec, video_id)))

        best_track: Optional[Track] = None
        best_sc = TrackMatcher.MIN_ACCEPT_SCORE - 1

        if phase1_tasks:
            pool = ThreadPoolExecutor(max_workers=len(phase1_tasks))
            futs = {pool.submit(fn): name for name, fn in phase1_tasks}
            try:
                for fut in as_completed(futs, timeout=1.6):
                    name = futs[fut]
                    t0 = time.time()
                    try:
                        res = fut.result()
                        if res and res.media_url:
                            sc = int(res.extra.get("_match_score") or 80)
                            self.registry.health_monitor.record_success(name, (time.time() - t0) * 1000)
                            if sc > best_sc:
                                best_sc = sc
                                best_track = res
                            if sc >= 95:
                                break
                    except Exception:
                        self.registry.health_monitor.record_failure(name)
            except Exception:
                pass
            finally:
                pool.shutdown(wait=False, cancel_futures=True)

        if best_track and best_track.media_url:
            payload = {
                "media_url": best_track.media_url,
                "provider": best_track.provider or "jiosaavn",
                "videoId": best_track.video_id or video_id,
                "isHls": best_track.is_hls or (".m3u8" in best_track.media_url),
                "score": best_sc,
                "confidence": best_track.confidence,
            }
            self._cache[cache_key] = (now, payload)
            return payload

        # Phase 2: YouTube Music + yt-dlp / embed fallback
        if ytm:
            t0 = time.time()
            try:
                yt_track = ytm.resolve_stream(title or full_q, artist, duration_sec, video_id)
                if yt_track and (yt_track.media_url or yt_track.video_id):
                    self.registry.health_monitor.record_success("youtube-music", (time.time() - t0) * 1000)
                    payload = {
                        "media_url": yt_track.media_url,
                        "provider": yt_track.provider,
                        "videoId": yt_track.video_id,
                        "isHls": yt_track.is_hls,
                        "score": int(yt_track.extra.get("_match_score") or 80),
                        "confidence": yt_track.confidence,
                    }
                    self._cache[cache_key] = (now, payload)
                    return payload
            except Exception:
                self.registry.health_monitor.record_failure("youtube-music")

        return None
