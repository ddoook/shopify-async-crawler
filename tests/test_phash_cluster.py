"""Tests for pHash clustering — Hamming distance and Union-Find clustering."""

import pytest
from shopify_crawler.phash_cluster import hamming_distance, cluster_by_phash, ClusterResult


# ---------------------------------------------------------------------------
# hamming_distance
# ---------------------------------------------------------------------------

def test_identical_hashes_have_zero_distance():
    assert hamming_distance(0xDEADBEEF, 0xDEADBEEF) == 0


def test_all_bits_differ():
    assert hamming_distance(0x0000000000000000, 0xFFFFFFFFFFFFFFFF) == 64


def test_single_bit_difference():
    assert hamming_distance(0b0000, 0b0001) == 1


def test_known_distance():
    # 0b1010 vs 0b1100 → XOR = 0b0110 → 2 bits
    assert hamming_distance(0b1010, 0b1100) == 2


# ---------------------------------------------------------------------------
# cluster_by_phash
# ---------------------------------------------------------------------------

def test_identical_hashes_form_one_cluster():
    hashes = [0xAAAA, 0xAAAA, 0xAAAA]
    result = cluster_by_phash(hashes, threshold=8)
    assert result.num_clusters == 1
    assert len(set(result.assignments)) == 1


def test_very_different_hashes_form_separate_clusters():
    # Hashes with Hamming distance >> 8
    hashes = [0x0000000000000000, 0xFFFFFFFFFFFFFFFF]
    result = cluster_by_phash(hashes, threshold=8)
    assert result.num_clusters == 2
    assert result.assignments[0] != result.assignments[1]


def test_none_hash_gets_sentinel_cluster():
    hashes = [0xAAAA, None, 0xAAAA]
    result = cluster_by_phash(hashes, threshold=8)
    assert result.assignments[1] == -1
    assert 1 in result.skipped_indices


def test_all_none_hashes():
    hashes = [None, None, None]
    result = cluster_by_phash(hashes, threshold=8)
    assert result.num_clusters == 0
    assert result.assignments == [-1, -1, -1]


def test_transitivity_creates_single_cluster():
    """
    A → B → C should all be in the same cluster even if A and C are
    individually above the threshold (Union-Find transitivity).
    """
    # A=0, B=4 (distance 1 bit), C=6 (distance 1 bit from B)
    # A vs C: distance may be > threshold, but A-B and B-C connect them
    a = 0b000
    b = 0b001   # 1 bit from a
    c = 0b011   # 1 bit from b, 2 bits from a

    result = cluster_by_phash([a, b, c], threshold=1)
    # All within 1-bit chain → same cluster
    assert result.num_clusters == 1


def test_empty_input():
    result = cluster_by_phash([], threshold=8)
    assert result.num_clusters == 0
    assert result.assignments == []
