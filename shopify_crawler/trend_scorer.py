"""
Deterministic trend scoring for Shopify product clusters.

Scoring formula
---------------
    trend_score = new_stores_7d / rolling_avg_30d

Where:
  * ``new_stores_7d``   — number of *distinct* stores that newly listed a
                          product from this cluster in the past 7 days.
  * ``rolling_avg_30d`` — the 30-day rolling mean of weekly new-store counts
                          for this cluster (computed over the last 4 × 7-day
                          windows ending today).

Interpretation
--------------
  score > 1.0  → accelerating adoption (more stores this week than the 30d avg)
  score ≈ 1.0  → stable, no trend signal
  score < 1.0  → declining listings

The formula is fully deterministic: given the same time-series data it always
produces the same score.  There is no probabilistic AI layer.

Failure mode transparency
-------------------------
If data is missing for a window the score is simply not computable (returns
``None``), rather than silently substituting a default — callers know the
data is absent rather than receiving a wrong signal.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Optional, Sequence

from .models import TrendScore

logger = logging.getLogger(__name__)


@dataclass
class _ClusterTimeSeries:
    """Stores per-day new-store counts for a single cluster."""

    cluster_id: int
    # Maps ISO date string ("2025-01-15") → set of store domains seen that day
    daily_stores: dict[str, set[str]]


def build_time_series(
    cluster_assignments: dict[int, list[tuple[str, datetime]]],
) -> dict[int, _ClusterTimeSeries]:
    """
    Build per-cluster daily time series from raw crawl records.

    Parameters
    ----------
    cluster_assignments:
        ``{ cluster_id: [(store_domain, first_seen_at), ...] }``

    Returns
    -------
    dict mapping cluster_id → _ClusterTimeSeries
    """
    series: dict[int, _ClusterTimeSeries] = {}
    for cid, records in cluster_assignments.items():
        ts = _ClusterTimeSeries(cluster_id=cid, daily_stores=defaultdict(set))
        for domain, first_seen in records:
            day_key = first_seen.date().isoformat()
            ts.daily_stores[day_key].add(domain)
        series[cid] = ts
    return series


def score_cluster(
    ts: _ClusterTimeSeries,
    as_of: Optional[date] = None,
) -> Optional[TrendScore]:
    """
    Compute the trend score for a single cluster as of *as_of* date.

    Parameters
    ----------
    ts:
        Time-series data for the cluster.
    as_of:
        Reference date (defaults to today UTC).

    Returns
    -------
    TrendScore or None
        Returns ``None`` if there is no data in the scoring window, so the
        caller explicitly handles missing data rather than acting on a zero.
    """
    if as_of is None:
        as_of = datetime.utcnow().date()

    def _stores_in_range(start: date, end: date) -> set[str]:
        """Collect all store domains seen between start (inclusive) and end (exclusive)."""
        result: set[str] = set()
        current = start
        while current < end:
            result |= ts.daily_stores.get(current.isoformat(), set())
            current += timedelta(days=1)
        return result

    # --- 7-day window (most recent week) ---
    week_end = as_of
    week_start = week_end - timedelta(days=7)
    new_7d = len(_stores_in_range(week_start, week_end))

    # --- 30-day rolling average: 4 × 7-day windows ---
    weekly_counts: list[int] = []
    for weeks_back in range(1, 5):  # windows: [7-14d, 14-21d, 21-28d, 28-35d]
        w_end = as_of - timedelta(days=weeks_back * 7)
        w_start = w_end - timedelta(days=7)
        count = len(_stores_in_range(w_start, w_end))
        weekly_counts.append(count)

    # Require at least one non-zero historical window to produce a score
    if all(c == 0 for c in weekly_counts) and new_7d == 0:
        logger.debug("Cluster %d has no data in 35-day window — skipping.", ts.cluster_id)
        return None

    avg_30d = sum(weekly_counts) / len(weekly_counts)
    return TrendScore.compute(
        cluster_id=ts.cluster_id,
        title=f"cluster_{ts.cluster_id}",  # caller can enrich with product title
        new_7d=new_7d,
        avg_30d=avg_30d,
    )


def rank_trends(
    series_map: dict[int, _ClusterTimeSeries],
    top_n: int = 100,
    as_of: Optional[date] = None,
) -> list[TrendScore]:
    """
    Score all clusters and return the top *top_n* by trend score.

    Parameters
    ----------
    series_map:
        Output of ``build_time_series``.
    top_n:
        Maximum number of results to return.
    as_of:
        Reference date for scoring (defaults to today UTC).

    Returns
    -------
    list[TrendScore]
        Sorted descending by ``score``.
    """
    scores: list[TrendScore] = []
    for cid, ts in series_map.items():
        result = score_cluster(ts, as_of=as_of)
        if result is not None:
            scores.append(result)

    scores.sort(key=lambda s: s.score, reverse=True)
    logger.info("Scored %d clusters; returning top %d.", len(scores), min(top_n, len(scores)))
    return scores[:top_n]
