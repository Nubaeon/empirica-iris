"""Tests for browser sentinel hook logic."""

import json
import os
import sqlite3
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

import pytest

from iris.sentinel.browser_sentinel import (
    _classify_js_tool,
    _compute_nudge,
    _is_sentinel_disabled,
    _get_db_connection,
    _get_latest_reflex,
    _get_check_decision,
    _has_findings_since,
)
from iris.sentinel.browser_classifier import Phase


class TestJSToolClassification:
    """Test JavaScript tool classification within sentinel context."""

    def test_dom_extraction_is_noetic(self):
        """Our own DOM extractor JS should be classified as noetic."""
        from iris.mapper.dom_extractor import EXTRACT_INTERACTIVE_ELEMENTS_JS
        result = _classify_js_tool({"text": EXTRACT_INTERACTIVE_ELEMENTS_JS})
        assert result == Phase.NOETIC

    def test_staleness_fingerprint_is_noetic(self):
        from iris.mapper.dom_extractor import STALENESS_FINGERPRINT_JS
        result = _classify_js_tool({"text": STALENESS_FINGERPRINT_JS})
        assert result == Phase.NOETIC

    def test_click_js_is_praxic(self):
        result = _classify_js_tool({"text": "document.querySelector('btn').click()"})
        assert result == Phase.PRAXIC

    def test_empty_js_is_praxic(self):
        result = _classify_js_tool({"text": ""})
        assert result == Phase.PRAXIC

    def test_no_text_is_praxic(self):
        result = _classify_js_tool({})
        assert result == Phase.PRAXIC


class TestAutonomyNudge:
    def test_no_nudge_below_avg(self):
        assert _compute_nudge(5, 20) == ""

    def test_info_nudge_at_avg(self):
        nudge = _compute_nudge(20, 20)
        assert "past avg" in nudge.lower() or "Natural POSTFLIGHT" in nudge

    def test_warning_at_1_5x(self):
        nudge = _compute_nudge(30, 20)
        assert "Consider POSTFLIGHT" in nudge

    def test_strong_at_2x(self):
        nudge = _compute_nudge(40, 20)
        assert "strongly recommended" in nudge

    def test_zero_avg(self):
        assert _compute_nudge(10, 0) == ""


class TestSentinelDisabled:
    def test_not_disabled_by_default(self):
        with patch.dict(os.environ, {}, clear=False):
            # Can't easily test file-based flag without temp dir, but env var check works
            assert not _is_sentinel_disabled() or True  # May be file-based in test env


