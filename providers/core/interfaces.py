"""Core interfaces and normalized models for VibeTunes provider architecture."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional


@dataclass
class ProviderCapabilities:
    metadata_search: bool = False
    track_lookup: bool = False
    artist_search: bool = False
    album_search: bool = False
    artist_discography: bool = False
    isrc_lookup: bool = False
    artwork_lookup: bool = False
    audio_streaming: bool = False
    embed_playback: bool = False
    experimental: bool = False
    requires_credentials: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class ProviderHealth:
    provider: str
    status: str  # "healthy" | "degraded" | "unavailable" | "unconfigured"
    latency_ms: float = 0.0
    message: str = ""
    checked_at: float = 0.0
    experimental: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class Track:
    id: str
    title: str
    artist: str
    album: str = ""
    duration_sec: int = 0
    release_date: str = ""
    year: str = ""
    language: str = ""
    genres: List[str] = field(default_factory=list)
    isrc: str = ""
    mbid: str = ""
    release_mbid: str = ""
    video_id: str = ""
    media_url: str = ""
    is_hls: bool = False
    artwork_url: str = ""
    play_count: int = 0
    provider: str = ""
    confidence: float = 0.0
    attribution: str = ""
    extra: Dict[str, Any] = field(default_factory=dict)

    def to_legacy_dict(self) -> Dict[str, Any]:
        """Convert to the exact shape expected by VibeTunes Web/Android/Windows frontends."""
        out: Dict[str, Any] = {
            "id": self.id,
            "song": self.title,
            "title": self.title,
            "primary_artists": self.artist,
            "singers": self.artist,
            "artist": self.artist,
            "album": self.album,
            "duration": str(self.duration_sec or 0),
            "year": self.year or (self.release_date[:4] if self.release_date else ""),
            "release_date": self.release_date,
            "language": self.language,
            "genres": self.genres,
            "isrc": self.isrc,
            "mbid": self.mbid,
            "release_mbid": self.release_mbid,
            "videoId": self.video_id,
            "media_url": self.media_url,
            "media_preview_url": self.media_url,
            "isHls": self.is_hls or (".m3u8" in (self.media_url or "")),
            "image": self.artwork_url or "/static/fallback_cover.svg",
            "play_count": self.play_count,
            "source": self.provider,
            "provider": self.provider,
            "attribution": self.attribution,
        }
        if self.extra:
            out.update(self.extra)
        return out


class BaseProvider(ABC):
    name: str = "base"

    @abstractmethod
    def get_capabilities(self) -> ProviderCapabilities:
        raise NotImplementedError

    @abstractmethod
    def health_check(self) -> ProviderHealth:
        raise NotImplementedError


class MetadataProvider(BaseProvider, ABC):
    """Interface for metadata-only providers (MusicBrainz, Cover Art Archive, iTunes, Last.fm, Spotify Metadata)."""

    @abstractmethod
    def search_tracks(self, query: str, limit: int = 10) -> List[Track]:
        raise NotImplementedError

    def get_track(self, track_id: str) -> Optional[Track]:
        return None

    def search_artists(self, query: str, limit: int = 10) -> List[Dict[str, Any]]:
        return []

    def search_albums(self, query: str, limit: int = 10) -> List[Dict[str, Any]]:
        return []

    def get_artist_discography(self, artist_id: str, limit: int = 20) -> List[Dict[str, Any]]:
        return []


class StreamingProvider(BaseProvider, ABC):
    """Interface for streaming-capable providers (JioSaavn, YouTube Music, Gaana)."""

    @abstractmethod
    def search_tracks(self, query: str, limit: int = 10) -> List[Track]:
        raise NotImplementedError

    def get_track(self, track_id: str) -> Optional[Track]:
        return None

    @abstractmethod
    def resolve_stream(self, title: str, artist: str = "", duration_sec: int = 0, video_id: str = "") -> Optional[Track]:
        raise NotImplementedError
