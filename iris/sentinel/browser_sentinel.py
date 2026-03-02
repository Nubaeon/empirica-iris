#!/usr/bin/env python3
"""Browser Sentinel — PreToolUse hook for epistemic gating of browser automation tools.

This hook intercepts mcp__claude-in-chrome__* tool calls and gates praxic actions
(clicks, form fills, navigation) through Empirica's epistemic assessment.

Noetic actions (read_page, find, screenshot) are always allowed.
Praxic actions require a valid PREFLIGHT + CHECK with 'proceed' decision.

Protocol: stdin = JSON {tool_name, tool_input, session_id}
          stdout = JSON {hookSpecificOutput: {permissionDecision, permissionDecisionReason}}

Usage in Claude Code settings.json:
    "PreToolUse": [{
        "matcher": "mcp__claude-in-chrome__.*",
        "hooks": [{
            "type": "command",
            "command": "python3 PATH/browser-sentinel.py",
            "timeout": 10
        }]
    }]
"""

from __future__ import annotations

import json
import os
import sqlite3
import sys
from pathlib import Path
from typing import Optional

# Import our classifier (installed as part of empirica-iris package)
try:
    from iris.sentinel.browser_classifier import (
        Phase,
        classify_javascript,
        classify_tool,
        is_browser_tool,
    )
except ImportError:
    # Fallback: minimal inline classification for standalone hook execution
    class Phase:
        NOETIC = "noetic"
        PRAXIC = "praxic"

    NOETIC_TOOLS_INLINE = {
        "mcp__claude-in-chrome__read_page",
        "mcp__claude-in-chrome__find",
        "mcp__claude-in-chrome__get_page_text",
        "mcp__claude-in-chrome__read_console_messages",
        "mcp__claude-in-chrome__read_network_requests",
        "mcp__claude-in-chrome__tabs_context_mcp",
        "mcp__claude-in-chrome__shortcuts_list",
    }
    NOETIC_ACTIONS_INLINE = {"screenshot", "zoom", "wait"}

    def is_browser_tool(name):
        return name.startswith("mcp__claude-in-chrome__")

    def classify_tool(name, inp=None):
        if name in NOETIC_TOOLS_INLINE:
            return Phase.NOETIC
        if name == "mcp__claude-in-chrome__computer" and inp:
            if inp.get("action") in NOETIC_ACTIONS_INLINE:
                return Phase.NOETIC
        return Phase.PRAXIC

    def classify_javascript(code):
        return Phase.PRAXIC


# --- Project resolver import (same pattern as sentinel-gate.py) ---

def _find_project_resolver():
    """Find and import project_resolver from empirica plugin lib."""
    # Try empirica package first
    try:
        from empirica.utils.session_resolver import (
            get_active_empirica_session_id,
            get_active_project_path,
            get_instance_id,
        )
        return get_instance_id, get_active_project_path, get_active_empirica_session_id
    except ImportError:
        pass

    # Try plugin lib path
    plugin_lib_paths = [
        Path.home() / ".claude" / "plugins" / "local" / "empirica-integration" / "lib",
        Path.home() / ".claude" / "plugins" / "local" / "empirica" / "lib",
    ]
    for lib_path in plugin_lib_paths:
        resolver_file = lib_path / "project_resolver.py"
        if resolver_file.exists():
            sys.path.insert(0, str(lib_path))
            try:
                from project_resolver import (
                    get_active_project_path,
                    get_active_session_id,
                    get_instance_id,
                )
                return get_instance_id, get_active_project_path, get_active_session_id
            except ImportError:
                sys.path.pop(0)

    return None, None, None


get_instance_id, get_active_project_path, get_active_session_id = _find_project_resolver()


# --- Hook response protocol ---

_autonomy_nudge: str = ""


def respond(decision: str, reason: str = "") -> None:
    """Output in Claude Code's expected hook format."""
    global _autonomy_nudge
    full_reason = reason
    show_nudge = False
    if decision == "allow" and _autonomy_nudge:
        full_reason = f"{reason} | {_autonomy_nudge}"
        show_nudge = True

    output: dict = {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": decision,
            "permissionDecisionReason": full_reason,
        }
    }
    if decision == "allow" and not show_nudge:
        output["suppressOutput"] = True
    print(json.dumps(output))


