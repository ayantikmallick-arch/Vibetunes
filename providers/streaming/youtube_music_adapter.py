"""Experimental YouTube Music / InnerTube StreamingProvider adapter."""

from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

import ytmusic_client

from ..core.interfaces import ProviderCapabilities, ProviderHealth, StreamingProvider, Track
from ..core.track_matcher import TrackMatcher, clean_track_title


class YouTubeMusicProvider(StreamingProvider):
    name = "youtube-music"

    def __init__(self, cache_ttl: int = 600) -> None:
        self._cache_ttl = cache_ttl
        self._search_cache: Dict[str, tuple[float, List[Track]]] = {}

    def get_capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            metadata_search=True,
            artwork_lookup=True,
            audio_streaming=True,
            embed_playback=True,
            experimental=True,
        )

    @staticmethod
    def _to_track(raw: Dict[str, Any], provider_label: str = "youtube-music") -> Optional[Track]:
        if not isinstance(raw, dict):
            return None
        vid = (raw.get("videoId") or "").strip()
        title = (raw.get("title") or raw.get("song") or "").strip()
        if not vid or not title:
            return None
        artist = (raw.get("primary_artists") or raw.get("singers") or raw.get("artist") or "Artist").strip()
        dur_raw = str(raw.get("duration") or "0").strip()
        dur_sec = int(dur_raw) if dur_raw.isdigit() else 0
        return Track(
            id=str(raw.get("id") or f"yt_{vid}"),
            title=title,
            artist=artist,
            album=(raw.get("album") or "").strip(),
            duration_sec=dur_sec,
            year=str(raw.get("year") or ""),
            video_id=vid,
            media_url=(raw.get("media_url") or "").strip(),
            artwork_url=(raw.get("image") or "").strip(),
            play_count=int(raw.get("play_count") or 0) if str(raw.get("play_count") or "").isdigit() else 0,
            provider=provider_label,
        )

    def search_tracks(self, query: str, limit: int = 10) -> List[Track]:
        if not query or not query.strip():
            return []
        clean_q = query.strip()
        key = f"{clean_q.lower()}:{limit}"
        now = time.time()
        cached = self._search_cache.get(key)
        if cached and (now - cached[0] < self._cache_ttl):
            return cached[1]
        try:
            items = ytmusic_client.search_songs(clean_q, limit=limit) or []
            out: List[Track] = []
            for item in items:
                t = self._to_track(item, self.name)
                if t:
                    out.append(t)
            if out:
                self._search_cache[key] = (now, out)
            return out
        except Exception:
            return []

    def resolve_stream(self, title: str, artist: str = "", duration_sec: int = 0, video_id: str = "") -> Optional[Track]:
        clean_t = clean_track_title(title)
        primary_a = artist.split(",")[0].strip() if artist else ""
        full_q = f"{clean_t or title} {primary_a}".strip()

        vid = (video_id or "").strip()
        caller_had_vid = bool(vid)
        best_hit_score = 120 if caller_had_vid else -100
        matched_hit: Optional[Track] = None

        if not vid and (full_q or title):
            seen_q = set()
            for sq in (full_q, clean_t, title):
                sq_s = (sq or "").strip()
                if not sq_s or sq_s.lower() in seen_q:
                    continue
                seen_q.add(sq_s.lower())
                try:
                    hits = ytmusic_client.search_songs(sq_s, limit=5) or []
                except Exception:
                    hits = []
                for hit in hits:
                    h_vid = (hit.get("videoId") or "").strip()
                    if not h_vid:
                        continue
                    sc = TrackMatcher.score(
                        cand_title=hit.get("title") or hit.get("song") or "",
                        cand_artist=hit.get("artist") or hit.get("primary_artists") or hit.get("singers") or "",
                        cand_duration_sec=int(hit.get("duration") or 0) if str(hit.get("duration") or "").isdigit() else 0,
                        target_title=title or full_q,
                        target_artist=artist,
                        target_duration_sec=duration_sec,
                    )
                    if sc >= TrackMatcher.MIN_ACCEPT_SCORE and sc > best_hit_score:
                        best_hit_score = sc
                        vid = h_vid
                        matched_hit = self._to_track(hit, "ytmusic-embed")
                if vid:
                    break

        if not vid:
            return None

        # Attempt yt-dlp extraction if installed (without bypassing DRM or login walls)
        direct_url = ""
        final_sc = best_hit_score
        try:
            import yt_dlp

            ydl_opts = {
                "quiet": True,
                "no_warnings": True,
                "noplaylist": True,
                "skip_download": True,
                "ignore_no_formats_error": True,
                "socket_timeout": 2.5,
            }
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(f"https://www.youtube.com/watch?v={vid}", download=False)
                if info and "entries" in info and info["entries"]:
                    info = info["entries"][0]
                if info:
                    if not caller_had_vid and (title or full_q):
                        info_sc = TrackMatcher.score(
                            cand_title=info.get("track") or info.get("title") or "",
                            cand_artist=info.get("artist") or info.get("uploader") or info.get("channel") or "",
                            cand_duration_sec=int(info.get("duration") or 0) if info.get("duration") else 0,
                            target_title=title or full_q,
                            target_artist=artist,
                            target_duration_sec=duration_sec,
                        )
                        final_sc = max(best_hit_score, info_sc)
                    if final_sc >= TrackMatcher.MIN_ACCEPT_SCORE:
                        fmts = info.get("formats") or []
                        audio_fmts = [
                            f for f in fmts
                            if f.get("url") and f.get("acodec") not in (None, "none") and "manifest" not in str(f.get("url", ""))
                        ]
                        audio_fmts.sort(
                            key=lambda f: (
                                1 if f.get("vcodec") in (None, "none") else 0,
                                1 if f.get("ext") in ("m4a", "mp4") else 0,
                                float(f.get("abr") or f.get("tbr") or 0),
                            ),
                            reverse=True,
                        )
                        direct_url = audio_fmts[0]["url"] if audio_fmts else (info.get("url") or "")
        except Exception:
            direct_url = ""

        track = matched_hit or Track(
            id=f"yt_{vid}",
            title=title or "Track",
            artist=artist or "Artist",
            duration_sec=duration_sec,
            video_id=vid,
        )
        track.video_id = vid
        track.media_url = direct_url
        track.is_hls = ".m3u8" in direct_url
        track.provider = "ytmusic+yt-dlp" if direct_url else "ytmusic-embed"
        track.confidence = TrackMatcher.confidence_from_score(final_sc)
        track.extra["_match_score"] = final_sc
        return track

    def health_check(self) -> ProviderHealth:
        t0 = time.time()
        res = self.search_tracks("Dekhte Dekhte Atif Aslam", limit=1)
        ms = (time.time() - t0) * 1000
        return ProviderHealth(
            provider=self.name,
            status="healthy" if res else "degraded",
            latency_ms=round(ms, 2),
            message="YouTube Music search operational (experimental InnerTube)" if res else "Search returned no hits",
            checked_at=time.time(),
            experimental=True,
        )
