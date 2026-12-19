"""MetadataResolver: aggregates MusicBrainz (primary), Cover Art Archive, iTunes, Last.fm, and Spotify metadata."""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Dict, List

from .interfaces import Track
from .registry import ProviderRegistry
from .track_matcher import TrackMatcher, normalize_text


class MetadataResolver:
    def __init__(self, registry: ProviderRegistry, cache_ttl: int = 600) -> None:
        self.registry = registry
        self.cache_ttl = cache_ttl
        self._cache: Dict[str, tuple[float, List[Track]]] = {}

    def search_tracks(self, query: str, limit: int = 12) -> List[Track]:
        clean_q = (query or "").strip()
        if not clean_q:
            return []
        key = f"tracks:{clean_q.lower()}:{limit}"
        now = time.time()
        cached = self._cache.get(key)
        if cached and (now - cached[0] < self.cache_ttl):
            return cached[1]

        mb = self.registry.get_metadata("musicbrainz")
        itunes = self.registry.get_metadata("itunes")
        spotify = self.registry.get_metadata("spotify")
        lastfm = self.registry.get_metadata("lastfm")

        tasks = []
        if mb:
            tasks.append(("musicbrainz", lambda: mb.search_tracks(clean_q, limit=min(10, limit))))
        if itunes:
            tasks.append(("itunes", lambda: itunes.search_tracks(clean_q, limit=min(10, limit))))
        if spotify and getattr(spotify, "client_id", ""):
            tasks.append(("spotify", lambda: spotify.search_tracks(clean_q, limit=min(8, limit))))
        if lastfm and getattr(lastfm, "api_key", ""):
            tasks.append(("lastfm", lambda: lastfm.search_tracks(clean_q, limit=min(8, limit))))

        buckets: Dict[str, List[Track]] = {}
        pool = ThreadPoolExecutor(max_workers=max(1, len(tasks)))
        futs = {pool.submit(fn): name for name, fn in tasks}
        try:
            for fut in as_completed(futs, timeout=3.5):
                name = futs[fut]
                try:
                    buckets[name] = fut.result() or []
                except Exception:
                    buckets[name] = []
        except Exception:
            pass
        finally:
            pool.shutdown(wait=False, cancel_futures=True)

        # Merge & deduplicate prioritizing MusicBrainz metadata + iTunes artwork/Indian coverage
        merged: List[Track] = []
        seen: Dict[str, int] = {}
        for source_name in ("musicbrainz", "itunes", "spotify", "lastfm"):
            for t in buckets.get(source_name, []):
                sig = f"{normalize_text(t.title)}::{normalize_text(t.artist.split(',')[0])}"
                if sig in seen:
                    existing = merged[seen[sig]]
                    if not existing.artwork_url and t.artwork_url:
                        existing.artwork_url = t.artwork_url
                    if not existing.isrc and t.isrc:
                        existing.isrc = t.isrc
                    if not existing.release_date and t.release_date:
                        existing.release_date = t.release_date
                    if not existing.genres and t.genres:
                        existing.genres = t.genres
                    if not existing.duration_sec and t.duration_sec:
                        existing.duration_sec = t.duration_sec
                else:
                    seen[sig] = len(merged)
                    merged.append(t)

        def _rank_key(tr: Track) -> float:
            sc = float(TrackMatcher.score(tr.title, tr.artist, tr.duration_sec, clean_q))
            low_t = tr.title.lower()
            if any(x in low_t for x in ("8-bit", "emulation", "karaoke", "tribute", "mashup")):
                sc -= 90.0
            if tr.artwork_url:
                sc += 8.0
            if tr.isrc:
                sc += 6.0
            return sc

        merged.sort(key=_rank_key, reverse=True)
        out = merged[:limit]
        if out:
            self._cache[key] = (now, out)
        return out

    def search_artists(self, query: str, limit: int = 8) -> List[Dict[str, Any]]:
        mb = self.registry.get_metadata("musicbrainz")
        itunes = self.registry.get_metadata("itunes")
        out: List[Dict[str, Any]] = []
        if mb:
            out.extend(mb.search_artists(query, limit=limit))
        if len(out) < limit and itunes:
            out.extend(itunes.search_artists(query, limit=limit - len(out)))
        return out[:limit]

    def search_albums(self, query: str, limit: int = 8) -> List[Dict[str, Any]]:
        mb = self.registry.get_metadata("musicbrainz")
        itunes = self.registry.get_metadata("itunes")
        out: List[Dict[str, Any]] = []
        if mb:
            out.extend(mb.search_albums(query, limit=limit))
        if len(out) < limit and itunes:
            out.extend(itunes.search_albums(query, limit=limit - len(out)))
        return out[:limit]

    def get_artist_discography(self, artist_id: str, limit: int = 20) -> List[Dict[str, Any]]:
        mb = self.registry.get_metadata("musicbrainz")
        return mb.get_artist_discography(artist_id, limit=limit) if mb else []
