"""JioSaavn StreamingProvider adapter wrapping repo/jiosaavn.py."""

from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

import jiosaavn

from ..core.interfaces import ProviderCapabilities, ProviderHealth, StreamingProvider, Track
from ..core.track_matcher import TrackMatcher, clean_track_title


class JioSaavnProvider(StreamingProvider):
    name = "jiosaavn"

    def get_capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            metadata_search=True,
            track_lookup=True,
            artwork_lookup=True,
            audio_streaming=True,
        )

    @staticmethod
    def _to_track(raw: Dict[str, Any], provider_label: str = "jiosaavn") -> Optional[Track]:
        if not isinstance(raw, dict):
            return None
        title = (raw.get("song") or raw.get("title") or "").strip()
        if not title:
            return None
        artist = (raw.get("primary_artists") or raw.get("singers") or raw.get("artist") or "Artist").strip()
        dur_raw = str(raw.get("duration") or "0").strip()
        dur_sec = int(dur_raw) if dur_raw.isdigit() else 0
        url = (raw.get("media_url") or raw.get("media_preview_url") or "").strip()
        img = (raw.get("image") or "").replace("150x150", "500x500").replace("50x50", "500x500")
        return Track(
            id=str(raw.get("id") or f"jio_{abs(hash(title + artist))}"),
            title=title,
            artist=artist,
            album=(raw.get("album") or "").strip(),
            duration_sec=dur_sec,
            year=str(raw.get("year") or ""),
            language=str(raw.get("language") or ""),
            media_url=url,
            is_hls=".m3u8" in url,
            artwork_url=img,
            play_count=int(raw.get("play_count") or 0) if str(raw.get("play_count") or "").isdigit() else 0,
            provider=provider_label,
            extra={k: v for k, v in raw.items() if k in ("encrypted_media_url", "has_lyrics", "lyrics", "perma_url")},
        )

    def search_tracks(self, query: str, limit: int = 10) -> List[Track]:
        if not query or not query.strip():
            return []
        try:
            raw_list = jiosaavn.search_for_song(query.strip(), lyrics=False, songdata=True) or []
            tracks: List[Track] = []
            for item in raw_list[:limit]:
                t = self._to_track(item, self.name)
                if t:
                    tracks.append(t)
            return tracks
        except Exception:
            return []

    def get_track(self, track_id: str) -> Optional[Track]:
        if not track_id:
            return None
        try:
            raw = jiosaavn.get_song(track_id, lyrics=False)
            return self._to_track(raw, self.name) if raw else None
        except Exception:
            return None

    def resolve_stream(self, title: str, artist: str = "", duration_sec: int = 0, video_id: str = "") -> Optional[Track]:
        clean_t = clean_track_title(title)
        primary_a = artist.split(",")[0].strip() if artist else ""
        full_q = f"{clean_t or title} {primary_a}".strip()
        queries = [full_q]
        if clean_t and clean_t.lower() != full_q.lower():
            queries.append(clean_t)

        best_track: Optional[Track] = None
        best_sc = TrackMatcher.MIN_ACCEPT_SCORE - 1
        for idx, q in enumerate(queries):
            if not q:
                continue
            try:
                items = jiosaavn.search_for_song(q, lyrics=False, songdata=True) or []
            except Exception:
                items = []
            for raw in items:
                u = (raw.get("media_url") or "").strip()
                if not u:
                    continue
                t_name = raw.get("song") or raw.get("title") or ""
                a_name = raw.get("primary_artists") or raw.get("singers") or raw.get("artist") or ""
                d_sec = int(raw.get("duration") or 0) if str(raw.get("duration") or "").isdigit() else 0
                sc = TrackMatcher.score(
                    cand_title=t_name,
                    cand_artist=a_name,
                    cand_duration_sec=d_sec,
                    target_title=title or full_q,
                    target_artist=artist,
                    target_duration_sec=duration_sec,
                    cand_album=raw.get("album") or "",
                )
                if sc > best_sc:
                    best_sc = sc
                    best_track = self._to_track(raw, "jiosaavn" if idx == 0 else "jiosaavn-title")
                    if best_track:
                        best_track.confidence = TrackMatcher.confidence_from_score(sc)
                        best_track.extra["_match_score"] = sc
            if best_track and best_sc >= 95:
                break
        return best_track

    def health_check(self) -> ProviderHealth:
        t0 = time.time()
        res = self.search_tracks("Kesariya", limit=1)
        ms = (time.time() - t0) * 1000
        return ProviderHealth(
            provider=self.name,
            status="healthy" if res and res[0].media_url else "degraded",
            latency_ms=round(ms, 2),
            message="JioSaavn search & stream URLs operational" if res and res[0].media_url else "No stream URL returned",
            checked_at=time.time(),
        )
