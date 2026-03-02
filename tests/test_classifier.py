"""Tests for browser tool classification — NOETIC vs PRAXIC."""

from iris.sentinel.browser_classifier import (
    Phase,
    classify_tool,
    classify_javascript,
    is_browser_tool,
    NOETIC_TOOLS,
    PRAXIC_TOOLS,
    COMPUTER_NOETIC_ACTIONS,
    COMPUTER_PRAXIC_ACTIONS,
)


class TestToolClassification:
    """Test that all chrome MCP tools are correctly classified."""

    def test_all_noetic_tools(self):
        for tool in NOETIC_TOOLS:
            assert classify_tool(tool) == Phase.NOETIC, f"{tool} should be NOETIC"

    def test_all_praxic_tools(self):
        for tool in PRAXIC_TOOLS:
            assert classify_tool(tool) == Phase.PRAXIC, f"{tool} should be PRAXIC"

    def test_computer_screenshot_is_noetic(self):
        assert classify_tool(
            "mcp__claude-in-chrome__computer",
            {"action": "screenshot"}
        ) == Phase.NOETIC

    def test_computer_zoom_is_noetic(self):
        assert classify_tool(
            "mcp__claude-in-chrome__computer",
            {"action": "zoom"}
        ) == Phase.NOETIC

    def test_computer_wait_is_noetic(self):
        assert classify_tool(
            "mcp__claude-in-chrome__computer",
            {"action": "wait"}
        ) == Phase.NOETIC

    def test_computer_click_is_praxic(self):
        assert classify_tool(
            "mcp__claude-in-chrome__computer",
            {"action": "left_click"}
        ) == Phase.PRAXIC

    def test_computer_type_is_praxic(self):
        assert classify_tool(
            "mcp__claude-in-chrome__computer",
            {"action": "type"}
        ) == Phase.PRAXIC

    def test_computer_scroll_is_praxic(self):
        assert classify_tool(
            "mcp__claude-in-chrome__computer",
            {"action": "scroll"}
        ) == Phase.PRAXIC

    def test_computer_key_is_praxic(self):
        assert classify_tool(
            "mcp__claude-in-chrome__computer",
            {"action": "key"}
        ) == Phase.PRAXIC

    def test_computer_drag_is_praxic(self):
        assert classify_tool(
            "mcp__claude-in-chrome__computer",
            {"action": "left_click_drag"}
        ) == Phase.PRAXIC

    def test_computer_hover_is_praxic(self):
        assert classify_tool(
            "mcp__claude-in-chrome__computer",
            {"action": "hover"}
        ) == Phase.PRAXIC

    def test_computer_no_input_defaults_praxic(self):
        """Without input params, computer tool defaults to PRAXIC (safe)."""
        assert classify_tool("mcp__claude-in-chrome__computer") == Phase.PRAXIC

    def test_computer_unknown_action_defaults_praxic(self):
        assert classify_tool(
            "mcp__claude-in-chrome__computer",
            {"action": "unknown_future_action"}
        ) == Phase.PRAXIC

    def test_unknown_tool_defaults_praxic(self):
        assert classify_tool("mcp__claude-in-chrome__future_tool") == Phase.PRAXIC

    def test_non_chrome_tool(self):
        assert classify_tool("some_other_mcp_tool") == Phase.PRAXIC

    def test_all_computer_actions_covered(self):
        """Every known computer action must be in either NOETIC or PRAXIC set."""
        all_actions = COMPUTER_NOETIC_ACTIONS | COMPUTER_PRAXIC_ACTIONS
        expected = {
            "screenshot", "zoom", "wait",
            "left_click", "right_click", "double_click", "triple_click",
            "type", "key", "scroll", "left_click_drag", "scroll_to", "hover",
        }
        assert all_actions == expected


class TestIsBrowserTool:
    def test_chrome_tool(self):
        assert is_browser_tool("mcp__claude-in-chrome__read_page")

    def test_non_chrome_tool(self):
        assert not is_browser_tool("some_other_tool")

    def test_partial_match(self):
        assert not is_browser_tool("mcp__claude-in-chrome")  # No trailing __


class TestJavaScriptClassification:
    def test_read_only_js_is_noetic(self):
        js = "document.querySelectorAll('button').length"
        assert classify_javascript(js) == Phase.NOETIC

    def test_bounding_rect_is_noetic(self):
        js = "el.getBoundingClientRect()"
        assert classify_javascript(js) == Phase.NOETIC

    def test_click_is_praxic(self):
        js = "document.querySelector('button').click()"
        assert classify_javascript(js) == Phase.PRAXIC

    def test_innerhtml_is_praxic(self):
        js = "el.innerHTML = '<div>new</div>'"
        assert classify_javascript(js) == Phase.PRAXIC

    def test_fetch_is_praxic(self):
        js = "fetch('/api/data')"
        assert classify_javascript(js) == Phase.PRAXIC

    def test_navigation_is_praxic(self):
        js = "window.location.href = 'https://evil.com'"
        assert classify_javascript(js) == Phase.PRAXIC

    def test_unknown_js_defaults_praxic(self):
        js = "some.completely.unknown.api()"
        assert classify_javascript(js) == Phase.PRAXIC

    def test_complex_read_only(self):
        js = """
        JSON.stringify({
            width: window.innerWidth,
            height: window.innerHeight,
            scroll: window.scrollY
        })
        """
        assert classify_javascript(js) == Phase.NOETIC
