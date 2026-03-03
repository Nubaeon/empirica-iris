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

NOTE: Full MCP protocol handling requires the `mcp` package (optional dep).
This module provides the tool routing and state management. Browser-dependent
tools (iris_map, iris_stale) use a two-phase pattern: Phase 1 returns JS to
execute, Phase 2 (process_*_result) accepts the JS output and processes it.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Optional

from iris.mcp.tools import TOOL_DEFINITIONS, get_tool_registry
from iris.mapper.page_map import PageMap
from iris.mapper.svg_generator import generate_page_map_svg
from iris.mapper.dom_extractor import (
    EXTRACT_INTERACTIVE_ELEMENTS_JS,
    STALENESS_FINGERPRINT_JS,
    parse_extraction_result,
)
from iris.mapper.staleness import check_staleness_from_fingerprint, check_staleness_by_age
from iris.batch.matcher import match_element, match_coverage
from iris.batch.compiler import compile_batch
from iris.batch.executor import prepare_execution, finalize_execution
from iris.lessons.browser_schema import BrowserLesson
from iris.lessons.recorder import RecordingSession
from iris.lessons.storage import LessonStore


# --- Server state ---

@dataclass
class IrisState:
    """In-memory state for the Iris MCP server.

    Holds the active PageMap, recording session, and compiled batch plans.
    Module-level singleton — one per server process.
    """

    page_map: Optional[PageMap] = None
    recording: Optional[RecordingSession] = None
    plans: dict = field(default_factory=dict)  # plan_id -> BatchPlan
    lesson_store: Optional[LessonStore] = None
    _plan_counter: int = 0

    def next_plan_id(self) -> str:
        self._plan_counter += 1
        return f"plan_{self._plan_counter}"

    def get_lesson_store(self) -> LessonStore:
        """Get or create the lesson store."""
        if self.lesson_store is None:
            self.lesson_store = LessonStore()
        return self.lesson_store

    def reset(self):
        """Reset all state. Useful for testing."""
        self.page_map = None
        self.recording = None
        self.plans.clear()
        self.lesson_store = None
        self._plan_counter = 0


# Module-level singleton
_state = IrisState()


def get_state() -> IrisState:
    """Get the server state singleton."""
    return _state


def reset_state():
    """Reset server state. For testing."""
    _state.reset()


# --- Tool list ---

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


# --- Tool dispatch ---

