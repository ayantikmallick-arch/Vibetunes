"""Centralized modular provider registry and resolvers for VibeTunes."""

from __future__ import annotations

from .core.fallback import ProviderFallback
from .core.metadata_resolver import MetadataResolver
from .core.registry import ProviderRegistry
from .metadata import (
    CoverArtArchiveProvider,
    ITunesMetadataProvider,
    LastFmMetadataProvider,
    MusicBrainzProvider,
)
from .streaming import (
    BhariyaMusicProvider,
    GaanaProvider,
    JioSaavnProvider,
    SpotifyWebApiProvider,
    YouTubeMusicProvider,
)


def build_default_registry() -> ProviderRegistry:
    reg = ProviderRegistry()
    # Metadata providers (MusicBrainz primary + Cover Art Archive + iTunes + optional Last.fm & Spotify)
    reg.register_metadata(MusicBrainzProvider())
    reg.register_metadata(CoverArtArchiveProvider())
    reg.register_metadata(ITunesMetadataProvider())
    reg.register_metadata(LastFmMetadataProvider())
    reg.register_metadata(SpotifyWebApiProvider())

    # Streaming providers
    reg.register_streaming(JioSaavnProvider())
    reg.register_streaming(GaanaProvider())
    reg.register_streaming(YouTubeMusicProvider())
    reg.register_streaming(BhariyaMusicProvider())
    return reg


provider_registry = build_default_registry()
metadata_resolver = MetadataResolver(provider_registry)
provider_fallback = ProviderFallback(provider_registry)

__all__ = [
    "build_default_registry",
    "metadata_resolver",
    "provider_fallback",
    "provider_registry",
]
