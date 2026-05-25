"""
Async Shopify /products.json fetcher with self-healing retry logic.

Key design decisions
--------------------
* Uses tenacity for exponential-backoff retry so transient failures (5xx,
  network blips) recover automatically — no human intervention needed.
* 403 → raises AntiBot403Error (non-retryable; store is blocking crawlers).
* 429 → honours Retry-After header before retrying.
* All failures are *missing data*, never *wrong data*: if a fetch ultimately
  fails it raises, and the caller routes to a Dead Letter Queue (DLQ).
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Optional

import aiohttp
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
    before_sleep_log,
)

logger = logging.getLogger(__name__)


class AntiBot403Error(Exception):
    """Raised when a store returns 403, indicating bot-blocking is active."""

    def __init__(self, domain: str) -> None:
        super().__init__(f"Store {domain!r} returned 403 — likely bot-blocked.")
        self.domain = domain


class RateLimitError(Exception):
    """Raised when a store enforces rate-limiting (429) after retries exhausted."""


def _make_retry_decorator(max_attempts: int = 3, min_wait: float = 4.0, max_wait: float = 30.0):
    """Build a tenacity retry decorator with the given parameters."""
    return retry(
        stop=stop_after_attempt(max_attempts),
        wait=wait_exponential(multiplier=2, min=min_wait, max=max_wait),
        retry=retry_if_exception_type((aiohttp.ClientError, asyncio.TimeoutError)),
        reraise=True,
        before_sleep=before_sleep_log(logger, logging.WARNING),
    )


async def fetch_products_page(
    session: aiohttp.ClientSession,
    domain: str,
    page: int = 1,
    limit: int = 250,
    proxy: Optional[str] = None,
    timeout_seconds: float = 15.0,
) -> list[dict[str, Any]]:
    """
    Fetch a single page from ``https://{domain}/products.json``.

    Parameters
    ----------
    session:
        A shared ``aiohttp.ClientSession`` (caller manages lifecycle).
    domain:
        Shopify store domain, e.g. ``"example.myshopify.com"``.
    page:
        Page number (1-indexed).
    limit:
        Products per page — Shopify caps this at 250.
    proxy:
        Optional HTTP proxy URL (``"http://user:pass@host:port"``).
    timeout_seconds:
        Per-request timeout.

    Returns
    -------
    list[dict]
        Raw product dicts from Shopify's JSON response.
        Returns an empty list when the page is beyond the last page.

    Raises
    ------
    AntiBot403Error
        Store is actively blocking crawlers — skip permanently.
    aiohttp.ClientError / asyncio.TimeoutError
        Transient failures — caller should retry via ``fetch_all_products``.
    """
    url = f"https://{domain}/products.json"
    params = {"limit": limit, "page": page}

    @_make_retry_decorator()
    async def _get() -> list[dict[str, Any]]:
        async with session.get(
            url,
            params=params,
            proxy=proxy,
            timeout=aiohttp.ClientTimeout(total=timeout_seconds),
            headers={"User-Agent": "shopify-async-crawler/0.1 (github.com/ddoook/shopify-async-crawler)"},
        ) as resp:
            # 403 → non-retryable; surface immediately
            if resp.status == 403:
                raise AntiBot403Error(domain)

            # 429 → honour Retry-After then let tenacity retry
            if resp.status == 429:
                retry_after = int(resp.headers.get("Retry-After", 60))
                logger.warning("Rate-limited by %s — sleeping %ds", domain, retry_after)
                await asyncio.sleep(retry_after)
                raise aiohttp.ClientResponseError(
                    resp.request_info, resp.history, status=429
                )

            resp.raise_for_status()
            data = await resp.json(content_type=None)
            return data.get("products", [])

    return await _get()


async def fetch_all_products(
    session: aiohttp.ClientSession,
    domain: str,
    proxy: Optional[str] = None,
    limit: int = 250,
    timeout_seconds: float = 15.0,
) -> list[dict[str, Any]]:
    """
    Paginate through all pages of ``/products.json`` for a given store.

    Stops as soon as a page returns fewer products than ``limit``
    (Shopify's implicit end-of-pagination signal).

    Parameters
    ----------
    session:
        Shared ``aiohttp.ClientSession``.
    domain:
        Shopify store domain.
    proxy:
        Optional HTTP proxy URL.
    limit:
        Products per page (max 250).
    timeout_seconds:
        Per-request timeout.

    Returns
    -------
    list[dict]
        All raw product dicts across all pages.
    """
    all_products: list[dict[str, Any]] = []
    page = 1

    while True:
        products = await fetch_products_page(
            session, domain, page=page, limit=limit,
            proxy=proxy, timeout_seconds=timeout_seconds,
        )
        all_products.extend(products)
        logger.debug("Fetched page %d from %s (%d products)", page, domain, len(products))

        # End-of-pagination: fewer items than requested means last page
        if len(products) < limit:
            break
        page += 1

    return all_products
