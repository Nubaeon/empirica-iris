"""Browser lesson schema — extends Empirica's LessonStep with browser-specific fields.

BrowserLessonStep adds spatial targeting (CSS selector, ARIA role, element name,
bounding box) and browser action types (click, type, form_input) to the base
LessonStep schema. This enables lesson replay against PageMaps via the batch
compiler.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional


class BrowserActionType(Enum):
    """Browser-specific action types."""

    CLICK = "click"
    TYPE = "type"
    FORM_INPUT = "form_input"
    NAVIGATE = "navigate"
    SCROLL = "scroll"
    KEY = "key"
    WAIT = "wait"
    SCREENSHOT = "screenshot"  # Noetic — for verification steps


class BrowserPhase(Enum):
    """Epistemic phase for browser lesson steps."""

    NOETIC = "noetic"  # Observation: screenshot, read_page
    PRAXIC = "praxic"  # Action: click, type, form_input


# Map action types to phases
ACTION_PHASE_MAP = {
    BrowserActionType.CLICK: BrowserPhase.PRAXIC,
    BrowserActionType.TYPE: BrowserPhase.PRAXIC,
    BrowserActionType.FORM_INPUT: BrowserPhase.PRAXIC,
    BrowserActionType.NAVIGATE: BrowserPhase.PRAXIC,
    BrowserActionType.SCROLL: BrowserPhase.PRAXIC,
    BrowserActionType.KEY: BrowserPhase.PRAXIC,
    BrowserActionType.WAIT: BrowserPhase.NOETIC,
    BrowserActionType.SCREENSHOT: BrowserPhase.NOETIC,
}


@dataclass
class BrowserLessonStep:
    """A browser-specific lesson step with spatial targeting.

    Extends Empirica's LessonStep concept with:
    - CSS selector for resilient element targeting
    - ARIA role + name for semantic matching
    - Bounding box for spatial proximity matching
    - Browser action type and value
    """

    order: int
    action_type: BrowserActionType
    description: str = ""

    # Element targeting (for batch compiler matching)
    css_selector: str = ""
    element_role: str = ""  # ARIA role
    element_name: str = ""  # Accessible name
    element_ref_id: str = ""  # Original ref_id (may become stale)

    # Spatial position (for proximity matching fallback)
    element_x: Optional[float] = None
    element_y: Optional[float] = None
    element_width: Optional[float] = None
    element_height: Optional[float] = None

    # Action parameters
    action_value: str = ""  # Text for type/form_input
    url: str = ""  # URL for navigate
    key: str = ""  # Key for key press
    scroll_direction: str = ""
    wait_seconds: float = 1.0

    # Step metadata
    critical: bool = False
    expected_outcome: str = ""
    error_recovery: str = ""
    timeout_ms: int = 10000

    @property
    def phase(self) -> BrowserPhase:
        return ACTION_PHASE_MAP.get(self.action_type, BrowserPhase.PRAXIC)

    @property
    def is_targeted(self) -> bool:
        """Whether this step targets a specific page element."""
        return bool(self.css_selector or self.element_role or self.element_name or self.element_ref_id)

    def to_compiler_dict(self) -> dict:
        """Convert to dict format expected by batch compiler."""
        d = {
            "action": self.action_type.value,
            "description": self.description,
            "role": self.element_role,
            "name": self.element_name,
            "css_selector": self.css_selector,
            "ref_id": self.element_ref_id,
            "value": self.action_value,
            "url": self.url,
            "key": self.key,
            "scroll_direction": self.scroll_direction,
            "wait_seconds": self.wait_seconds,
        }
        if self.element_x is not None:
            d["x"] = self.element_x
        if self.element_y is not None:
            d["y"] = self.element_y
        return d

    def to_dict(self) -> dict:
        """Full serialization for storage."""
        return {
            "order": self.order,
            "action_type": self.action_type.value,
            "description": self.description,
            "css_selector": self.css_selector,
            "element_role": self.element_role,
            "element_name": self.element_name,
            "element_ref_id": self.element_ref_id,
            "element_x": self.element_x,
            "element_y": self.element_y,
            "element_width": self.element_width,
            "element_height": self.element_height,
            "action_value": self.action_value,
            "url": self.url,
            "key": self.key,
            "scroll_direction": self.scroll_direction,
            "wait_seconds": self.wait_seconds,
            "critical": self.critical,
            "expected_outcome": self.expected_outcome,
            "error_recovery": self.error_recovery,
            "timeout_ms": self.timeout_ms,
        }

    @classmethod
    def from_dict(cls, d: dict) -> BrowserLessonStep:
        return cls(
            order=d["order"],
            action_type=BrowserActionType(d["action_type"]),
            description=d.get("description", ""),
            css_selector=d.get("css_selector", ""),
            element_role=d.get("element_role", ""),
            element_name=d.get("element_name", ""),
            element_ref_id=d.get("element_ref_id", ""),
            element_x=d.get("element_x"),
            element_y=d.get("element_y"),
            element_width=d.get("element_width"),
            element_height=d.get("element_height"),
            action_value=d.get("action_value", ""),
            url=d.get("url", ""),
            key=d.get("key", ""),
            scroll_direction=d.get("scroll_direction", ""),
            wait_seconds=d.get("wait_seconds", 1.0),
            critical=d.get("critical", False),
            expected_outcome=d.get("expected_outcome", ""),
            error_recovery=d.get("error_recovery", ""),
            timeout_ms=d.get("timeout_ms", 10000),
        )


@dataclass
class BrowserLesson:
    """A browser automation lesson — sequence of BrowserLessonSteps.

    Lessons are domain-specific and page-pattern-aware. They can be
    replayed on similar pages via the batch compiler.
    """

    name: str
    description: str = ""
    domain: str = ""  # Domain pattern (e.g., "github.com", "*.google.com")
    url_pattern: str = ""  # URL pattern for matching
    steps: list[BrowserLessonStep] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    created_at: float = field(default_factory=time.time)
    replay_count: int = 0
    success_rate: float = 0.0
    confidence: float = 0.5  # Cognitive immune system score

    @property
    def step_count(self) -> int:
        return len(self.steps)

    @property
    def praxic_steps(self) -> list[BrowserLessonStep]:
        return [s for s in self.steps if s.phase == BrowserPhase.PRAXIC]

    @property
    def noetic_steps(self) -> list[BrowserLessonStep]:
        return [s for s in self.steps if s.phase == BrowserPhase.NOETIC]

    def to_compiler_steps(self) -> list[dict]:
        """Convert all steps to batch compiler format."""
        return [s.to_compiler_dict() for s in self.steps]

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "description": self.description,
            "domain": self.domain,
            "url_pattern": self.url_pattern,
            "steps": [s.to_dict() for s in self.steps],
            "tags": self.tags,
            "created_at": self.created_at,
            "replay_count": self.replay_count,
            "success_rate": self.success_rate,
            "confidence": self.confidence,
        }

    @classmethod
    def from_dict(cls, d: dict) -> BrowserLesson:
        return cls(
            name=d["name"],
            description=d.get("description", ""),
            domain=d.get("domain", ""),
            url_pattern=d.get("url_pattern", ""),
            steps=[BrowserLessonStep.from_dict(s) for s in d.get("steps", [])],
            tags=d.get("tags", []),
            created_at=d.get("created_at", time.time()),
            replay_count=d.get("replay_count", 0),
            success_rate=d.get("success_rate", 0.0),
            confidence=d.get("confidence", 0.5),
        )

    def summary(self) -> dict:
        return {
            "name": self.name,
            "domain": self.domain,
            "step_count": self.step_count,
            "praxic_steps": len(self.praxic_steps),
            "noetic_steps": len(self.noetic_steps),
            "replay_count": self.replay_count,
            "success_rate": round(self.success_rate, 2),
            "confidence": round(self.confidence, 2),
        }