# --- Database queries ---

def _get_db_connection(project_path: Path) -> Optional[sqlite3.Connection]:
    """Get a read-only connection to the project's sessions database."""
    db_path = project_path / ".empirica" / "sessions" / "sessions.db"
    if not db_path.exists():
        return None
    try:
        conn = sqlite3.connect(str(db_path))
        conn.row_factory = sqlite3.Row
        return conn
    except Exception:
        return None


def _get_latest_reflex(conn: sqlite3.Connection, session_id: str, phase: str) -> Optional[dict]:
    """Get the most recent reflex record for a given phase."""
    try:
        cursor = conn.execute(
            """SELECT * FROM reflexes
               WHERE session_id = ? AND phase = ?
               ORDER BY timestamp DESC LIMIT 1""",
            (session_id, phase),
        )
        row = cursor.fetchone()
        if row:
            return dict(row)
    except Exception:
        pass
    return None


def _get_check_decision(conn: sqlite3.Connection, session_id: str, after_ts: str) -> Optional[str]:
    """Get the most recent CHECK decision after a given timestamp."""
    try:
        cursor = conn.execute(
            """SELECT reflex_data FROM reflexes
               WHERE session_id = ? AND phase = 'CHECK'
               AND timestamp > ?
               ORDER BY timestamp DESC LIMIT 1""",
            (session_id, after_ts),
        )
        row = cursor.fetchone()
        if row and row["reflex_data"]:
            data = json.loads(row["reflex_data"])
            return data.get("decision")
    except Exception:
        pass
    return None


def _has_findings_since(conn: sqlite3.Connection, session_id: str, since_ts: str) -> bool:
    """Check if any findings or unknowns were logged after a timestamp."""
    try:
        for table in ("project_findings", "project_unknowns"):
            cursor = conn.execute(
                f"SELECT 1 FROM {table} WHERE session_id = ? AND timestamp > ? LIMIT 1",
                (session_id, since_ts),
            )
            if cursor.fetchone():
                return True
    except Exception:
        pass
    return False


# --- Autonomy calibration ---

def _try_increment_tool_count(claude_session_id: str) -> tuple[int, float]:
    """Increment tool call counter and return (count, avg_turns)."""
    if not get_active_project_path:
        return 0, 0.0

    project_path = get_active_project_path(claude_session_id)
    if not project_path:
        return 0, 0.0

    instance_id = get_instance_id() if get_instance_id else None
    suffix = f"_{instance_id}" if instance_id else ""
    tx_file = Path(project_path) / ".empirica" / f"active_transaction{suffix}.json"

    if not tx_file.exists():
        return 0, 0.0

    try:
        with open(tx_file, "r") as f:
            tx_data = json.load(f)

        count = tx_data.get("tool_call_count", 0) + 1
        avg = tx_data.get("avg_turns", 0)
        tx_data["tool_call_count"] = count

        tmp_file = tx_file.with_suffix(".tmp")
        with open(tmp_file, "w") as f:
            json.dump(tx_data, f)
        tmp_file.rename(tx_file)

        return count, avg
    except Exception:
        return 0, 0.0


def _compute_nudge(count: int, avg: float) -> str:
    """Compute autonomy nudge message based on tool call ratio."""
    if avg <= 0 or count <= 0:
        return ""
    ratio = count / avg
    if ratio >= 2.0:
        return (
            f"AUTONOMY: Transaction at {count}/{avg:.0f} tool calls (2x avg). "
            f"POSTFLIGHT strongly recommended before continuing."
        )
    elif ratio >= 1.5:
        return (
            f"AUTONOMY: Transaction at {count}/{avg:.0f} tool calls (1.5x avg). "
            f"Consider POSTFLIGHT soon."
        )
    elif ratio >= 1.0:
        return (
            f"AUTONOMY: Transaction at {count}/{avg:.0f} tool calls (past avg). "
            f"Natural POSTFLIGHT point when current coherent chunk completes."
        )
    return ""


