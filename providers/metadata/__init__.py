"""Metadata provider adapters."""

from .musicbrainz_adapter import MusicBrainzProvider
from .cover_art_adapter import CoverArtArchiveProvider
from .itunes_adapter import ITunesMetadataProvider
from .lastfm_adapter import LastFmMetadataProvider

__all__ = [
    "CoverArtArchiveProvider",
    "ITunesMetadataProvider",
    "LastFmMetadataProvider",
    "MusicBrainzProvider",
]
