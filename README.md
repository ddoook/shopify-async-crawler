# shopify-async-crawler

[![PyPI version](https://img.shields.io/pypi/v/shopify-async-crawler.svg)](https://pypi.org/project/shopify-async-crawler/)
[![Python](https://img.shields.io/pypi/pyversions/shopify-async-crawler.svg)](https://pypi.org/project/shopify-async-crawler/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![CI](https://github.com/ddoook/shopify-async-crawler/actions/workflows/ci.yml/badge.svg)](https://github.com/ddoook/shopify-async-crawler/actions)

A **self-healing async crawler** for Shopify's public `/products.json` endpoint, with built-in proxy rotation, pHash image clustering, and deterministic trend scoring.

Built for anyone doing cross-store e-commerce intelligence at scale — dropshippers, brand IP protection, market researchers, VC due diligence.

---

## Why this exists

Shopify exposes a public `/products.json` endpoint on every store. Crawling it at scale (100 000+ stores) is non-trivial:

| Problem | What this library does |
|---|---|
| Transient 5xx / network timeouts | Exponential-backoff retry via `tenacity` |
| Rate-limiting (429) | Honors `Retry-After` header automatically |
| Bot-blocking (403) | Raises `AntiBot403Error` — skip, don't retry |
| IP bans on proxies | 2-hour auto-quarantine + graceful direct fallback |
| Duplicate products across stores | pHash image clustering (Hamming distance ≤ 8) |
| "Is this trending?" | Deterministic weekly trend score (no AI, no guessing) |

All failure modes surface as **missing data**, never **wrong data**. The pipeline degrades gracefully: if a store is unreachable you get no record for it — not a corrupted one.

---

## Installation

```bash
pip install shopify-async-crawler
```

Optional dependencies for pHash (required for image clustering):

```bash
pip install "shopify-async-crawler[phash]"
# installs Pillow + imagehash
```

---

## Quick start

### Fetch all products from a single store

```python
import asyncio
import aiohttp
from shopify_crawler import fetch_all_products, ProxyManager

async def main():
    pm = ProxyManager(["http://proxy1:8080", "http://proxy2:8080"])

    async with aiohttp.ClientSession() as session:
        proxy = pm.get()
        try:
            products = await fetch_all_products(
                session, "gymshark.com", proxy=proxy
            )
            pm.report_success(proxy)
            print(f"Found {len(products)} products")
        except Exception:
            pm.report_failure(proxy)
            raise

asyncio.run(main())
```

### Crawl multiple stores concurrently

```python
import asyncio
import aiohttp
from shopify_crawler import fetch_all_products, AntiBot403Error, ProxyManager

STORES = [
    "gymshark.com",
    "allbirds.com",
    "bombas.com",
    # ... up to 100 000 domains
]

async def crawl_store(session, domain, pm):
    proxy = pm.get()
    try:
        products = await fetch_all_products(session, domain, proxy=proxy)
        pm.report_success(proxy)
        return domain, products
    except AntiBot403Error:
        print(f"{domain} is bot-blocking — skipping permanently")
        return domain, []
    except Exception as exc:
        pm.report_failure(proxy)
        print(f"{domain} failed: {exc}")
        return domain, []

async def main():
    pm = ProxyManager(["http://proxy1:8080", "http://proxy2:8080"])
    semaphore = asyncio.Semaphore(50)  # max 50 concurrent requests

    async def bounded(session, domain):
        async with semaphore:
            return await crawl_store(session, domain, pm)

    async with aiohttp.ClientSession() as session:
        results = await asyncio.gather(*[bounded(session, d) for d in STORES])

    total = sum(len(products) for _, products in results)
    print(f"Crawled {len(STORES)} stores — {total} products total")

asyncio.run(main())
```

### Cluster products by image similarity

```python
import httpx
from shopify_crawler import compute_phash, cluster_by_phash

# image_urls: list of URLs from crawled products
image_bytes_list = [httpx.get(url).content for url in image_urls]
hashes = [compute_phash(b) for b in image_bytes_list]

result = cluster_by_phash(hashes, threshold=8)
print(f"Found {result.num_clusters} unique products across {len(hashes)} listings")
```

### Score trending products

```python
from datetime import datetime
from shopify_crawler import build_time_series, rank_trends

# cluster_data: {cluster_id: [(store_domain, first_seen_datetime), ...]}
cluster_data = {
    0: [("store-a.com", datetime(2025, 5, 18)), ("store-b.com", datetime(2025, 5, 19))],
    1: [("store-c.com", datetime(2025, 4, 1))],  # old, not trending
}

series = build_time_series(cluster_data)
top_trends = rank_trends(series, top_n=10)

for t in top_trends:
    print(f"Cluster {t.cluster_id}: score={t.score:.2f} ({t.new_stores_7d} new stores this week)")
```

---

## Architecture

```
┌─────────────────────────────────────────────────────────┐
│                   shopify-async-crawler                 │
│                                                         │
│  fetch.py           proxy_manager.py                    │
│  ┌──────────────┐   ┌──────────────┐                   │
│  │ fetch_all_   │   │ ProxyManager │                   │
│  │ products()   │◄──│ .get()       │                   │
│  │              │   │ .report_*()  │                   │
│  │ • tenacity   │   │              │                   │
│  │   retry      │   │ • round-robin│                   │
│  │ • 403 / 429  │   │ • 2h quarant.│                   │
│  │   handling   │   │ • direct     │                   │
│  └──────┬───────┘   │   fallback   │                   │
│         │           └──────────────┘                   │
│         ▼                                               │
│  phash_cluster.py        trend_scorer.py                │
│  ┌──────────────┐        ┌──────────────┐              │
│  │ compute_     │        │ build_time_  │              │
│  │ phash()      │        │ series()     │              │
│  │              │        │              │              │
│  │ cluster_by_  │        │ rank_trends()│              │
│  │ phash()      │        │              │              │
│  │              │        │ score =      │              │
│  │ • Union-Find │        │  7d / avg30d │              │
│  │ • Hamming ≤8 │        │ (deterministic)             │
│  └──────────────┘        └──────────────┘              │
└─────────────────────────────────────────────────────────┘
```

---

## Failure modes

| What fails | What you observe | What you do NOT observe |
|---|---|---|
| Store is unreachable | `StoreRecord.last_status = 5xx` | Wrong product data |
| Proxy is banned | Proxy quarantined for 2h; others take over | Silent incorrect results |
| Image URL is 404 | `compute_phash()` returns `None`; product skipped in clustering | Wrong cluster assignment |
| Trend data window is empty | `score_cluster()` returns `None` | Score of 0 treated as declining |

---

## API reference

### `fetch_products_page(session, domain, page, limit, proxy, timeout_seconds)`
Fetch a single page of products. Returns raw `list[dict]`.

### `fetch_all_products(session, domain, proxy, limit, timeout_seconds)`
Paginate through all pages. Returns all products as `list[dict]`.

### `ProxyManager(proxy_urls, quarantine_hours=2.0)`
Thread-safe proxy rotator.
- `.get()` → URL string or `None` (direct connection)
- `.report_failure(url)` → increments failure counter; quarantines at threshold
- `.report_success(url)` → resets failure counter
- `.status()` → dict snapshot of all proxy states

### `compute_phash(image_bytes) → int | None`
64-bit perceptual hash of raw image bytes. Returns `None` on decode failure.

### `cluster_by_phash(hashes, threshold=8) → ClusterResult`
Assign cluster IDs using Union-Find over Hamming-distance pairs.

### `hamming_distance(hash_a, hash_b) → int`
Count differing bits between two 64-bit integers.

### `build_time_series(cluster_assignments) → dict`
Build per-cluster daily store-count time series.

### `score_cluster(ts, as_of=None) → TrendScore | None`
Compute trend score for one cluster. Returns `None` if no data.

### `rank_trends(series_map, top_n=100, as_of=None) → list[TrendScore]`
Score all clusters and return top N sorted by score descending.

---

## Contributing

PRs welcome. Please open an issue first for substantial changes.

```bash
git clone https://github.com/ddoook/shopify-async-crawler
cd shopify-async-crawler
pip install -e ".[dev,phash]"
pytest
```

---

## License

MIT — see [LICENSE](LICENSE).
