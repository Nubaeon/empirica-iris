"""Tests for MCP tools and server."""

import pytest

from iris.mcp.tools import (
    TOOL_DEFINITIONS,
    ToolSpec,
    get_noetic_tools,
    get_praxic_tools,
    get_tool_registry,
)
from iris.mcp.server import (
    TOOL_HANDLERS,
    get_tool_list,
    handle_tool_call,
)


# --- Tool Definitions ---

class TestToolDefinitions:
    def test_all_tools_defined(self):
        names = {t["name"] for t in TOOL_DEFINITIONS}
        expected = {
            "iris_map", "iris_stale", "iris_find", "iris_match",
            "iris_compile", "iris_execute", "iris_verify", "iris_record",
        }
        assert names == expected

    def test_all_tools_have_phase(self):
        for td in TOOL_DEFINITIONS:
            assert td["phase"] in ("noetic", "praxic"), f"{td['name']} missing phase"

    def test_all_tools_have_description(self):
        for td in TOOL_DEFINITIONS:
            assert len(td["description"]) > 10, f"{td['name']} has short description"

    def test_noetic_tools(self):
        noetic = get_noetic_tools()
        assert "iris_map" in noetic
        assert "iris_stale" in noetic
        assert "iris_find" in noetic
        assert "iris_match" in noetic
        assert "iris_compile" in noetic
        assert "iris_verify" in noetic

    def test_praxic_tools(self):
        praxic = get_praxic_tools()
        assert "iris_execute" in praxic
        assert "iris_record" in praxic

    def test_execute_is_praxic(self):
        registry = get_tool_registry()
        assert registry["iris_execute"].is_praxic
        assert not registry["iris_execute"].is_noetic

    def test_map_is_noetic(self):
        registry = get_tool_registry()
        assert registry["iris_map"].is_noetic
        assert not registry["iris_map"].is_praxic


# --- Tool Registry ---

class TestToolRegistry:
    def test_registry_count(self):
        registry = get_tool_registry()
        assert len(registry) == 8

    def test_registry_returns_tool_specs(self):
        registry = get_tool_registry()
        for name, spec in registry.items():
            assert isinstance(spec, ToolSpec)
            assert spec.name == name

    def test_tool_spec_properties(self):
        spec = ToolSpec(
            name="test_tool",
            phase="noetic",
            description="A test tool",
            parameters={"x": {"type": "number"}},
        )
        assert spec.is_noetic
        assert not spec.is_praxic

    def test_tool_spec_praxic(self):
        spec = ToolSpec(
            name="test_tool",
            phase="praxic",
            description="A test tool",
            parameters={},
        )
        assert spec.is_praxic
        assert not spec.is_noetic


# --- MCP Server ---

class TestMCPServer:
    def test_get_tool_list(self):
        tools = get_tool_list()
        assert len(tools) == 8
        for tool in tools:
            assert "name" in tool
            assert "description" in tool
            assert "inputSchema" in tool
            assert tool["inputSchema"]["type"] == "object"

    def test_tool_list_names(self):
        tools = get_tool_list()
        names = {t["name"] for t in tools}
        assert "iris_map" in names
        assert "iris_execute" in names

    def test_handle_unknown_tool(self):
        result = handle_tool_call("iris_nonexistent", {})
        assert "error" in result
        assert "Unknown tool" in result["error"]

    def test_handle_iris_map(self):
        result = handle_tool_call("iris_map", {})
        assert "result" in result
        assert result["result"]["status"] == "requires_browser"

    def test_handle_iris_stale(self):
        result = handle_tool_call("iris_stale", {})
        assert "result" in result
        assert result["result"]["status"] == "requires_browser"

    def test_handle_iris_find(self):
        result = handle_tool_call("iris_find", {"role": "button", "name": "Submit"})
        assert "result" in result
        assert result["result"]["status"] == "requires_page_map"
        assert result["result"]["params"]["role"] == "button"

    def test_handle_iris_record_start(self):
        result = handle_tool_call("iris_record", {"action": "start", "name": "test"})
        assert "result" in result
        assert result["result"]["status"] == "recording_started"
        assert result["result"]["name"] == "test"

    def test_handle_iris_record_stop(self):
        result = handle_tool_call("iris_record", {"action": "stop", "name": "test"})
        assert "result" in result
        assert result["result"]["status"] == "recording_stopped"

    def test_handle_iris_record_invalid(self):
        result = handle_tool_call("iris_record", {"action": "pause"})
        assert "result" in result
        assert "error" in result["result"]

    def test_handle_unimplemented_tool(self):
        # iris_match exists in registry but has no handler yet
        result = handle_tool_call("iris_match", {"lesson_name": "test"})
        assert "error" in result
        assert "no handler" in result["error"]

    def test_tool_handlers_are_subset_of_registry(self):
        registry = get_tool_registry()
        for handler_name in TOOL_HANDLERS:
            assert handler_name in registry, f"Handler {handler_name} not in registry"
