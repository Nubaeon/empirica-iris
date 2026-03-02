"""Browser tool classification — NOETIC vs PRAXIC for chrome MCP tools.

Classification follows the same principle as the Empirica Sentinel:
- NOETIC tools (reading, observing, exploring) are always allowed
- PRAXIC tools (clicking, typing, navigating) require epistemic gating

The `computer` tool is special: its classification depends on the `action` parameter.
Screenshots and zooms are noetic; clicks and types are praxic.
"""

from __future__ import annotations

from enum import Enum


class Phase(Enum):
    """Epistemic phase for a browser tool invocation."""

    NOETIC = "noetic"
    PRAXIC = "praxic"


# Tools that are always NOETIC (read-only observation)
NOETIC_TOOLS: frozenset[str] = frozenset(
    {
        "mcp__claude-in-chrome__read_page",
        "mcp__claude-in-chrome__find",
        "mcp__claude-in-chrome__get_page_text",
        "mcp__claude-in-chrome__read_console_messages",
        "mcp__claude-in-chrome__read_network_requests",
        "mcp__claude-in-chrome__tabs_context_mcp",
        "mcp__claude-in-chrome__shortcuts_list",
    }
)

# Tools that are always PRAXIC (mutating actions)
PRAXIC_TOOLS: frozenset[str] = frozenset(
    {
        "mcp__claude-in-chrome__form_input",
        "mcp__claude-in-chrome__navigate",
        "mcp__claude-in-chrome__javascript_tool",
        "mcp__claude-in-chrome__upload_image",
        "mcp__claude-in-chrome__resize_window",
        "mcp__claude-in-chrome__tabs_create_mcp",
        "mcp__claude-in-chrome__shortcuts_execute",
        "mcp__claude-in-chrome__switch_browser",
        "mcp__claude-in-chrome__update_plan",
        "mcp__claude-in-chrome__gif_creator",
    }
)

# Computer tool actions that are NOETIC (observation only)
COMPUTER_NOETIC_ACTIONS: frozenset[str] = frozenset(
    {
        "screenshot",
        "zoom",
        "wait",
    }
)

# Computer tool actions that are PRAXIC (mutations)
COMPUTER_PRAXIC_ACTIONS: frozenset[str] = frozenset(
    {
        "left_click",
        "right_click",
        "double_click",
        "triple_click",
        "type",
        "key",
        "scroll",
        "left_click_drag",
        "scroll_to",
        "hover",
    }
)


def classify_tool(tool_name: str, tool_input: dict | None = None) -> Phase:
    """Classify a browser MCP tool invocation as NOETIC or PRAXIC.

    Args:
        tool_name: The full MCP tool name (e.g., "mcp__claude-in-chrome__read_page").
        tool_input: The tool's input parameters (needed for `computer` tool).

    Returns:
        Phase.NOETIC if the tool is read-only, Phase.PRAXIC if it mutates state.
    """
    if tool_name in NOETIC_TOOLS:
        return Phase.NOETIC

    if tool_name in PRAXIC_TOOLS:
        return Phase.PRAXIC

    # Special case: computer tool — classify by action parameter
    if tool_name == "mcp__claude-in-chrome__computer":
        if tool_input is None:
            # Without input, assume praxic (safer default)
            return Phase.PRAXIC
        action = tool_input.get("action", "")
        if action in COMPUTER_NOETIC_ACTIONS:
            return Phase.NOETIC
        if action in COMPUTER_PRAXIC_ACTIONS:
            return Phase.PRAXIC
        # Unknown action — default to praxic (safe)
        return Phase.PRAXIC

    # Not a recognized chrome tool — default to praxic
    return Phase.PRAXIC


def is_browser_tool(tool_name: str) -> bool:
    """Check if a tool name belongs to the chrome browser MCP tools."""
    return tool_name.startswith("mcp__claude-in-chrome__")


def classify_javascript(js_code: str) -> Phase:
    """Heuristic classification of JavaScript code as NOETIC or PRAXIC.

    Read-only JS (querying DOM, reading properties) is NOETIC.
    JS that modifies DOM, navigates, or has side effects is PRAXIC.

    This is a heuristic — when in doubt, returns PRAXIC.
    """
    # Known safe read-only patterns
    READ_ONLY_PATTERNS = [
        "getBoundingClientRect",
        "querySelector",
        "querySelectorAll",
        "getElementById",
        "getElementsBy",
        "getComputedStyle",
        "window.innerWidth",
        "window.innerHeight",
        "window.scrollX",
        "window.scrollY",
        "document.title",
        "window.location.href",
        "JSON.stringify",
    ]

    # Known mutating patterns
    MUTATING_PATTERNS = [
        ".click()",
        ".submit()",
        ".remove()",
        "innerHTML",
        "outerHTML",
        "textContent =",
        "innerText =",
        ".value =",
        "document.write",
        "window.location =",
        "window.location.href =",
        "window.open(",
        "fetch(",
        "XMLHttpRequest",
        "navigator.clipboard",
        ".dispatchEvent",
        ".setAttribute",
        ".removeAttribute",
        ".appendChild",
        ".removeChild",
        ".replaceChild",
        ".insertBefore",
        "document.execCommand",
    ]

    code_lower = js_code.lower()

    # Check for mutating patterns first
    for pattern in MUTATING_PATTERNS:
        if pattern.lower() in code_lower:
            return Phase.PRAXIC

    # Check if it's purely read-only
    has_read_pattern = any(p.lower() in code_lower for p in READ_ONLY_PATTERNS)
    if has_read_pattern:
        return Phase.NOETIC

    # Unknown JS — default to praxic
    return Phase.PRAXIC
