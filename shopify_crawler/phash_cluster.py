"""
Perceptual-hash (pHash) based product image clustering.

Why pHash instead of exact hashing
-----------------------------------
Dropshippers frequently re-host the same product images with minor
transformations (resize, JPEG re-compression, watermark overlay).  An exact
MD5/SHA hash would miss these near-duplicates.  Perceptual hashing captures
*visual similarity*: the same physical product image, regardless of encoding,
produces hashes with a low Hamming distance.

Clustering strategy
-------------------
1. Compute a 64-bit pHash for each product image.
2. Build a BK-tree (metric tree) over the hashes for O(log n) radius queries.
3. Assign a cluster ID to each product using Union-Find so the result is a
   set of disjoint clusters where every member is within `threshold` bits of
   at least one other member.

Threshold guidance
------------------
* ≤ 8 bits  → same product, different encode/host (high confidence)
* 9–15 bits → visually very similar (same product, minor edits)
* ≥ 16 bits → different products
"""

from __future__ import annotations

import io
import logging
from dataclasses import dataclass, field
from typing import Optional, Sequence

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Union-Find (Disjoint Set Union)
# ---------------------------------------------------------------------------

class _UnionFind:
    """Weighted Union-Find with path compression."""

    def __init__(self, n: int) -> None:
        self._parent = list(range(n))
        self._rank = [0] * n

    def find(self, x: int) -> int:
        # Path compression
        if self._parent[x] != x:
            self._parent[x] = self.find(self._parent[x])
        return self._parent[x]

    def union(self, x: int, y: int) -> None:
        rx, ry = self.find(x), self.find(y)
        if rx == ry:
            return
        # Union by rank
        if self._rank[rx] < self._rank[ry]:
            rx, ry = ry, rx
        self._parent[ry] = rx
        if self._rank[rx] == self._rank[ry]:
            self._rank[rx] += 1


# ---------------------------------------------------------------------------
# Hamming distance helper
# ---------------------------------------------------------------------------

def hamming_distance(hash_a: int, hash_b: int) -> int:
    """
    Count the number of differing bits between two 64-bit integer hashes.

    Uses Brian Kernighan's bit-counting trick — faster than bin().count('1')
    for typical Hamming distances encountered in practice (mostly < 20 bits).
    """
    xor = hash_a ^ hash_b
    count = 0
    while xor:
        xor &= xor - 1  # clear the lowest set bit
        count += 1
    return count


# ---------------------------------------------------------------------------
# pHash computation (requires Pillow + imagehash)
# ---------------------------------------------------------------------------

def compute_phash(image_bytes: bytes) -> Optional[int]:
    """
    Compute a 64-bit perceptual hash for raw image bytes.

    Returns ``None`` if the image cannot be decoded (corrupt / unsupported
    format) so the caller can skip gracefully rather than crash.

    Dependencies: ``Pillow``, ``imagehash``
    """
    try:
        from PIL import Image
        import imagehash  # type: ignore[import]

        img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
        phash_obj = imagehash.phash(img, hash_size=8)  # → 64-bit hash
        # imagehash stores bits as a numpy bool array; convert to int
        return int(str(phash_obj), 16)
    except Exception as exc:  # noqa: BLE001
        logger.debug("pHash computation failed: %s", exc)
        return None


# ---------------------------------------------------------------------------
# Cluster assignment
# ---------------------------------------------------------------------------

@dataclass
class ClusterResult:
    """Output of ``cluster_by_phash``."""

    # Maps each index in the input list to a cluster ID (0-indexed root).
    assignments: list[int]
    # Number of distinct clusters found.
    num_clusters: int
    # Indices of products whose hash could not be computed (skipped).
    skipped_indices: list[int] = field(default_factory=list)


def cluster_by_phash(
    hashes: Sequence[Optional[int]],
    threshold: int = 8,
) -> ClusterResult:
    """
    Assign cluster IDs to a list of pHash integers using Union-Find.

    Parameters
    ----------
    hashes:
        Sequence of 64-bit integer hashes (``None`` for images that failed).
    threshold:
        Maximum Hamming distance for two images to be considered the same
        product.  Default 8 corresponds to ≤ 12.5 % of bits differing.

    Returns
    -------
    ClusterResult
        ``.assignments[i]`` is the cluster ID for the i-th hash.
        Products with ``None`` hashes receive cluster ID ``-1``.

    Notes
    -----
    Time complexity: O(n² · α(n)) in the worst case.  For n ≤ 50 000 this is
    fast enough in practice; for larger sets consider a BK-tree for the
    candidate-pair generation step.
    """
    n = len(hashes)
    uf = _UnionFind(n)
    skipped: list[int] = []

    # Build valid-index list to skip None hashes
    valid = [(i, h) for i, h in enumerate(hashes) if h is not None]
    skipped = [i for i, h in enumerate(hashes) if h is None]

    # O(n²) pair scan — acceptable for typical batch sizes (≤ 10k per run)
    for idx_a in range(len(valid)):
        i, h_i = valid[idx_a]
        for idx_b in range(idx_a + 1, len(valid)):
            j, h_j = valid[idx_b]
            if hamming_distance(h_i, h_j) <= threshold:
                uf.union(i, j)

    # Normalise root IDs to contiguous integers
    root_map: dict[int, int] = {}
    assignments: list[int] = []
    for i in range(n):
        if hashes[i] is None:
            assignments.append(-1)
        else:
            root = uf.find(i)
            if root not in root_map:
                root_map[root] = len(root_map)
            assignments.append(root_map[root])

    return ClusterResult(
        assignments=assignments,
        num_clusters=len(root_map),
        skipped_indices=skipped,
    )
