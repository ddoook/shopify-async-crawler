"""
Data models for shopify-async-crawler.
All models are plain dataclasses — no ORM dependency.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional


@dataclass
class ShopifyProduct:
    """A single product scraped from a Shopify /products.json endpoint."""

    id: int
    store_domain: str
    title: str
    handle: str
    vendor: str
    product_type: str
    tags: list[str]
    image_urls: list[str]
    price_min: float
    price_max: float
    created_at: datetime
    updated_at: datetime
    crawled_at: datetime = field(default_factory=datetime.utcnow)

    # Populated by pHash clustering stage
    phash_primary: Optional[str] = None      # 64-bit hex string of primary image
    cluster_id: Optional[int] = None


@dataclass
class StoreRecord:
    """Lightweight store metadata used by the crawler queue."""

    domain: str
    last_crawled_at: Optional[datetime] = None
    product_count: int = 0
    # HTTP status of last crawl attempt (200, 403, 429, …)
    last_status: Optional[int] = None
    consecutive_failures: int = 0


@dataclass
class TrendScore:
    """Computed trend score for a product cluster."""

    cluster_id: int
    # Representative product title in the cluster
    title: str
    # Number of stores that newly listed this cluster in the past 7 days
    new_stores_7d: int
    # Rolling 30-day average of new stores per week
    avg_stores_30d: float
    # score = new_stores_7d / avg_stores_30d  (>1.0 means accelerating)
    score: float
    computed_at: datetime = field(default_factory=datetime.utcnow)

    @classmethod
    def compute(cls, cluster_id: int, title: str, new_7d: int, avg_30d: float) -> "TrendScore":
        """Factory that calculates the score and guards against division by zero."""
        score = new_7d / avg_30d if avg_30d > 0 else float(new_7d)
        return cls(
            cluster_id=cluster_id,
            title=title,
            new_stores_7d=new_7d,
            avg_stores_30d=avg_30d,
            score=round(score, 4),
        )