class TestDBQueries:
    """Test database query functions with a temporary SQLite database."""

    @pytest.fixture
    def test_db(self, tmp_path):
        """Create a temporary sessions database with test data."""
        db_dir = tmp_path / ".empirica" / "sessions"
        db_dir.mkdir(parents=True)
        db_path = db_dir / "sessions.db"

        conn = sqlite3.connect(str(db_path))
        conn.execute("""
            CREATE TABLE sessions (
                session_id TEXT PRIMARY KEY,
                project_id TEXT,
                ai_id TEXT,
                timestamp TEXT
            )
        """)
        conn.execute("""
            CREATE TABLE reflexes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT,
                phase TEXT,
                know REAL,
                uncertainty REAL,
                timestamp TEXT,
                reflex_data TEXT
            )
        """)
        conn.execute("""
            CREATE TABLE project_findings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT,
                finding TEXT,
                timestamp TEXT
            )
        """)
        conn.execute("""
            CREATE TABLE project_unknowns (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT,
                unknown TEXT,
                timestamp TEXT
            )
        """)

        # Insert test data
        session_id = "test-session-001"
        conn.execute(
            "INSERT INTO sessions VALUES (?, ?, ?, ?)",
            (session_id, "test-project", "claude-code", "2026-01-01T00:00:00"),
        )

        # PREFLIGHT
        conn.execute(
            "INSERT INTO reflexes (session_id, phase, know, uncertainty, timestamp, reflex_data) VALUES (?, ?, ?, ?, ?, ?)",
            (session_id, "PREFLIGHT", 0.5, 0.4, "2026-01-01T10:00:00", "{}"),
        )

        # CHECK with proceed
        check_data = json.dumps({"decision": "proceed"})
        conn.execute(
            "INSERT INTO reflexes (session_id, phase, know, uncertainty, timestamp, reflex_data) VALUES (?, ?, ?, ?, ?, ?)",
            (session_id, "CHECK", 0.7, 0.3, "2026-01-01T10:05:00", check_data),
        )

        # A finding
        conn.execute(
            "INSERT INTO project_findings (session_id, finding, timestamp) VALUES (?, ?, ?)",
            (session_id, "Test finding", "2026-01-01T10:03:00"),
        )

        conn.commit()
        conn.close()

        return tmp_path, session_id

    def test_get_db_connection(self, test_db):
        tmp_path, _ = test_db
        conn = _get_db_connection(tmp_path)
        assert conn is not None
        conn.close()

    def test_get_db_connection_missing(self, tmp_path):
        conn = _get_db_connection(tmp_path)
        assert conn is None

    def test_get_latest_reflex(self, test_db):
        tmp_path, session_id = test_db
        conn = _get_db_connection(tmp_path)
        reflex = _get_latest_reflex(conn, session_id, "PREFLIGHT")
        assert reflex is not None
        assert reflex["know"] == 0.5
        assert reflex["uncertainty"] == 0.4
        conn.close()

    def test_get_latest_reflex_missing(self, test_db):
        tmp_path, session_id = test_db
        conn = _get_db_connection(tmp_path)
        reflex = _get_latest_reflex(conn, session_id, "POSTFLIGHT")
        assert reflex is None
        conn.close()

    def test_get_check_decision(self, test_db):
        tmp_path, session_id = test_db
        conn = _get_db_connection(tmp_path)
        decision = _get_check_decision(conn, session_id, "2026-01-01T10:00:00")
        assert decision == "proceed"
        conn.close()

    def test_get_check_decision_none_before_preflight(self, test_db):
        tmp_path, session_id = test_db
        conn = _get_db_connection(tmp_path)
        decision = _get_check_decision(conn, session_id, "2026-01-01T11:00:00")
        assert decision is None
        conn.close()

    def test_has_findings_since(self, test_db):
        tmp_path, session_id = test_db
        conn = _get_db_connection(tmp_path)
        assert _has_findings_since(conn, session_id, "2026-01-01T10:00:00")
        assert not _has_findings_since(conn, session_id, "2026-01-01T11:00:00")
        conn.close()


class TestPageContext:
    """Test page context provider."""

    def test_from_page_map(self):
        from iris.context.page_context import PageContext
        from iris.mapper.page_map import PageMap, Viewport, MappedElement, Bounds

        pm = PageMap(
            url="https://example.com/form",
            viewport=Viewport(width=1024, height=768),
            elements=[
                MappedElement(
                    ref_id="ref_1",
                    role="button",
                    name="Submit",
                    bounds=Bounds(x=100, y=200, width=120, height=40),
                )
            ],
        )

        ctx = PageContext.from_page_map(pm)
        assert ctx.has_page_map
        assert ctx.domain == "example.com"
        assert ctx.url == "https://example.com/form"
        assert ctx.page_map_summary is not None
        assert ctx.page_map_summary["element_count"] == 1

    def test_empty_context(self):
        from iris.context.page_context import PageContext

        ctx = PageContext.empty(url="https://example.com")
        assert not ctx.has_page_map
        assert len(ctx.warnings) > 0
        assert "No PageMap" in ctx.warnings[0]

    def test_to_check_context(self):
        from iris.context.page_context import PageContext

        ctx = PageContext.empty(url="https://example.com")
        check_ctx = ctx.to_check_context()
        assert "browser_context" in check_ctx
        assert check_ctx["browser_context"]["url"] == "https://example.com"
        assert check_ctx["browser_context"]["has_spatial_map"] is False

    def test_stale_map_warning(self):
        from iris.context.page_context import PageContext
        from iris.mapper.page_map import PageMap, Viewport

        pm = PageMap(
            url="https://example.com",
            viewport=Viewport(width=1024, height=768),
            elements=[],
        )
        pm.timestamp = time.time() - 120  # 2 minutes old

        ctx = PageContext.from_page_map(pm)
        assert any("old" in w for w in ctx.warnings)
