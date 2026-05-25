"""
Example: Crawl a list of Shopify stores concurrently and print product counts.

Usage
-----
    pip install shopify-async-crawler
    python examples/basic_crawl.py
"""

import asyncio
import aiohttp
from shopify_crawler import fetch_all_products, AntiBot403Error, ProxyManager

# Replace with your actual proxy list (or leave empty for direct connection)
PROXIES = [
    # "http://user:pass@proxy1:8080",
    # "http://user:pass@proxy2:8080",
]

# Public Shopify stores to crawl
STORES = [
    "gymshark.com",
    "allbirds.com",
    "ruggable.com",
]

MAX_CONCURRENT = 10  # simultaneous requests


async def crawl_store(
    session: aiohttp.ClientSession,
    domain: str,
    pm: ProxyManager,
) -> tuple[str, list[dict]]:
    proxy = pm.get()
    try:
        products = await fetch_all_products(session, domain, proxy=proxy)
        pm.report_success(proxy)
        return domain, products
    except AntiBot403Error:
        print(f"  [SKIP] {domain} — bot-blocking active (403)")
        return domain, []
    except Exception as exc:
        pm.report_failure(proxy)
        print(f"  [FAIL] {domain} — {exc}")
        return domain, []


async def main() -> None:
    pm = ProxyManager(PROXIES) if PROXIES else ProxyManager([])
    semaphore = asyncio.Semaphore(MAX_CONCURRENT)

    async def bounded(session: aiohttp.ClientSession, domain: str):
        async with semaphore:
            return await crawl_store(session, domain, pm)

    print(f"Crawling {len(STORES)} stores …")
    async with aiohttp.ClientSession() as session:
        results = await asyncio.gather(*[bounded(session, d) for d in STORES])

    total_products = 0
    for domain, products in results:
        print(f"  {domain}: {len(products)} products")
        total_products += len(products)

    print(f"\nTotal: {total_products} products across {len(STORES)} stores")
    if PROXIES:
        print("Proxy status:", pm.status())


if __name__ == "__main__":
    asyncio.run(main())
