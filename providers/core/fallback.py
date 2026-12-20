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

        # Parallel main resolution: YouTube Music (main) + JioSaavn & Gaana (secondary/direct-MP4 fallback)
        tasks = []
        if ytm and not self.registry.health_monitor.is_in_cooldown("youtube-music"):
            tasks.append(("youtube-music", lambda: ytm.resolve_stream(title or full_q, artist, duration_sec, video_id)))
        if jio and not self.registry.health_monitor.is_in_cooldown("jiosaavn"):
            tasks.append(("jiosaavn", lambda: jio.resolve_stream(title or full_q, artist, duration_sec, video_id)))
        if gaana and not self.registry.health_monitor.is_in_cooldown("gaana"):
            tasks.append(("gaana", lambda: gaana.resolve_stream(title or full_q, artist, duration_sec, video_id)))

        yt_track: Optional[Track] = None
        direct_track: Optional[Track] = None
        direct_sc = TrackMatcher.MIN_ACCEPT_SCORE - 1

        if tasks:
            pool = ThreadPoolExecutor(max_workers=len(tasks))
            futs = {pool.submit(fn): name for name, fn in tasks}
            try:
                for fut in as_completed(futs, timeout=3.2):
                    name = futs[fut]
                    t0 = time.time()
                    try:
                        res = fut.result()
                        if not res:
                            continue
                        sc = int(res.extra.get("_match_score") or 80)
                        self.registry.health_monitor.record_success(name, (time.time() - t0) * 1000)
                        if name == "youtube-music":
                            yt_track = res
                            if res.media_url:
                                break
                        elif res.media_url and sc > direct_sc:
                            direct_sc = sc
                            direct_track = res
                            if sc >= 95:
                                break
                    except Exception:
                        self.registry.health_monitor.record_failure(name)
            except Exception:
                pass
            finally:
                pool.shutdown(wait=False, cancel_futures=True)

        # Prefer YouTube Music direct stream first (main), then direct JioSaavn/Gaana MP4 (with YT videoId attached if found), then YouTube Music embed
        chosen: Optional[Track] = None
        chosen_sc = 80
        if yt_track and yt_track.media_url:
            chosen = yt_track
            chosen_sc = int(yt_track.extra.get("_match_score") or 80)
        elif direct_track and direct_track.media_url and direct_sc >= 95:
            chosen = direct_track
            chosen_sc = direct_sc
            if yt_track and yt_track.video_id and not chosen.video_id:
                chosen.video_id = yt_track.video_id
        elif yt_track and (yt_track.video_id or yt_track.media_url):
            chosen = yt_track
            chosen_sc = int(yt_track.extra.get("_match_score") or 80)
        elif direct_track and direct_track.media_url:
            chosen = direct_track
            chosen_sc = direct_sc

        if chosen and (chosen.media_url or chosen.video_id):
            payload = {
                "media_url": chosen.media_url,
                "provider": chosen.provider,
                "videoId": chosen.video_id or video_id,
                "isHls": chosen.is_hls or (".m3u8" in (chosen.media_url or "")),
                "score": chosen_sc,
                "confidence": chosen.confidence,
            }
            self._cache[cache_key] = (now, payload)
            return payload

        return None
