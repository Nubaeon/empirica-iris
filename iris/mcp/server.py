"""MCP server for Empirica Iris.

Exposes Iris tools (map, stale, find, match, compile, execute, verify, record)
as an MCP server that any MCP client can connect to.

Usage:
    empirica-iris serve [--port PORT]

Or in Claude Code .mcp.json:
    {
        "mcpServers": {
            "empirica-iris": {
                "command": "python3",
                "args": ["-m", "iris.mcp.server"]
            }
        }
    }

NOTE: Full MCP server implementation requires the `mcp` package.
This module provides the server skeleton and tool routing.
The actual MCP protocol handling is deferred to when the mcp package
is available as an optional dependency.
"""

from __future__ import annotations

import json
import sys

from iris.mcp.tools import TOOL_DEFINITIONS, get_tool_registry


def get_tool_list() -> list[dict]:
    """Return MCP-formatted tool list for server capabilities."""
    tools = []
    for td in TOOL_DEFINITIONS:
        tool = {
            "name": td["name"],
            "description": td["description"],
            "inputSchema": {
                "type": "object",
                "properties": td.get("parameters", {}),
            },
        }
        tools.append(tool)
    return tools


def handle_tool_call(tool_name: str, arguments: dict) -> dict:
    """Route a tool call to the appropriate handler.

    Returns a dict with 'result' or 'error' key.
    This is the main dispatch function — individual handlers are registered below.
    """
    registry = get_tool_registry()
    if tool_name not in registry:
        return {"error": f"Unknown tool: {tool_name}"}

    handler = TOOL_HANDLERS.get(tool_name)
    if not handler:
        return {"error": f"Tool {tool_name} has no handler yet (coming soon)"}

    try:
        return {"result": handler(arguments)}
    except Exception as e:
        return {"error": f"{type(e).__name__}: {e}"}


# --- Tool handlers ---
# These are stubs that will be fully implemented when the MCP server is integrated.
# For now they provide the interface contract.

def _handle_iris_map(args: dict) -> dict:
    """Handler for iris_map — requires browser tab context (injected at runtime)."""
    return {
        "status": "requires_browser",
        "js_to_execute": "EXTRACT_INTERACTIVE_ELEMENTS_JS",
        "note": "Execute the JS snippet in the browser, then call parse_extraction_result() "
        "and generate_page_map_svg() with the result.",
    }


def _handle_iris_stale(args: dict) -> dict:
    """Handler for iris_stale — requires browser tab context."""
    return {
        "status": "requires_browser",
        "js_to_execute": "STALENESS_FINGERPRINT_JS",
        "note": "Execute the JS snippet, then call check_staleness_from_fingerprint().",
    }


def _handle_iris_find(args: dict) -> dict:
    """Handler for iris_find — requires active PageMap."""
    return {
        "status": "requires_page_map",
        "params": args,
        "note": "Call match_element() with the active PageMap and search criteria.",
    }


def _handle_iris_record(args: dict) -> dict:
    """Handler for iris_record — start/stop recording."""
    action = args.get("action", "")
    if action == "start":
        return {
            "status": "recording_started",
            "name": args.get("name", ""),
        }
    elif action == "stop":
        return {
            "status": "recording_stopped",
            "name": args.get("name", ""),
        }
    return {"error": f"Unknown record action: {action}"}


TOOL_HANDLERS = {
    "iris_map": _handle_iris_map,
    "iris_stale": _handle_iris_stale,
    "iris_find": _handle_iris_find,
    "iris_record": _handle_iris_record,
}


def main():
    """Entry point for MCP server.

    When the mcp package is available, this runs a full MCP stdio server.
    Otherwise, it prints tool definitions and exits.
    """
    try:
        # Try to use the MCP SDK
        from mcp.server.stdio import stdio_server
        # Full MCP server setup would go here
        print(json.dumps({"info": "MCP server mode requires mcp package >= 1.0.0"}), file=sys.stderr)
    except ImportError:
        # Fallback: print tool definitions as JSON
        print(json.dumps({
            "name": "empirica-iris",
            "version": "0.1.0",
            "tools": get_tool_list(),
        }, indent=2))


if __name__ == "__main__":
    main()