# --- Sentinel enabled check ---

def _is_sentinel_disabled() -> bool:
    """Check if sentinel is disabled via file flag or env var."""
    sentinel_flag = Path.home() / ".empirica" / "sentinel_enabled"
    if sentinel_flag.exists():
        try:
            return sentinel_flag.read_text().strip().lower() == "false"
        except Exception:
            pass
    return os.getenv("EMPIRICA_SENTINEL_LOOPING", "true").lower() == "false"


def _is_empirica_paused() -> bool:
    """Check if Empirica is paused (off-record mode)."""
    paused_flag = Path.home() / ".empirica" / "paused"
    if paused_flag.exists():
        try:
            return paused_flag.read_text().strip().lower() == "true"
        except Exception:
            pass
    return False


# --- JavaScript special handling ---

def _classify_js_tool(tool_input: dict) -> Phase:
    """Classify javascript_tool as NOETIC or PRAXIC based on code content.

    Our DOM extraction JS (getBoundingClientRect, querySelector) is read-only
    and should be allowed without CHECK. Mutating JS (click, innerHTML) is praxic.
    """
    js_code = tool_input.get("text", "")
    if not js_code:
        return Phase.PRAXIC
    return classify_javascript(js_code)


# --- Main sentinel logic ---

# Auto-proceed thresholds (same as main sentinel)
KNOW_THRESHOLD = 0.70
UNCERTAINTY_THRESHOLD = 0.35


