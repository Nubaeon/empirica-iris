"""Batch compiler — transform lesson steps + PageMap into executable BatchPlan.

The compiler resolves each lesson step's target against the current PageMap,
producing a BatchPlan with concrete viewport coordinates for each action.

Compilation flow:
  BrowserLesson + PageMap → match elements → resolve coordinates → BatchPlan
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import Enum

from iris.batch.matcher import match_element
from iris.mapper.page_map import PageMap


class ActionType(Enum):
    """Types of browser actions in a batch plan."""

    CLICK = "click"
    TYPE = "type"
    FORM_INPUT = "form_input"
    NAVIGATE = "navigate"
    SCROLL = "scroll"
    KEY = "key"
    WAIT = "wait"


class StepStatus(Enum):
    PENDING = "pending"
    MATCHED = "matched"
    UNMATCHED = "unmatched"
    SKIPPED = "skipped"
    EXECUTED = "executed"
    FAILED = "failed"


@dataclass
class BatchStep:
    """A single executable step in a batch plan."""

    index: int
    action: ActionType
    description: str = ""

    # Target element (resolved from PageMap)
    ref_id: str = ""
    target_x: float = 0.0
    target_y: float = 0.0

    # Action parameters
    value: str = ""  # Text for type/form_input
    url: str = ""  # URL for navigate
    key: str = ""  # Key for key press
    scroll_direction: str = ""  # up/down/left/right
    wait_seconds: float = 0.0

    # Match quality
    match_confidence: float = 0.0
    match_strategy: str = ""

    # Execution state
    status: StepStatus = StepStatus.PENDING
    error: str = ""

    # Staleness checkpoint (check page state every N steps)
    is_checkpoint: bool = False

    def to_tool_call(self) -> dict:
        """Convert to MCP tool call format for chrome automation."""
        if self.action == ActionType.CLICK:
            return {
                "tool": "mcp__claude-in-chrome__computer",
                "input": {
                    "action": "left_click",
                    "coordinate": [self.target_x, self.target_y],
                },
            }
        elif self.action == ActionType.TYPE:
            return {
                "tool": "mcp__claude-in-chrome__computer",
                "input": {
                    "action": "type",
                    "text": self.value,
                },
            }
        elif self.action == ActionType.FORM_INPUT:
            return {
                "tool": "mcp__claude-in-chrome__form_input",
                "input": {
                    "ref": self.ref_id,
                    "value": self.value,
                },
            }
        elif self.action == ActionType.NAVIGATE:
            return {
                "tool": "mcp__claude-in-chrome__navigate",
                "input": {
                    "url": self.url,
                },
            }
        elif self.action == ActionType.SCROLL:
            return {
                "tool": "mcp__claude-in-chrome__computer",
                "input": {
                    "action": "scroll",
                    "coordinate": [self.target_x, self.target_y],
                    "scroll_direction": self.scroll_direction or "down",
                },
            }
        elif self.action == ActionType.KEY:
            return {
                "tool": "mcp__claude-in-chrome__computer",
                "input": {
                    "action": "key",
                    "text": self.key,
                },
            }
        elif self.action == ActionType.WAIT:
            return {
                "tool": "mcp__claude-in-chrome__computer",
                "input": {
                    "action": "wait",
                    "duration": self.wait_seconds,
                },
            }
        return {}


@dataclass
class BatchPlan:
    """Compiled batch execution plan."""

    steps: list[BatchStep] = field(default_factory=list)
    source_lesson: str = ""  # Lesson name/ID
    page_url: str = ""
    page_map_hash: str = ""
    compiled_at: float = field(default_factory=time.time)

    # Compilation quality
    total_steps: int = 0
    matched_steps: int = 0
    unmatched_steps: int = 0
    min_confidence: float = 0.0

    @property
    def coverage(self) -> float:
        """Fraction of steps successfully matched to page elements."""
        if self.total_steps == 0:
            return 0.0
        return self.matched_steps / self.total_steps

    @property
    def executable(self) -> bool:
        """Whether the plan has enough matched steps to be worth executing."""
        return self.coverage >= 0.7 and self.min_confidence >= 0.4

    @property
    def age_seconds(self) -> float:
        return time.time() - self.compiled_at

    def summary(self) -> dict:
        """Compact summary for logging and context injection."""
        return {
            "source_lesson": self.source_lesson,
            "total_steps": self.total_steps,
            "matched_steps": self.matched_steps,
            "coverage": round(self.coverage, 2),
            "min_confidence": round(self.min_confidence, 2),
            "executable": self.executable,
            "actions": [s.action.value for s in self.steps if s.status == StepStatus.MATCHED],
        }


# Default: staleness checkpoint every N steps
CHECKPOINT_INTERVAL = 5


def compile_batch(
    lesson_steps: list[dict],
    page_map: PageMap,
    *,
    lesson_name: str = "",
    checkpoint_interval: int = CHECKPOINT_INTERVAL,
) -> BatchPlan:
    """Compile lesson steps + PageMap into an executable BatchPlan.

    Args:
        lesson_steps: List of lesson step dicts. Expected keys:
            - action: "click" | "type" | "form_input" | "navigate" | "scroll" | "key" | "wait"
            - description: Human-readable step description
            - ref_id: Target element ref_id (optional)
            - role: Target element ARIA role (optional)
            - name: Target element name (optional, fuzzy matched)
            - css_selector: Target CSS selector (optional)
            - value: Text for type/form_input actions
            - url: URL for navigate actions
            - key: Key for key press actions
            - x, y: Expected coordinates (optional, for proximity matching)
            - wait_seconds: Duration for wait actions
        page_map: The current PageMap to resolve targets against.
        lesson_name: Name/ID of the source lesson.
        checkpoint_interval: Insert staleness check every N steps.

    Returns:
        BatchPlan with resolved steps.
    """
    plan = BatchPlan(
        source_lesson=lesson_name,
        page_url=page_map.url,
        page_map_hash=page_map.content_hash,
        total_steps=len(lesson_steps),
    )

    min_conf = 1.0

    for i, step_data in enumerate(lesson_steps):
        action_str = step_data.get("action", "click")
        try:
            action = ActionType(action_str)
        except ValueError:
            action = ActionType.CLICK

        step = BatchStep(
            index=i,
            action=action,
            description=step_data.get("description", ""),
            value=step_data.get("value", ""),
            url=step_data.get("url", ""),
            key=step_data.get("key", ""),
            scroll_direction=step_data.get("scroll_direction", ""),
            wait_seconds=step_data.get("wait_seconds", 1.0),
        )

        # Non-targeted actions (navigate, key, wait) don't need element matching
        if action in (ActionType.NAVIGATE, ActionType.KEY, ActionType.WAIT):
            step.status = StepStatus.MATCHED
            step.match_confidence = 1.0
            step.match_strategy = "no_target"
            plan.matched_steps += 1
            if i > 0 and i % checkpoint_interval == 0:
                step.is_checkpoint = True
            plan.steps.append(step)
            continue

        # Targeted actions — resolve against PageMap
        match = match_element(
            page_map,
            ref_id=step_data.get("ref_id", ""),
            role=step_data.get("role", ""),
            name=step_data.get("name", ""),
            css_selector=step_data.get("css_selector", ""),
            expected_x=step_data.get("x"),
            expected_y=step_data.get("y"),
        )

        if match.matched:
            el = match.element
            step.ref_id = el.ref_id
            step.target_x, step.target_y = el.center
            step.match_confidence = match.confidence
            step.match_strategy = match.strategy
            step.status = StepStatus.MATCHED
            plan.matched_steps += 1
            min_conf = min(min_conf, match.confidence)
        else:
            step.status = StepStatus.UNMATCHED
            step.match_strategy = match.strategy
            plan.unmatched_steps += 1

        # Staleness checkpoint
        if i > 0 and i % checkpoint_interval == 0:
            step.is_checkpoint = True

        plan.steps.append(step)

    plan.min_confidence = min_conf if plan.matched_steps > 0 else 0.0

    return plan
