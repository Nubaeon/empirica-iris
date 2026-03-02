"""Fuzzy element matching — resolve lesson step targets against PageMap elements.

Matching strategies (in priority order):
1. Exact ref_id match (if lesson recorded ref_ids)
2. CSS selector match
3. Role + name match (fuzzy)
4. Role + proximity match (nearest to expected position)
"""

from __future__ import annotations

from dataclasses import dataclass
from difflib import SequenceMatcher

from iris.mapper.page_map import MappedElement, PageMap


@dataclass
class MatchResult:
    """Result of matching a target description against a PageMap."""

    element: MappedElement | None
    confidence: float  # 0.0-1.0
    strategy: str  # How the match was found
    alternatives: list[MappedElement]  # Other candidates

    @property
    def matched(self) -> bool:
        return self.element is not None and self.confidence > 0.0

    @property
    def high_confidence(self) -> bool:
        return self.confidence >= 0.8


# Minimum similarity for fuzzy name matching
NAME_SIMILARITY_THRESHOLD = 0.5

# Weight factors for composite scoring
ROLE_MATCH_WEIGHT = 0.3
NAME_MATCH_WEIGHT = 0.5
SELECTOR_MATCH_WEIGHT = 0.2


def _name_similarity(a: str, b: str) -> float:
    """Fuzzy string similarity between two names."""
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a.lower(), b.lower()).ratio()


def _selector_match(selector: str, element: MappedElement) -> bool:
    """Check if a CSS selector could match an element."""
    if not selector or not element.css_selector:
        return False
    # Exact match
    if selector == element.css_selector:
        return True
    # ID match
    if selector.startswith("#") and f"#{element.ref_id}" == selector:
        return True
    # Partial match (selector is a suffix of element's selector)
    if element.css_selector.endswith(selector):
        return True
    return False


def match_element(
    page_map: PageMap,
    *,
    ref_id: str = "",
    role: str = "",
    name: str = "",
    css_selector: str = "",
    expected_x: float | None = None,
    expected_y: float | None = None,
) -> MatchResult:
    """Find the best matching element in a PageMap for a target description.

    Args:
        page_map: The PageMap to search.
        ref_id: Exact ref_id to match (highest confidence).
        role: ARIA role to match.
        name: Accessible name to match (fuzzy).
        css_selector: CSS selector to match.
        expected_x: Expected X coordinate (for proximity matching).
        expected_y: Expected Y coordinate (for proximity matching).

    Returns:
        MatchResult with best match, confidence, strategy, and alternatives.
    """
    # Strategy 1: Exact ref_id
    if ref_id:
        el = page_map.find_by_ref(ref_id)
        if el:
            return MatchResult(
                element=el,
                confidence=1.0,
                strategy="ref_id",
                alternatives=[],
            )

    # Strategy 2: CSS selector
    if css_selector:
        for el in page_map.elements:
            if _selector_match(css_selector, el):
                return MatchResult(
                    element=el,
                    confidence=0.95,
                    strategy="css_selector",
                    alternatives=[],
                )

    # Strategy 3: Role + name (fuzzy)
    if role or name:
        candidates = page_map.elements
        if role:
            role_matches = [el for el in candidates if el.role.lower() == role.lower()]
            if role_matches:
                candidates = role_matches

        if name and candidates:
            scored = []
            for el in candidates:
                sim = _name_similarity(name, el.name)
                if sim >= NAME_SIMILARITY_THRESHOLD:
                    scored.append((el, sim))

            if scored:
                scored.sort(key=lambda x: x[1], reverse=True)
                best_el, best_sim = scored[0]
                role_bonus = ROLE_MATCH_WEIGHT if role and best_el.role.lower() == role.lower() else 0
                confidence = min(1.0, best_sim * NAME_MATCH_WEIGHT + role_bonus + 0.1)
                alternatives = [el for el, _ in scored[1:4]]
                return MatchResult(
                    element=best_el,
                    confidence=confidence,
                    strategy="role_name",
                    alternatives=alternatives,
                )

        # Role match only (no name or no name matches)
        if role and candidates:
            if expected_x is not None and expected_y is not None:
                # Use proximity to expected position
                nearest = page_map.find_nearest(expected_x, expected_y, role=role)
                if nearest:
                    return MatchResult(
                        element=nearest,
                        confidence=0.5,
                        strategy="role_proximity",
                        alternatives=candidates[:3] if len(candidates) > 1 else [],
                    )
            # Just return first role match with low confidence
            return MatchResult(
                element=candidates[0],
                confidence=0.4,
                strategy="role_only",
                alternatives=candidates[1:4],
            )

    # Strategy 4: Name only with proximity
    if name:
        matches = page_map.find_by_name(name, fuzzy=True)
        if matches:
            if expected_x is not None and expected_y is not None:
                def dist(el):
                    cx, cy = el.center
                    return ((cx - expected_x) ** 2 + (cy - expected_y) ** 2) ** 0.5
                matches.sort(key=dist)
            return MatchResult(
                element=matches[0],
                confidence=0.5,
                strategy="name_fuzzy",
                alternatives=matches[1:4],
            )

    # No match
    return MatchResult(
        element=None,
        confidence=0.0,
        strategy="no_match",
        alternatives=[],
    )


def match_coverage(
    page_map: PageMap,
    targets: list[dict],
) -> tuple[float, list[MatchResult]]:
    """Calculate what fraction of targets can be matched to PageMap elements.

    Args:
        page_map: The PageMap to match against.
        targets: List of target dicts with keys: ref_id, role, name, css_selector, x, y.

    Returns:
        Tuple of (coverage_fraction, list_of_match_results).
    """
    results = []
    for target in targets:
        result = match_element(
            page_map,
            ref_id=target.get("ref_id", ""),
            role=target.get("role", ""),
            name=target.get("name", ""),
            css_selector=target.get("css_selector", ""),
            expected_x=target.get("x"),
            expected_y=target.get("y"),
        )
        results.append(result)

    if not results:
        return 0.0, []

    matched = sum(1 for r in results if r.matched)
    return matched / len(results), results
