"""Staleness detection for PageMaps.

Determines whether a cached PageMap is still valid for the current page state.
Uses a lightweight DOM fingerprint (element count + position hash) for fast checks
without full re-extraction.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from iris.mapper.page_map import PageMap


@dataclass
class StalenessResult:
    """Result of a staleness check."""

    is_stale: bool
    reason: str
    age_seconds: float
    element_count_delta: int = 0
    position_hash_changed: bool = False

    @property
    def confidence(self) -> float:
        """Confidence that the map is still valid (0.0 = definitely stale, 1.0 = fresh)."""
        if self.is_stale:
            return 0.0
        # Decay confidence with age
        age_factor = max(0.0, 1.0 - (self.age_seconds / MAX_AGE_SECONDS))
        return age_factor


# Maps older than this are always considered stale
MAX_AGE_SECONDS = 120.0

# Element count drift tolerance (absolute)
ELEMENT_COUNT_TOLERANCE = 3


def check_staleness_from_fingerprint(
    page_map: PageMap,
    fingerprint_json: str,
    *,
    max_age: float = MAX_AGE_SECONDS,
    count_tolerance: int = ELEMENT_COUNT_TOLERANCE,
) -> StalenessResult:
    """Check if a PageMap is stale using a lightweight DOM fingerprint.

    Args:
        page_map: The cached PageMap to validate.
        fingerprint_json: JSON from STALENESS_FINGERPRINT_JS execution.
        max_age: Maximum map age in seconds before forced staleness.
        count_tolerance: Acceptable element count drift.

    Returns:
        StalenessResult with is_stale flag and reason.
    """
    age = page_map.age_seconds

    # Age check
    if age > max_age:
        return StalenessResult(
            is_stale=True,
            reason=f"Map is {age:.0f}s old (max: {max_age:.0f}s)",
            age_seconds=age,
        )

    fingerprint = json.loads(fingerprint_json)
    current_count = fingerprint["element_count"]
    current_hash = fingerprint["position_hash"]

    # Element count check
    count_delta = abs(current_count - page_map.element_count)
    if count_delta > count_tolerance:
        return StalenessResult(
            is_stale=True,
            reason=f"Element count changed: {page_map.element_count} → {current_count} (delta: {count_delta})",
            age_seconds=age,
            element_count_delta=count_delta,
        )

    # Position hash check — recompute from PageMap for comparison
    map_hash = 0
    sorted_els = sorted(page_map.elements, key=lambda e: (e.bounds.x, e.bounds.y))
    for el in sorted_els[:20]:
        b = el.bounds
        map_hash += round(b.x * 100) + round(b.y * 100) + round(b.width * 10) + round(b.height * 10)

    hash_changed = current_hash != map_hash
    if hash_changed:
        return StalenessResult(
            is_stale=True,
            reason="Element positions changed (hash mismatch)",
            age_seconds=age,
            position_hash_changed=True,
        )

    return StalenessResult(
        is_stale=False,
        reason="Map is fresh",
        age_seconds=age,
        element_count_delta=count_delta,
        position_hash_changed=False,
    )


def check_staleness_by_age(page_map: PageMap, max_age: float = MAX_AGE_SECONDS) -> StalenessResult:
    """Quick age-only staleness check (no DOM fingerprint needed)."""
    age = page_map.age_seconds
    if age > max_age:
        return StalenessResult(
            is_stale=True,
            reason=f"Map is {age:.0f}s old (max: {max_age:.0f}s)",
            age_seconds=age,
        )
    return StalenessResult(
        is_stale=False,
        reason=f"Map is {age:.1f}s old (within {max_age:.0f}s limit)",
        age_seconds=age,
    )
