"""MCP tool definitions for Empirica Iris.

These define the Iris MCP server tools that can be used by any MCP client.
Each tool is a function that takes parameters and returns results.

The actual MCP server (server.py) wraps these in the MCP protocol.
This separation keeps the tool logic testable without MCP dependencies.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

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
from iris.context.page_context import PageContext
from iris.lessons.browser_schema import BrowserLesson
from iris.lessons.recorder import RecordingSession


# --- Tool definitions ---

TOOL_DEFINITIONS = [
    {
        "name": "iris_map",
        "phase": "noetic",
        "description": "Generate an SVG PageMap from the current browser tab. "
        "Extracts interactive elements with bounding boxes and creates "
        "a spatial index for precise coordinate targeting.",
        "parameters": {
            "show_labels": {"type": "boolean", "default": True},
            "show_centers": {"type": "boolean", "default": True},
            "min_area": {"type": "number", "default": 0},
        },
    },
    {
        "name": "iris_stale",
        "phase": "noetic",
        "description": "Check if the current PageMap is still valid for the page. "
        "Uses a lightweight DOM fingerprint for fast validation.",
        "parameters": {
            "max_age": {"type": "number", "default": 120},
        },
    },
    {
        "name": "iris_find",
        "phase": "noetic",
        "description": "Find an element in the PageMap by description. "
        "Supports matching by role, name, CSS selector, or ref_id.",
        "parameters": {
            "role": {"type": "string", "default": ""},
            "name": {"type": "string", "default": ""},
            "css_selector": {"type": "string", "default": ""},
            "ref_id": {"type": "string", "default": ""},
        },
    },
    {
        "name": "iris_match",
        "phase": "noetic",
        "description": "Match a BrowserLesson against the current PageMap. "
        "Returns coverage (fraction of lesson steps that can be resolved).",
        "parameters": {
            "lesson_name": {"type": "string", "required": True},
        },
    },
    {
        "name": "iris_compile",
        "phase": "noetic",
        "description": "Compile a BrowserLesson + PageMap into an executable BatchPlan. "
        "Resolves each lesson step's target against the current page layout.",
        "parameters": {
            "lesson_name": {"type": "string", "required": True},
            "checkpoint_interval": {"type": "integer", "default": 5},
        },
    },
    {
        "name": "iris_execute",
        "phase": "praxic",
        "description": "Execute a compiled BatchPlan against the browser. "
        "Runs all matched steps with staleness checkpoints. "
        "REQUIRES epistemic gating (CHECK with 'proceed').",
        "parameters": {
            "plan_id": {"type": "string", "required": True},
        },
    },
    {
        "name": "iris_verify",
        "phase": "noetic",
        "description": "Verify the result of a batch execution or browser action. "
        "Returns JS to execute for a DOM fingerprint, then process_verify_result() "
        "compares pre/post state (URL, element count, staleness).",
        "parameters": {
            "expected_outcome": {"type": "string", "default": ""},
            "plan_id": {"type": "string", "default": ""},
        },
    },
    {
        "name": "iris_record",
        "phase": "praxic",
        "description": "Start/stop recording browser actions as a BrowserLesson. "
        "Records tool calls into lesson format for replay.",
        "parameters": {
            "action": {"type": "string", "enum": ["start", "stop"], "required": True},
            "name": {"type": "string", "default": ""},
            "description": {"type": "string", "default": ""},
        },
    },
]


# --- Tool registry for programmatic access ---

@dataclass
class ToolSpec:
    """Specification for an Iris MCP tool."""

    name: str
    phase: str  # "noetic" or "praxic"
    description: str
    parameters: dict

    @property
    def is_noetic(self) -> bool:
        return self.phase == "noetic"

    @property
    def is_praxic(self) -> bool:
        return self.phase == "praxic"


def get_tool_registry() -> dict[str, ToolSpec]:
    """Get all Iris tool specifications as a registry."""
    return {
        t["name"]: ToolSpec(
            name=t["name"],
            phase=t["phase"],
            description=t["description"],
            parameters=t.get("parameters", {}),
        )
        for t in TOOL_DEFINITIONS
    }


def get_noetic_tools() -> list[str]:
    """Get names of all noetic (read-only) Iris tools."""
    return [t["name"] for t in TOOL_DEFINITIONS if t["phase"] == "noetic"]


def get_praxic_tools() -> list[str]:
    """Get names of all praxic (mutating) Iris tools."""
    return [t["name"] for t in TOOL_DEFINITIONS if t["phase"] == "praxic"]
