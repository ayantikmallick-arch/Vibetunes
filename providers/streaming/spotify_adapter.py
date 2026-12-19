"""Official Spotify Web API MetadataProvider (authorized metadata/search only, no DRM audio extraction)."""

from __future__ import annotations

import base64
import json
import os
import time
import urllib.parse
import urllib.request
from typing import List, Optional

from ..core.interfaces import MetadataProvider, ProviderCapabilities, ProviderHealth, Track


class SpotifyWebApiProvider(MetadataProvider):
    name = "spotify"

    def __init__(self) -> None:
        self.client_id = os.environ.get("SPOTIFY_CLIENT_ID", "").strip()
        self.client_secret = os.environ.get("SPOTIFY_CLIENT_SECRET", "").strip()
        self._token: str = ""
        self._token_exp: float = 0.0

    def get_capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            metadata_search=True,
            artist_search=True,
            album_search=True,
            isrc_lookup=True,
            artwork_lookup=True,
            audio_streaming=False,
            requires_credentials=True,
        )

    def _get_token(self) -> Optional[str]:
        if not self.client_id or not self.client_secret:
            return None
        if self._token and time.time() < self._token_exp - 30:
            return self._token
        creds = base64.b64encode(f"{self.client_id}:{self.client_secret}".encode("utf-8")).decode("ascii")
        req = urllib.request.Request(
            "https://accounts.spotify.com/api/token",
            data=b"grant_type=client_credentials",
            method="POST",
            headers={
                "Authorization": f"Basic {creds}",
                "Content-Type": "application/x-www-form-urlencoded",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=4.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                self._token = data.get("access_token", "")
                self._token_exp = time.time() + int(data.get("expires_in", 3600))
                return self._token or None
        except Exception:
            return None

    def search_tracks(self, query: str, limit: int = 10) -> List[Track]:
        token = self._get_token()
        if not token or not query or not query.strip():
            return []
        qs = urllib.parse.urlencode({"q": query.strip(), "type": "track", "limit": min(20, limit)})
        req = urllib.request.Request(
            f"https://api.spotify.com/v1/search?{qs}",
            headers={"Authorization": f"Bearer {token}"},
        )
        try:
            with urllib.request.urlopen(req, timeout=4.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            items = ((data.get("tracks") or {}).get("items")) or []
            out: List[Track] = []
            for item in items:
                tid = item.get("id")
                title = (item.get("name") or "").strip()
                if not tid or not title:
                    continue
                artists = ", ".join(a.get("name", "") for a in (item.get("artists") or []) if a.get("name")) or "Artist"
                album_obj = item.get("album") or {}
                imgs = album_obj.get("images") or []
                art = imgs[0].get("url", "") if imgs else ""
                isrc = ((item.get("external_ids") or {}).get("isrc")) or ""
                out.append(
                    Track(
                        id=f"spotify_{tid}",
                        title=title,
                        artist=artists,
                        album=(album_obj.get("name") or "").strip(),
                        duration_sec=int((item.get("duration_ms") or 0) / 1000),
                        release_date=(album_obj.get("release_date") or ""),
                        year=(album_obj.get("release_date") or "")[:4],
                        isrc=isrc,
                        artwork_url=art,
                        provider=self.name,
                        attribution="Metadata by Spotify Web API",
                    )
                )
            return out
        except Exception:
            return []

    def health_check(self) -> ProviderHealth:
        if not self.client_id or not self.client_secret:
            return ProviderHealth(
                provider=self.name,
                status="unconfigured",
                latency_ms=0.0,
                message="SPOTIFY_CLIENT_ID / SPOTIFY_CLIENT_SECRET not configured",
                checked_at=time.time(),
            )
        t0 = time.time()
        tok = self._get_token()
        ms = (time.time() - t0) * 1000
        return ProviderHealth(
            provider=self.name,
            status="healthy" if tok else "degraded",
            latency_ms=round(ms, 2),
            message="Spotify Web API OAuth token acquired" if tok else "Failed to obtain Spotify token",
            checked_at=time.time(),
        )
