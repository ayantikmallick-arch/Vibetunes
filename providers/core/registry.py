"""Central ProviderRegistry for VibeTunes metadata and streaming adapters."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Dict, List, Optional

from .health import ProviderHealthMonitor
from .interfaces import MetadataProvider, ProviderHealth, StreamingProvider


class ProviderRegistry:
    def __init__(self) -> None:
        self.metadata_providers: Dict[str, MetadataProvider] = {}
        self.streaming_providers: Dict[str, StreamingProvider] = {}
        self.health_monitor = ProviderHealthMonitor()

    def register_metadata(self, provider: MetadataProvider) -> None:
        self.metadata_providers[provider.name] = provider

    def register_streaming(self, provider: StreamingProvider) -> None:
        self.streaming_providers[provider.name] = provider

    def get_metadata(self, name: str) -> Optional[MetadataProvider]:
        return self.metadata_providers.get(name)

    def get_streaming(self, name: str) -> Optional[StreamingProvider]:
        return self.streaming_providers.get(name)

    def check_all_health(self, timeout_sec: float = 4.0) -> Dict[str, Dict]:
        all_providers = list(self.metadata_providers.values()) + list(self.streaming_providers.values())
        results: Dict[str, Dict] = {}
        pool = ThreadPoolExecutor(max_workers=max(1, len(all_providers)))
        futs = {pool.submit(p.health_check): p for p in all_providers}
        try:
            for fut in as_completed(futs, timeout=timeout_sec):
                p = futs[fut]
                try:
                    h: ProviderHealth = fut.result()
                    results[p.name] = {**h.to_dict(), "capabilities": p.get_capabilities().to_dict()}
                except Exception as exc:
                    results[p.name] = {
                        "provider": p.name,
                        "status": "unavailable",
                        "message": str(exc)[:180],
                        "capabilities": p.get_capabilities().to_dict(),
                    }
        except Exception:
            for fut, p in futs.items():
                if p.name not in results:
                    results[p.name] = {
                        "provider": p.name,
                        "status": "unavailable",
                        "message": "health check timed out",
                        "capabilities": p.get_capabilities().to_dict(),
                    }
        finally:
            pool.shutdown(wait=False, cancel_futures=True)
        return results