def main():
    try:
        hook_input = json.loads(sys.stdin.read() or "{}")
    except Exception:
        hook_input = {}

    tool_name = hook_input.get("tool_name", "unknown")
    tool_input = hook_input.get("tool_input", {})
    claude_session_id = hook_input.get("session_id")

    # Only handle browser tools
    if not is_browser_tool(tool_name):
        respond("allow", f"Non-browser tool: {tool_name}")
        sys.exit(0)

    # --- AUTONOMY CALIBRATION ---
    global _autonomy_nudge
    try:
        if claude_session_id:
            aw_check = Path.home() / ".empirica" / f"active_work_{claude_session_id}.json"
            if aw_check.exists():
                count, avg = _try_increment_tool_count(claude_session_id)
                _autonomy_nudge = _compute_nudge(count, avg)
    except Exception:
        pass

    # --- CLASSIFICATION ---

    # Special case: javascript_tool with read-only code
    if tool_name == "mcp__claude-in-chrome__javascript_tool":
        phase = _classify_js_tool(tool_input)
        if phase == Phase.NOETIC:
            respond("allow", f"Browser noetic: {tool_name} (read-only JS)")
            sys.exit(0)

    # General classification
    phase = classify_tool(tool_name, tool_input)

    # NOETIC tools — always allowed
    if phase == Phase.NOETIC:
        action = tool_input.get("action", "")
        desc = f" ({action})" if action else ""
        respond("allow", f"Browser noetic: {tool_name}{desc}")
        sys.exit(0)

    # --- PRAXIC GATING ---
    # From here, tool is PRAXIC — requires authorization

    # SUBAGENT EXEMPTION
    if claude_session_id:
        try:
            aw_file = Path.home() / ".empirica" / f"active_work_{claude_session_id}.json"
            if not aw_file.exists():
                respond("allow", f"Browser subagent exemption: {tool_name}")
                sys.exit(0)
        except Exception:
            pass

    # OFF-RECORD / DISABLED checks
    if _is_empirica_paused():
        respond("allow", f"Browser praxic allowed (Empirica paused): {tool_name}")
        sys.exit(0)

    if _is_sentinel_disabled():
        respond("allow", f"Browser praxic allowed (sentinel disabled): {tool_name}")
        sys.exit(0)

    # --- RESOLVE PROJECT + SESSION ---
    project_path = None
    session_id = None

    if get_active_project_path:
        project_path = get_active_project_path(claude_session_id)
    if get_active_session_id:
        session_id = get_active_session_id(claude_session_id)

    if not project_path or not session_id:
        # Can't resolve project — fail open with warning
        action = tool_input.get("action", tool_name.split("__")[-1])
        respond(
            "allow",
            f"Browser sentinel: no project context for {tool_name} ({action}). "
            f"Praxic action allowed without gating.",
        )
        sys.exit(0)

    # --- DATABASE AUTHORIZATION ---
    conn = _get_db_connection(Path(project_path))
    if not conn:
        respond("allow", f"Browser sentinel: no DB at {project_path}. Fail-open.")
        sys.exit(0)

    try:
        # Check for PREFLIGHT
        preflight = _get_latest_reflex(conn, session_id, "PREFLIGHT")
        if not preflight:
            action = tool_input.get("action", tool_name.split("__")[-1])
            respond(
                "deny",
                f"Browser praxic BLOCKED: {tool_name} ({action}). "
                f"No PREFLIGHT found — submit PREFLIGHT before browser mutations.",
            )
            sys.exit(0)

        preflight_ts = preflight["timestamp"]

        # Check for POSTFLIGHT after PREFLIGHT (transaction closed)
        postflight = _get_latest_reflex(conn, session_id, "POSTFLIGHT")
        if postflight and postflight["timestamp"] > preflight_ts:
            action = tool_input.get("action", tool_name.split("__")[-1])
            respond(
                "deny",
                f"Browser praxic BLOCKED: {tool_name} ({action}). "
                f"Transaction closed (POSTFLIGHT after PREFLIGHT). Open new transaction.",
            )
            sys.exit(0)

        # AUTO-PROCEED: If vectors pass threshold, skip CHECK requirement
        know = preflight.get("know", 0)
        uncertainty = preflight.get("uncertainty", 1)
        if know >= KNOW_THRESHOLD and uncertainty <= UNCERTAINTY_THRESHOLD:
            action = tool_input.get("action", tool_name.split("__")[-1])
            respond(
                "allow",
                f"Browser praxic auto-proceed: {tool_name} ({action}). "
                f"know={know:.2f} >= {KNOW_THRESHOLD}, uncertainty={uncertainty:.2f} <= {UNCERTAINTY_THRESHOLD}.",
            )
            sys.exit(0)

        # CHECK REQUIRED: Look for valid CHECK after PREFLIGHT
        check_decision = _get_check_decision(conn, session_id, preflight_ts)

        if not check_decision:
            action = tool_input.get("action", tool_name.split("__")[-1])
            respond(
                "deny",
                f"Browser praxic BLOCKED: {tool_name} ({action}). "
                f"No CHECK found after PREFLIGHT. Submit CHECK before browser mutations. "
                f"(know={know:.2f}, uncertainty={uncertainty:.2f})",
            )
            sys.exit(0)

        if check_decision == "investigate":
            # CHECK said investigate — need more noetic work
            has_evidence = _has_findings_since(conn, session_id, preflight_ts)
            if not has_evidence:
                action = tool_input.get("action", tool_name.split("__")[-1])
                respond(
                    "deny",
                    f"Browser praxic BLOCKED: {tool_name} ({action}). "
                    f"CHECK returned 'investigate' — log findings before retrying CHECK.",
                )
                sys.exit(0)
            else:
                action = tool_input.get("action", tool_name.split("__")[-1])
                respond(
                    "deny",
                    f"Browser praxic BLOCKED: {tool_name} ({action}). "
                    f"CHECK returned 'investigate'. Re-submit CHECK with updated vectors.",
                )
                sys.exit(0)

        # CHECK returned 'proceed' — allow
        action = tool_input.get("action", tool_name.split("__")[-1])
        respond(
            "allow",
            f"Browser praxic authorized: {tool_name} ({action}). CHECK=proceed.",
        )

    finally:
        conn.close()


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        # Fail-open: sentinel crash should not block user
        respond("allow", f"Browser sentinel error (fail-open): {type(e).__name__}: {e}")
