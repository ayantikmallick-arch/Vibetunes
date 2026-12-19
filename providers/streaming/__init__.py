"""Streaming and Spotify metadata provider adapters."""

from .jiosaavn_adapter import JioSaavnProvider
from .youtube_music_adapter import YouTubeMusicProvider
from .gaana_adapter import GaanaProvider
from .spotify_adapter import SpotifyWebApiProvider
from .bhariyamusic_adapter import BhariyaMusicProvider

__all__ = [
    "BhariyaMusicProvider",
    "GaanaProvider",
    "JioSaavnProvider",
    "SpotifyWebApiProvider",
    "YouTubeMusicProvider",
]
