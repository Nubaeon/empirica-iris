"""Core data structures for page spatial indexing."""

from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Bounds:
    """Viewport-relative bounding box for a page element."""

    x: float
    y: float
    width: float
    height: float

    @property
    def center(self) -> tuple[float, float]:
        return (self.x + self.width / 2, self.y + self.height / 2)

    @property
    def area(self) -> float:
        return self.width * self.height

    def contains(self, px: float, py: float) -> bool:
        return self.x <= px <= self.x + self.width and self.y <= py <= self.y + self.height

    def overlaps(self, other: Bounds) -> bool:
        return not (
            self.x + self.width < other.x
            or other.x + other.width < self.x
            or self.y + self.height < other.y
            or other.y + other.height < self.y
        )


@dataclass(frozen=True)
class MappedElement:
    """A page element with spatial coordinates and accessibility metadata."""

    ref_id: str
    role: str
    name: str
    bounds: Bounds
    css_selector: str = ""
    tag: str = ""
    value: str = ""
    is_visible: bool = True

    @property
    def center(self) -> tuple[float, float]:
        return self.bounds.center

    @property
    def label(self) -> str:
        """Short label for SVG display."""
        if self.name:
            truncated = self.name[:30] + ("..." if len(self.name) > 30 else "")
            return f"{self.role}: {truncated}"
        return self.role


@dataclass
class Viewport:
    """Browser viewport dimensions."""

    width: int
    height: int
    device_pixel_ratio: float = 1.0
    scroll_x: float = 0.0
    scroll_y: float = 0.0


@dataclass
class PageMap:
    """Spatial index of a web page — SVG representation + element lookup."""

    url: str
    viewport: Viewport
    elements: list[MappedElement]
    svg: str = ""
    content_hash: str = ""
    timestamp: float = field(default_factory=time.time)

    def __post_init__(self):
        if not self.content_hash:
            self.content_hash = self._compute_hash()

    def _compute_hash(self) -> str:
        """Deterministic hash from element positions + names for staleness detection."""
        parts = []
        for el in sorted(self.elements, key=lambda e: e.ref_id):
            b = el.bounds
            parts.append(f"{el.ref_id}:{el.role}:{el.name}:{b.x:.0f},{b.y:.0f},{b.width:.0f},{b.height:.0f}")
        content = "|".join(parts)
        return hashlib.sha256(content.encode()).hexdigest()[:16]

    @property
    def element_count(self) -> int:
        return len(self.elements)

    @property
    def age_seconds(self) -> float:
        return time.time() - self.timestamp

    def find_by_ref(self, ref_id: str) -> MappedElement | None:
        for el in self.elements:
            if el.ref_id == ref_id:
                return el
        return None

    def find_by_role(self, role: str) -> list[MappedElement]:
        return [el for el in self.elements if el.role == role]

    def find_by_name(self, name: str, fuzzy: bool = False) -> list[MappedElement]:
        if fuzzy:
            name_lower = name.lower()
            return [el for el in self.elements if name_lower in el.name.lower()]
        return [el for el in self.elements if el.name == name]

    def find_at_point(self, x: float, y: float) -> list[MappedElement]:
        """Find all elements whose bounds contain the given point."""
        return [el for el in self.elements if el.bounds.contains(x, y)]

    def find_nearest(self, x: float, y: float, role: str | None = None) -> MappedElement | None:
        """Find the element whose center is closest to the given point."""
        candidates = self.elements if role is None else self.find_by_role(role)
        if not candidates:
            return None

        def distance(el: MappedElement) -> float:
            cx, cy = el.center
            return ((cx - x) ** 2 + (cy - y) ** 2) ** 0.5

        return min(candidates, key=distance)

    def summary(self) -> dict:
        """Compact summary for CHECK context injection."""
        roles: dict[str, int] = {}
        for el in self.elements:
            roles[el.role] = roles.get(el.role, 0) + 1
        return {
            "url": self.url,
            "element_count": self.element_count,
            "age_seconds": round(self.age_seconds, 1),
            "content_hash": self.content_hash,
            "roles": roles,
            "viewport": f"{self.viewport.width}x{self.viewport.height}",
        }
