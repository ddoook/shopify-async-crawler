"""Tests for deterministic trend scoring."""

import pytest
from datetime import date, datetime
from shopify_crawler.trend_scorer import build_time_series, score_cluster, rank_trends, _ClusterTimeSeries


def _make_ts(cluster_id: int, entries: list[tuple[str, str]]) -> _ClusterTimeSeries:
    """Helper: entries = [(domain, 'YYYY-MM-DD'), ...]"""
    from datetime import datetime
    from shopify_crawler.trend_scorer import build_time_series
    raw = {cluster_id: [(domain, datetime.fromisoformat(day)) for domain, day in entries]}
    return build_time_series(raw)[cluster_id]


def test_accelerating_trend_score_above_one():
    # 10 new stores this week, historical avg = 2/week → score = 5.0
    as_of = date(2025, 5, 25)
    entries = (
        # This week (May 18–25)
        [(f"store-{i}.com", "2025-05-20") for i in range(10)]
        # Historical weeks: 2 stores each
        + [(f"h1-{i}.com", "2025-05-10") for i in range(2)]
        + [(f"h2-{i}.com", "2025-05-03") for i in range(2)]
        + [(f"h3-{i}.com", "2025-04-26") for i in range(2)]
        + [(f"h4-{i}.com", "2025-04-19") for i in range(2)]
    )
    ts = _make_ts(0, entries)
    result = score_cluster(ts, as_of=as_of)
    assert result is not None
    assert result.score > 1.0
    assert result.new_stores_7d == 10


def test_stable_trend_score_near_one():
    as_of = date(2025, 5, 25)
    # Same 3 stores each week for 5 weeks
    entries = []
    for week_offset, prefix in enumerate(["a", "b", "c", "d", "e"]):
        day = date(2025, 5, 25) - __import__("datetime").timedelta(days=week_offset * 7 + 2)
        entries += [(f"{prefix}-{i}.com", day.isoformat()) for i in range(3)]
    ts = _make_ts(1, entries)
    result = score_cluster(ts, as_of=as_of)
    assert result is not None
    assert 0.8 <= result.score <= 1.2  # roughly stable


def test_no_data_returns_none():
    ts = _make_ts(2, [])
    result = score_cluster(ts, as_of=date(2025, 5, 25))
    assert result is None


def test_rank_trends_sorted_descending():
    as_of = date(2025, 5, 25)
    series = {}
    for cid, count in [(0, 10), (1, 1), (2, 5)]:
        entries = [(f"s-{cid}-{i}.com", "2025-05-20") for i in range(count)]
        entries += [(f"h-{cid}.com", "2025-05-10")]  # minimal history
        series.update(build_time_series({cid: [(d, datetime.fromisoformat(day)) for d, day in entries]}))

    ranked = rank_trends(series, top_n=10, as_of=as_of)
    scores = [r.score for r in ranked]
    assert scores == sorted(scores, reverse=True)


def test_rank_trends_top_n_limit():
    as_of = date(2025, 5, 25)
    series = {}
    for cid in range(20):
        entries = [(f"s-{cid}-{i}.com", "2025-05-20") for i in range(cid + 1)]
        entries += [(f"h-{cid}.com", "2025-05-10")]
        series.update(build_time_series({cid: [(d, datetime.fromisoformat(day)) for d, day in entries]}))

    ranked = rank_trends(series, top_n=5, as_of=as_of)
    assert len(ranked) <= 5
