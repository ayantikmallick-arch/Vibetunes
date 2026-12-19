"""Provider health tracking with cooldowns and latency metrics."""

from __future__ import annotations

import threading
import time
from typing import Dict

from .interfaces import ProviderHealth


class ProviderHealthMonitor:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._cooldowns: Dict[str, float] = {}
        self._stats: Dict[str, Dict[str, float]] = {}

    def record_success(self, provider: str, latency_ms: float) -> None:
        with self._lock:
            st = self._stats.setdefault(provider, {"ok": 0, "err": 0, "last_ms": 0.0, "last_ts": 0.0})
            st["ok"] += 1
            st["last_ms"] = round(latency_ms, 2)
            st["last_ts"] = time.time()
            self._cooldowns.pop(provider, None)

    def record_failure(self, provider: str, cooldown_sec: float = 0.0) -> None:
        with self._lock:
            st = self._stats.setdefault(provider, {"ok": 0, "err": 0, "last_ms": 0.0, "last_ts": 0.0})
            st["err"] += 1
            st["last_ts"] = time.time()
            if cooldown_sec > 0:
                self._cooldowns[provider] = time.time() + cooldown_sec

    def is_in_cooldown(self, provider: str) -> bool:
        with self._lock:
            until = self._cooldowns.get(provider, 0.0)
            if until and time.time() < until:
                return True
            if until:
                self._cooldowns.pop(provider, None)
            return False

    def summary(self) -> Dict[str, Dict[str, float]]:
        with self._lock:
            return {k: dict(v) for k, v in self._stats.items()}
