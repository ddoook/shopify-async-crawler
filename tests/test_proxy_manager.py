"""Tests for ProxyManager — ban detection, quarantine, and fallback behaviour."""

import pytest
from datetime import datetime, timedelta
from shopify_crawler.proxy_manager import ProxyManager, _FAIL_THRESHOLD


def test_get_returns_proxy_when_available():
    pm = ProxyManager(["http://p1:8080", "http://p2:8080"])
    proxy = pm.get()
    assert proxy in {"http://p1:8080", "http://p2:8080"}


def test_proxy_quarantined_after_threshold_failures():
    pm = ProxyManager(["http://p1:8080"])
    for _ in range(_FAIL_THRESHOLD):
        pm.report_failure("http://p1:8080")
    # Only proxy is quarantined — fallback to direct (None)
    assert pm.get() is None


def test_fallback_to_direct_when_all_quarantined():
    pm = ProxyManager(["http://p1:8080", "http://p2:8080"])
    for url in ["http://p1:8080", "http://p2:8080"]:
        for _ in range(_FAIL_THRESHOLD):
            pm.report_failure(url)
    assert pm.get() is None


def test_success_resets_failure_count():
    pm = ProxyManager(["http://p1:8080"])
    for _ in range(_FAIL_THRESHOLD - 1):
        pm.report_failure("http://p1:8080")
    pm.report_success("http://p1:8080")
    # Failure count reset — proxy should be available
    assert pm.get() == "http://p1:8080"


def test_available_count():
    pm = ProxyManager(["http://p1:8080", "http://p2:8080"])
    assert pm.available_count == 2
    for _ in range(_FAIL_THRESHOLD):
        pm.report_failure("http://p1:8080")
    assert pm.available_count == 1


def test_report_failure_none_is_noop():
    """Passing None (direct connection) to report_failure should not raise."""
    pm = ProxyManager(["http://p1:8080"])
    pm.report_failure(None)  # should not raise
    assert pm.available_count == 1


def test_status_snapshot():
    pm = ProxyManager(["http://p1:8080"])
    status = pm.status()
    assert "http://p1:8080" in status
    assert status["http://p1:8080"]["available"] is True
    assert status["http://p1:8080"]["fail_count"] == 0
