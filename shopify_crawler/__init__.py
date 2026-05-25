"""
shopify-async-crawler
=====================

A self-healing async crawler for Shopify's public ``/products.json``
endpoint, with pHash image clustering and deterministic trend scoring.

Quick start
-----------
::

    import asyncio
    import aiohttp
    from shopify_crawler import fetch_all_products, ProxyManager

    async def main():
        proxies = ProxyManager(["http://proxy1:8080", "http://proxy2:8080"])
        async with aiohttp.ClientSession() as session:
            proxy = proxies.get()
            try:
                products = await fetch_all_products(session, "example.myshopify.com", proxy=proxy)
                proxies.report_success(proxy)
                print(f"Found {len(products)} products")
            except Exception:
                proxies.report_failure(proxy)
                raise

    asyncio.run(main())
"""

from .fetch import AntiBot403Error, RateLimitError, fetch_all_products, fetch_products_page
from .models import ShopifyProduct, StoreRecord, TrendScore
from .phash_cluster import ClusterResult, cluster_by_phash, compute_phash, hamming_distance
from .proxy_manager import ProxyManager
from .trend_scorer import build_time_series, rank_trends, score_cluster

__version__ = "0.1.0"
__author__ = "ddoook"
__license__ = "MIT"

__all__ = [
    # fetch
    "fetch_products_page",
    "fetch_all_products",
    "AntiBot403Error",
    "RateLimitError",
    # proxy
    "ProxyManager",
    # phash
    "compute_phash",
    "hamming_distance",
    "cluster_by_phash",
    "ClusterResult",
    # trend
    "build_time_series",
    "score_cluster",
    "rank_trends",
    # models
    "ShopifyProduct",
    "StoreRecord",
    "TrendScore",
]
