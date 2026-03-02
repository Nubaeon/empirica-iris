"""Action recorder — capture browser actions as BrowserLesson steps.

Records browser tool calls into lesson format for future replay.
Designed to work with the MCP tool call stream from Claude Code.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Optional

from iris.lessons.browser_schema import (
    BrowserActionType,
    BrowserLesson,
    BrowserLessonStep,
)
from iris.mapper.page_map import MappedElement, PageMap


@dataclass
class RecordingSession:
    """Active recording session that captures browser actions into lesson steps."""

    name: str = ""
    description: str = ""
    url: str = ""
    domain: str = ""
    steps: list[BrowserLessonStep] = field(default_factory=list)
    started_at: float = field(default_factory=time.time)
    page_map: Optional[PageMap] = None
    is_recording: bool = True

    @property
    def step_count(self) -> int:
        return len(self.steps)

    @property
    def duration_seconds(self) -> float:
        return time.time() - self.started_at

    def record_action(
        self,
        tool_name: str,
        tool_input: dict,
        *,
        page_map: PageMap | None = None,
        description: str = "",
    ) -> BrowserLessonStep | None:
        """Record a browser tool call as a lesson step.

        Args:
            tool_name: MCP tool name (e.g., "mcp__claude-in-chrome__computer").
            tool_input: Tool input parameters.
            page_map: Current PageMap for element resolution.
            description: Optional human-readable description.

        Returns:
            The recorded BrowserLessonStep, or None if the action isn't recordable.
        """
        if not self.is_recording:
            return None

        step = _tool_call_to_step(
            tool_name, tool_input,
            order=self.step_count,
            page_map=page_map or self.page_map,
            description=description,
        )
        if step:
            self.steps.append(step)
            if page_map:
                self.page_map = page_map
        return step

    def finalize(self, *, name: str = "", description: str = "") -> BrowserLesson:
        """Finalize the recording session into a BrowserLesson.

        Args:
            name: Lesson name (uses session name if not provided).
            description: Lesson description.

        Returns:
            A complete BrowserLesson ready for storage.
        """
        self.is_recording = False

        domain = self.domain
        if not domain and self.url:
            try:
                from urllib.parse import urlparse
                domain = urlparse(self.url).netloc
            except Exception:
                pass

        return BrowserLesson(
            name=name or self.name or f"Recording {time.strftime('%Y-%m-%d %H:%M')}",
            description=description or self.description,
            domain=domain,
            url_pattern=self.url,
            steps=self.steps,
            created_at=self.started_at,
        )


# --- Tool call to lesson step conversion ---

# Map MCP tool names to action types
TOOL_ACTION_MAP = {
    "mcp__claude-in-chrome__form_input": BrowserActionType.FORM_INPUT,
    "mcp__claude-in-chrome__navigate": BrowserActionType.NAVIGATE,
}

# Map computer tool actions to BrowserActionType
COMPUTER_ACTION_MAP = {
    "left_click": BrowserActionType.CLICK,
    "right_click": BrowserActionType.CLICK,
    "double_click": BrowserActionType.CLICK,
    "triple_click": BrowserActionType.CLICK,
    "type": BrowserActionType.TYPE,
    "key": BrowserActionType.KEY,
    "scroll": BrowserActionType.SCROLL,
    "left_click_drag": BrowserActionType.CLICK,
    "scroll_to": BrowserActionType.SCROLL,
    "wait": BrowserActionType.WAIT,
    "screenshot": BrowserActionType.SCREENSHOT,
    "zoom": BrowserActionType.SCREENSHOT,
}

# Actions that shouldn't be recorded (observation-only)
NON_RECORDABLE_ACTIONS = {"screenshot", "zoom", "wait", "hover"}


def _tool_call_to_step(
    tool_name: str,
    tool_input: dict,
    *,
    order: int = 0,
    page_map: PageMap | None = None,
    description: str = "",
) -> BrowserLessonStep | None:
    """Convert an MCP tool call into a BrowserLessonStep.

    Returns None for non-recordable actions (screenshots, zooms).
    """
    if tool_name == "mcp__claude-in-chrome__computer":
        action_str = tool_input.get("action", "")
        if action_str in NON_RECORDABLE_ACTIONS:
            return None

        action_type = COMPUTER_ACTION_MAP.get(action_str)
        if not action_type:
            return None

        step = BrowserLessonStep(
            order=order,
            action_type=action_type,
            description=description or f"{action_str} action",
        )

        # Extract coordinates for targeted actions
        coord = tool_input.get("coordinate")
        if coord and len(coord) == 2:
            step.element_x = coord[0]
            step.element_y = coord[1]

            # Resolve element from PageMap if available
            if page_map:
                _enrich_from_page_map(step, page_map, coord[0], coord[1])

        # Extract typed text
        if action_type == BrowserActionType.TYPE:
            step.action_value = tool_input.get("text", "")
        elif action_type == BrowserActionType.KEY:
            step.key = tool_input.get("text", "")
        elif action_type == BrowserActionType.SCROLL:
            step.scroll_direction = tool_input.get("scroll_direction", "down")

        return step

    elif tool_name == "mcp__claude-in-chrome__form_input":
        step = BrowserLessonStep(
            order=order,
            action_type=BrowserActionType.FORM_INPUT,
            description=description or "Form input",
            element_ref_id=tool_input.get("ref", ""),
            action_value=str(tool_input.get("value", "")),
        )

        # Resolve ref from PageMap
        if page_map and step.element_ref_id:
            el = page_map.find_by_ref(step.element_ref_id)
            if el:
                _enrich_from_element(step, el)

        return step

    elif tool_name == "mcp__claude-in-chrome__navigate":
        return BrowserLessonStep(
            order=order,
            action_type=BrowserActionType.NAVIGATE,
            description=description or f"Navigate to {tool_input.get('url', '')}",
            url=tool_input.get("url", ""),
        )

    elif tool_name == "mcp__claude-in-chrome__javascript_tool":
        # JS execution — record as a generic step with the code
        return BrowserLessonStep(
            order=order,
            action_type=BrowserActionType.KEY,  # Closest generic action
            description=description or "JavaScript execution",
            action_value=tool_input.get("text", "")[:200],  # Truncate long JS
        )

    return None


def _enrich_from_page_map(step: BrowserLessonStep, page_map: PageMap, x: float, y: float):
    """Enrich a step with element info from PageMap at the given coordinates."""
    elements = page_map.find_at_point(x, y)
    if not elements:
        nearest = page_map.find_nearest(x, y)
        if nearest:
            elements = [nearest]

    if elements:
        _enrich_from_element(step, elements[0])


def _enrich_from_element(step: BrowserLessonStep, el: MappedElement):
    """Enrich a step with element metadata."""
    step.element_ref_id = el.ref_id
    step.element_role = el.role
    step.element_name = el.name
    step.css_selector = el.css_selector
    step.element_x = el.bounds.x
    step.element_y = el.bounds.y
    step.element_width = el.bounds.width
    step.element_height = el.bounds.height
