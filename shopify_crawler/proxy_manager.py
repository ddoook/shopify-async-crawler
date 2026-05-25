"""
Proxy rotation manager with automatic ban detection and 2-hour quarantine.

Design goals
------------
* Thread-safe for use with asyncio (uses a threading.Lock for state mutations
  so it can safely be shared across concurrent coroutines via asyncio.to_thread
  if needed, or simply within a single event loop).
* Transparent fallback to direct connection when all proxies are quarantined.
  Shopify's /products.json is a public endpoint; many stores respond without
  a proxy, so this degrades gracefully rather than stopping the pipeline.
* Quarantine duration is configurable — default 2 hours to outlast typical
  IP-block TTLs used by Shopify's Fastly CDN.
"""

from __future__ import annotations

import logging
import random
import threading
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Optional, Sequence

logger = logging.getLogger(__name__)

# A failure count at or above this threshold triggers quarantine.
_FAIL_THRESHOLD = 5


@dataclass
class _ProxyState:
    """Internal mutable state for a single proxy URL."""

    url: str
    fail_count: int = 0
    banned_until: Optional[datetime] = None

    @property
    def is_available(self) -> bool:
        """True if the proxy is not quarantined and below the failure threshold."""
        if self.banned_until and datetime.utcnow() < self.banned_until:
            return False
        # Reset failure count if the quarantine window has passed
        if self.banned_until and datetime.utcnow() >= self.banned_until:
            self.fail_count = 0
            self.banned_until = None
        return self.fail_count < _FAIL_THRESHOLD

    def record_failure(self, quarantine_hours: float = 2.0) -> None:
        """Increment the failure counter and quarantine if threshold is reached."""
        self.fail_count += 1
        if self.fail_count >= _FAIL_THRESHOLD:
            self.banned_until = datetime.utcnow() + timedelta(hours=quarantine_hours)
            logger.warning(
                "Proxy %s quarantined until %s after %d failures.",
                self.url,
                self.banned_until.isoformat(),
                self.fail_count,
            )

    def record_success(self) -> None:
        """Reset failure state on a successful request."""
        self.fail_count = 0
        self.banned_until = None


class ProxyManager:
    """
    Round-robin proxy rotation with automatic ban quarantine.

    Usage
    -----
    >>> pm = ProxyManager(["http://p1:8080", "http://p2:8080"])
    >>> proxy = pm.get()          # returns a URL string or None (direct)
    >>> pm.report_failure(proxy)  # called when a request fails
    >>> pm.report_success(proxy)  # called on success to reset failure count

    Parameters
    ----------
    proxy_urls:
        List of proxy URLs in ``http://[user:pass@]host:port`` format.
    quarantine_hours:
        How long a proxy stays quarantined after reaching the failure threshold.
    """

    def __init__(
        self,
        proxy_urls: Sequence[str],
        quarantine_hours: float = 2.0,
    ) -> None:
        self._states: dict[str, _ProxyState] = {
            url: _ProxyState(url=url) for url in proxy_urls
        }
        self._quarantine_hours = quarantine_hours
        self._lock = threading.Lock()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def get(self) -> Optional[str]:
        """
        Return a random available proxy URL, or ``None`` to use a direct connection.

        Returns ``None`` (direct connection fallback) when all proxies are
        quarantined — the pipeline keeps running at reduced throughput rather
        than stopping entirely.
        """
        with self._lock:
            available = [s for s in self._states.values() if s.is_available]
            if not available:
                logger.warning(
                    "All %d proxies are quarantined — falling back to direct connection.",
                    len(self._states),
                )
                return None
            chosen = random.choice(available)
            return chosen.url

    def report_failure(self, proxy_url: Optional[str]) -> None:
        """Record a failed request for *proxy_url* (no-op if ``None``)."""
        if proxy_url is None:
            return
        with self._lock:
            state = self._states.get(proxy_url)
            if state:
                state.record_failure(self._quarantine_hours)

    def report_success(self, proxy_url: Optional[str]) -> None:
        """Reset the failure counter for *proxy_url* after a successful request."""
        if proxy_url is None:
            return
        with self._lock:
            state = self._states.get(proxy_url)
            if state:
                state.record_success()

    # ------------------------------------------------------------------
    # Diagnostics
    # ------------------------------------------------------------------

    def status(self) -> dict[str, dict]:
        """Return a snapshot of all proxy states (useful for monitoring)."""
        with self._lock:
            return {
                url: {
                    "available": s.is_available,
                    "fail_count": s.fail_count,
                    "banned_until": s.banned_until.isoformat() if s.banned_until else None,
                }
                for url, s in self._states.items()
            }

    @property
    def available_count(self) -> int:
        """Number of proxies not currently quarantined."""
        with self._lock:
            return sum(1 for s in self._states.values() if s.is_available)

    def __repr__(self) -> str:
        return (
            f"ProxyManager(total={len(self._states)}, "
            f"available={self.available_count})"
        )