def handle_tool_call(tool_name: str, arguments: dict) -> dict:
    """Route a tool call to the appropriate handler.

    Returns a dict with 'result' or 'error' key.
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

def _handle_iris_map(args: dict) -> dict:
    """Phase 1 of iris_map: return JS to execute in the browser.

    After executing the JS, call process_map_result() with the output
    to parse elements and generate the SVG PageMap.
    """
    return {
        "status": "execute_js",
        "js": EXTRACT_INTERACTIVE_ELEMENTS_JS,
        "callback": "process_map_result",
        "options": {
            "show_labels": args.get("show_labels", True),
            "show_centers": args.get("show_centers", True),
            "min_area": args.get("min_area", 0),
        },
    }


def process_map_result(js_result: str, url: str = "", **svg_options) -> dict:
    """Phase 2 of iris_map: parse JS output and generate SVG.

    Args:
        js_result: JSON string from executing EXTRACT_INTERACTIVE_ELEMENTS_JS.
        url: Override URL (if not in JS result).
        **svg_options: show_labels, show_centers, min_area for SVG generation.

    Returns:
        Dict with page_map summary, svg string, and element count.
    """
    state = get_state()
    page_map = parse_extraction_result(js_result, url)
    generate_page_map_svg(
        page_map,
        show_labels=svg_options.get("show_labels", True),
        show_centers=svg_options.get("show_centers", True),
        min_area=svg_options.get("min_area", 0),
    )
    state.page_map = page_map

    return {
        "status": "ok",
        "summary": page_map.summary(),
        "svg": page_map.svg,
        "element_count": len(page_map.elements),
        "url": page_map.url,
        "content_hash": page_map.content_hash,
    }


def _handle_iris_stale(args: dict) -> dict:
    """Phase 1 of iris_stale: return JS to execute for fingerprint check.

    If no PageMap exists, returns an error. If the map can be checked by age
    alone (quick check), does so without requiring JS execution.
    """
    state = get_state()
    if not state.page_map:
        return {"status": "no_page_map", "is_stale": True, "reason": "No PageMap loaded"}

    max_age = args.get("max_age", 120)
    age_result = check_staleness_by_age(state.page_map, max_age)
    if age_result.is_stale:
        return {
            "status": "stale",
            "is_stale": True,
            "reason": age_result.reason,
            "age_seconds": age_result.age_seconds,
        }

    # Age is fine — need fingerprint check
    return {
        "status": "execute_js",
        "js": STALENESS_FINGERPRINT_JS,
        "callback": "process_stale_result",
        "age_seconds": age_result.age_seconds,
    }


def process_stale_result(fingerprint_json: str) -> dict:
    """Phase 2 of iris_stale: check fingerprint against stored PageMap.

    Args:
        fingerprint_json: JSON string from executing STALENESS_FINGERPRINT_JS.

    Returns:
        Staleness result with is_stale, reason, confidence.
    """
    state = get_state()
    if not state.page_map:
        return {"is_stale": True, "reason": "No PageMap loaded", "confidence": 0.0}

    result = check_staleness_from_fingerprint(state.page_map, fingerprint_json)
    return {
        "is_stale": result.is_stale,
        "reason": result.reason,
        "age_seconds": result.age_seconds,
        "element_count_delta": result.element_count_delta,
        "position_hash_changed": result.position_hash_changed,
        "confidence": result.confidence,
    }


def _handle_iris_find(args: dict) -> dict:
    """Find an element in the active PageMap."""
    state = get_state()
    if not state.page_map:
        return {"status": "no_page_map", "error": "No PageMap loaded. Run iris_map first."}

    result = match_element(
        state.page_map,
        ref_id=args.get("ref_id", ""),
        role=args.get("role", ""),
        name=args.get("name", ""),
        css_selector=args.get("css_selector", ""),
    )

    if not result.matched:
        return {
            "status": "not_found",
            "confidence": result.confidence,
        }

    el = result.element
    return {
        "status": "found",
        "ref_id": el.ref_id,
        "role": el.role,
        "name": el.name,
        "css_selector": el.css_selector,
        "center_x": el.center[0],
        "center_y": el.center[1],
        "bounds": {"x": el.bounds.x, "y": el.bounds.y,
                   "width": el.bounds.width, "height": el.bounds.height},
        "confidence": result.confidence,
        "strategy": result.strategy,
        "alternatives": len(result.alternatives),
    }


def _handle_iris_match(args: dict) -> dict:
    """Match a BrowserLesson against the active PageMap."""
    state = get_state()
    if not state.page_map:
        return {"status": "no_page_map", "error": "No PageMap loaded. Run iris_map first."}

    lesson_name = args.get("lesson_name", "")
    if not lesson_name:
        return {"error": "lesson_name is required"}

    # Try loading lesson from storage, fall back to direct lesson_steps
    lesson_steps = args.get("lesson_steps", [])
    if not lesson_steps:
        store = state.get_lesson_store()
        lesson = store.load(lesson_name)
        if lesson:
            lesson_steps = lesson.to_compiler_steps()
        else:
            return {
                "error": f"Lesson '{lesson_name}' not found in storage. "
                "Pass lesson_steps directly or save the lesson first.",
                "available_lessons": store.list_lessons(),
            }

    targets = []
    for step in lesson_steps:
        target = {}
        if step.get("role"):
            target["role"] = step["role"]
        if step.get("name"):
            target["name"] = step["name"]
        if step.get("css_selector"):
            target["css_selector"] = step["css_selector"]
        if step.get("ref_id"):
            target["ref_id"] = step["ref_id"]
        if target:
            targets.append(target)

    coverage, results = match_coverage(state.page_map, targets)
    return {
        "status": "ok",
        "lesson_name": lesson_name,
        "coverage": round(coverage, 3),
        "total_targets": len(targets),
        "matched": sum(1 for r in results if r.matched),
        "high_confidence": sum(1 for r in results if r.high_confidence),
        "results": [
            {
                "matched": r.matched,
                "confidence": round(r.confidence, 3),
                "strategy": r.strategy,
                "element_name": r.element.name if r.element else None,
            }
            for r in results
        ],
    }


def _handle_iris_compile(args: dict) -> dict:
    """Compile a BrowserLesson + PageMap into an executable BatchPlan."""
    state = get_state()
    if not state.page_map:
        return {"status": "no_page_map", "error": "No PageMap loaded. Run iris_map first."}

    lesson_name = args.get("lesson_name", "")
    checkpoint_interval = args.get("checkpoint_interval", 5)

    # Try loading lesson from storage, fall back to direct lesson_steps
    lesson_steps = args.get("lesson_steps", [])
    if not lesson_steps:
        if not lesson_name:
            return {"error": "lesson_name or lesson_steps is required"}
        store = state.get_lesson_store()
        lesson = store.load(lesson_name)
        if lesson:
            lesson_steps = lesson.to_compiler_steps()
        else:
            return {
                "error": f"Lesson '{lesson_name}' not found in storage. "
                "Pass lesson_steps directly or save the lesson first.",
                "available_lessons": store.list_lessons(),
            }

    plan = compile_batch(
        lesson_steps, state.page_map,
        lesson_name=lesson_name,
        checkpoint_interval=checkpoint_interval,
    )

    plan_id = state.next_plan_id()
    state.plans[plan_id] = plan

    return {
        "status": "compiled",
        "plan_id": plan_id,
        "summary": plan.summary(),
        "executable": plan.executable,
    }


def _handle_iris_execute(args: dict) -> dict:
    """Prepare tool calls for a compiled BatchPlan.

    Returns the list of MCP tool calls to dispatch. The caller
    is responsible for executing them against the browser and
    reporting results back via record_step_result().
    """
    state = get_state()
    plan_id = args.get("plan_id", "")
    if not plan_id or plan_id not in state.plans:
        return {"error": f"Plan '{plan_id}' not found. Compile a plan first."}

    plan = state.plans[plan_id]
    calls = prepare_execution(plan)

    if not calls:
        return {
            "status": "not_executable",
            "reason": "Plan did not produce executable tool calls",
            "summary": plan.summary(),
        }

    return {
        "status": "ready",
        "plan_id": plan_id,
        "tool_calls": calls,
        "total_calls": len(calls),
    }


def _handle_iris_verify(args: dict) -> dict:
    """Phase 1 of iris_verify: return JS + context for verification.

    Returns a staleness fingerprint JS to execute plus the expected state
    so the caller can compare. After executing the JS, call
    process_verify_result() with the fingerprint + current URL.
    """
    state = get_state()
    expected = args.get("expected_outcome", "")
    plan_id = args.get("plan_id", "")

    # Gather expected state from plan if available
    plan_context = {}
    if plan_id and plan_id in state.plans:
        plan = state.plans[plan_id]
        plan_context = {
            "lesson_name": plan.source_lesson,
            "total_steps": plan.total_steps,
            "matched_steps": plan.matched_steps,
        }

    if not state.page_map:
        return {
            "status": "execute_js",
            "js": STALENESS_FINGERPRINT_JS,
            "callback": "process_verify_result",
            "expected_outcome": expected,
            "pre_map_url": None,
            "pre_element_count": 0,
            "pre_content_hash": None,
            "plan_context": plan_context,
        }

    return {
        "status": "execute_js",
        "js": STALENESS_FINGERPRINT_JS,
        "callback": "process_verify_result",
        "expected_outcome": expected,
        "pre_map_url": state.page_map.url,
        "pre_element_count": state.page_map.element_count,
        "pre_content_hash": state.page_map.content_hash,
        "pre_map_age": state.page_map.age_seconds,
        "plan_context": plan_context,
    }


def process_verify_result(
    fingerprint_json: str,
    current_url: str = "",
    expected_outcome: str = "",
    pre_map_url: str | None = None,
    pre_element_count: int = 0,
    pre_content_hash: str | None = None,
) -> dict:
    """Phase 2 of iris_verify: compare post-action state with expectations.

    Args:
        fingerprint_json: JSON from STALENESS_FINGERPRINT_JS execution.
        current_url: The current page URL after actions.
        expected_outcome: What the caller expected to happen.
        pre_map_url: URL from PageMap before actions.
        pre_element_count: Element count before actions.
        pre_content_hash: Content hash before actions.

    Returns:
        Verification result with checks and confidence.
    """
    state = get_state()
    checks = []
    issues = []

    # Parse fingerprint
    try:
        fingerprint = json.loads(fingerprint_json)
        post_count = fingerprint.get("element_count", 0)
        post_hash = fingerprint.get("position_hash", 0)
    except (json.JSONDecodeError, KeyError):
        return {
            "status": "error",
            "error": "Failed to parse fingerprint JSON",
            "checks": [],
        }

    # Check 1: URL change detection
    url_changed = False
    if pre_map_url and current_url:
        url_changed = current_url != pre_map_url
        checks.append({
            "check": "url",
            "before": pre_map_url,
            "after": current_url,
            "changed": url_changed,
        })

    # Check 2: Element count delta
    count_delta = abs(post_count - pre_element_count) if pre_element_count else 0
    page_changed = count_delta > 3
    checks.append({
        "check": "element_count",
        "before": pre_element_count,
        "after": post_count,
        "delta": count_delta,
        "significant_change": page_changed,
    })

    # Check 3: Staleness against existing map
    staleness_result = None
    if state.page_map:
        staleness_result = check_staleness_from_fingerprint(
            state.page_map, fingerprint_json
        )
        checks.append({
            "check": "staleness",
            "is_stale": staleness_result.is_stale,
            "reason": staleness_result.reason,
            "confidence": staleness_result.confidence,
        })
        if staleness_result.is_stale:
            issues.append("PageMap is stale — re-map recommended before further actions")

    # Determine overall verification confidence
    # If page changed and we expected it to (navigation), that's good
    # If page didn't change and we expected it to, that's bad
    confidence = 0.5  # baseline
    if url_changed or page_changed:
        confidence = 0.7  # something happened
    if staleness_result and not staleness_result.is_stale:
        confidence = 0.8  # map still valid
    if not url_changed and not page_changed and pre_map_url:
        # Nothing changed — may or may not be expected
        confidence = 0.6

    return {
        "status": "verified",
        "checks": checks,
        "issues": issues,
        "confidence": round(confidence, 2),
        "page_changed": url_changed or page_changed,
        "url_changed": url_changed,
        "current_url": current_url,
        "expected_outcome": expected_outcome,
        "recommendation": "re-map" if (staleness_result and staleness_result.is_stale) else "ok",
    }


def _handle_iris_record(args: dict) -> dict:
    """Start/stop recording browser actions as a BrowserLesson."""
    state = get_state()
    action = args.get("action", "")

    if action == "start":
        if state.recording and state.recording.is_recording:
            return {"error": "Recording already in progress. Stop it first."}

        state.recording = RecordingSession(
            name=args.get("name", ""),
            description=args.get("description", ""),
        )
        return {
            "status": "recording_started",
            "name": state.recording.name,
        }

    elif action == "stop":
        if not state.recording:
            return {"error": "No recording in progress."}

        lesson = state.recording.finalize(
            name=args.get("name", ""),
            description=args.get("description", ""),
        )
        state.recording = None

        # Auto-save to lesson store
        store = state.get_lesson_store()
        saved_path = store.save(lesson)

        return {
            "status": "recording_stopped",
            "lesson": lesson.summary(),
            "lesson_data": lesson.to_dict(),
            "saved_to": str(saved_path),
        }

    return {"error": f"Unknown record action: {action}. Use 'start' or 'stop'."}


def record_action(tool_name: str, tool_input: dict, description: str = "") -> dict:
    """Record a browser action into the active recording session.

    Call this for each browser tool call while recording is active.
    Returns the recorded step info, or None if not recording.
    """
    state = get_state()
    if not state.recording or not state.recording.is_recording:
        return {"status": "not_recording"}

    step = state.recording.record_action(
        tool_name, tool_input,
        page_map=state.page_map,
        description=description,
    )

    if step is None:
        return {"status": "skipped", "reason": "Non-recordable action"}

    return {
        "status": "recorded",
        "step_order": step.order,
        "action_type": step.action_type.value,
        "description": step.description,
        "total_steps": state.recording.step_count,
    }


# --- Handler registry ---

TOOL_HANDLERS = {
    "iris_map": _handle_iris_map,
    "iris_stale": _handle_iris_stale,
    "iris_find": _handle_iris_find,
    "iris_match": _handle_iris_match,
    "iris_compile": _handle_iris_compile,
    "iris_execute": _handle_iris_execute,
    "iris_verify": _handle_iris_verify,
    "iris_record": _handle_iris_record,
}


# --- MCP server setup ---

def create_mcp_server():
    """Create and configure the MCP server with Iris tools.

    Returns the Server instance. Requires the `mcp` package.
    """
    from mcp.server import Server
    from mcp import types

    server = Server("empirica-iris", version="0.1.0")

    @server.list_tools()
    async def list_tools() -> list[types.Tool]:
        tools = []
        for td in TOOL_DEFINITIONS:
            tools.append(types.Tool(
                name=td["name"],
                description=td["description"],
                inputSchema={
                    "type": "object",
                    "properties": td.get("parameters", {}),
                },
            ))
        return tools

    @server.call_tool()
    async def call_tool(name: str, arguments: dict) -> list[types.TextContent]:
        result = handle_tool_call(name, arguments)
        return [types.TextContent(type="text", text=json.dumps(result, indent=2))]

    return server


# --- Entry point ---

def main():
    """Entry point for MCP server.

    When the mcp package is available, this runs a full MCP stdio server.
    Otherwise, it prints tool definitions and exits (useful for inspection).
    """
    try:
        from mcp.server.stdio import stdio_server
        import asyncio

        async def run():
            server = create_mcp_server()
            async with stdio_server() as (read_stream, write_stream):
                await server.run(
                    read_stream,
                    write_stream,
                    server.create_initialization_options(),
                )

        asyncio.run(run())
    except ImportError:
        print(json.dumps({
            "name": "empirica-iris",
            "version": "0.1.0",
            "tools": get_tool_list(),
        }, indent=2))


if __name__ == "__main__":
    main()
