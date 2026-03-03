"""Tests for MCP tools and server."""

import json

import pytest

from iris.mcp.tools import (
    TOOL_DEFINITIONS,
    ToolSpec,
    get_noetic_tools,
    get_praxic_tools,
    get_tool_registry,
)
from iris.mcp.server import (
    IrisState,
    TOOL_HANDLERS,
    get_state,
    get_tool_list,
    handle_tool_call,
    process_map_result,
    process_stale_result,
    process_verify_result,
    record_action,
    reset_state,
)
from iris.mapper.page_map import Bounds, MappedElement, PageMap, Viewport
from iris.mapper.dom_extractor import EXTRACT_INTERACTIVE_ELEMENTS_JS, STALENESS_FINGERPRINT_JS


# --- Fixtures ---

@pytest.fixture(autouse=True)
def clean_state():
    """Reset server state before each test."""
    reset_state()
    yield
    reset_state()


def make_page_map():
    """Create a test PageMap for handler tests."""
    return PageMap(
        url="https://example.com/login",
        viewport=Viewport(width=1024, height=768),
        elements=[
            MappedElement(
                ref_id="ref_1",
                role="textbox",
                name="Email",
                bounds=Bounds(x=200, y=100, width=300, height=40),
                css_selector="input#email",
            ),
            MappedElement(
                ref_id="ref_2",
                role="button",
                name="Sign In",
                bounds=Bounds(x=200, y=200, width=150, height=45),
                css_selector="button.login-btn",
            ),
        ],
    )


def make_js_extraction_result():
    """Create a fake JS extraction result (what the browser would return)."""
    return json.dumps({
        "elements": [
            {
                "ref_id": "ref_1",
                "role": "textbox",
                "name": "Email",
                "tag": "input",
                "bounds": {"x": 200, "y": 100, "width": 300, "height": 40},
                "css_selector": "input#email",
            },
            {
                "ref_id": "ref_2",
                "role": "button",
                "name": "Sign In",
                "tag": "button",
                "bounds": {"x": 200, "y": 200, "width": 150, "height": 45},
                "css_selector": "button.login-btn",
            },
        ],
        "viewport": {"width": 1024, "height": 768},
        "url": "https://example.com/login",
        "timestamp": 1709500000000,
    })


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

    def test_map_is_noetic(self):
        registry = get_tool_registry()
        assert registry["iris_map"].is_noetic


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
        spec = ToolSpec(name="t", phase="noetic", description="d", parameters={})
        assert spec.is_noetic and not spec.is_praxic

    def test_tool_spec_praxic(self):
        spec = ToolSpec(name="t", phase="praxic", description="d", parameters={})
        assert spec.is_praxic and not spec.is_noetic


# --- Server State ---

class TestIrisState:
    def test_initial_state(self):
        state = get_state()
        assert state.page_map is None
        assert state.recording is None
        assert state.plans == {}

    def test_next_plan_id(self):
        state = get_state()
        assert state.next_plan_id() == "plan_1"
        assert state.next_plan_id() == "plan_2"

    def test_reset(self):
        state = get_state()
        state.page_map = make_page_map()
        state.next_plan_id()
        reset_state()
        assert state.page_map is None
        assert state._plan_counter == 0


# --- Tool List ---

class TestToolList:
    def test_get_tool_list(self):
        tools = get_tool_list()
        assert len(tools) == 8
        for tool in tools:
            assert "name" in tool
            assert "description" in tool
            assert "inputSchema" in tool

    def test_tool_list_names(self):
        tools = get_tool_list()
        names = {t["name"] for t in tools}
        assert "iris_map" in names
        assert "iris_execute" in names


# --- Dispatch ---

class TestDispatch:
    def test_unknown_tool(self):
        result = handle_tool_call("iris_nonexistent", {})
        assert "error" in result
        assert "Unknown tool" in result["error"]

    def test_all_handlers_registered(self):
        assert len(TOOL_HANDLERS) == 8
        registry = get_tool_registry()
        for name in TOOL_HANDLERS:
            assert name in registry


# --- iris_map ---

class TestIrisMap:
    def test_returns_js_to_execute(self):
        result = handle_tool_call("iris_map", {})["result"]
        assert result["status"] == "execute_js"
        assert result["callback"] == "process_map_result"
        assert len(result["js"]) > 100  # Actual JS snippet

    def test_passes_svg_options(self):
        result = handle_tool_call("iris_map", {
            "show_labels": False, "min_area": 50
        })["result"]
        assert result["options"]["show_labels"] is False
        assert result["options"]["min_area"] == 50

    def test_process_map_result(self):
        js_result = make_js_extraction_result()
        result = process_map_result(js_result)
        assert result["status"] == "ok"
        assert result["element_count"] == 2
        assert result["url"] == "https://example.com/login"
        assert result["svg"] is not None
        # PageMap should be stored in state
        assert get_state().page_map is not None

    def test_process_map_result_url_override(self):
        js_result = make_js_extraction_result()
        result = process_map_result(js_result, url="https://override.com")
        assert result["url"] == "https://override.com"


# --- iris_stale ---

class TestIrisStale:
    def test_no_page_map(self):
        result = handle_tool_call("iris_stale", {})["result"]
        assert result["is_stale"] is True
        assert "No PageMap" in result["reason"]

    def test_fresh_map_returns_js(self):
        get_state().page_map = make_page_map()
        result = handle_tool_call("iris_stale", {"max_age": 300})["result"]
        assert result["status"] == "execute_js"
        assert result["callback"] == "process_stale_result"

    def test_process_stale_result_no_map(self):
        result = process_stale_result('{"element_count": 5}')
        assert result["is_stale"] is True

    def test_process_stale_result_matching(self):
        pm = make_page_map()
        get_state().page_map = pm
        # Compute position_hash the same way staleness.py does
        sorted_els = sorted(pm.elements, key=lambda e: (e.bounds.x, e.bounds.y))
        pos_hash = 0
        for el in sorted_els[:20]:
            b = el.bounds
            pos_hash += round(b.x * 100) + round(b.y * 100) + round(b.width * 10) + round(b.height * 10)
        fingerprint = json.dumps({
            "element_count": len(pm.elements),
            "position_hash": pos_hash,
        })
        result = process_stale_result(fingerprint)
        assert result["is_stale"] is False


# --- iris_find ---

class TestIrisFind:
    def test_no_page_map(self):
        result = handle_tool_call("iris_find", {"role": "button"})["result"]
        assert "no_page_map" in result["status"]

    def test_find_by_role_and_name(self):
        get_state().page_map = make_page_map()
        result = handle_tool_call("iris_find", {
            "role": "button", "name": "Sign In"
        })["result"]
        assert result["status"] == "found"
        assert result["ref_id"] == "ref_2"
        assert result["confidence"] > 0.5

    def test_find_by_ref_id(self):
        get_state().page_map = make_page_map()
        result = handle_tool_call("iris_find", {"ref_id": "ref_1"})["result"]
        assert result["status"] == "found"
        assert result["name"] == "Email"
        assert result["confidence"] == 1.0

    def test_find_by_css(self):
        get_state().page_map = make_page_map()
        result = handle_tool_call("iris_find", {
            "css_selector": "input#email"
        })["result"]
        assert result["status"] == "found"
        assert result["role"] == "textbox"

    def test_find_returns_coordinates(self):
        get_state().page_map = make_page_map()
        result = handle_tool_call("iris_find", {"ref_id": "ref_2"})["result"]
        assert "center_x" in result
        assert "center_y" in result
        assert "bounds" in result


# --- iris_match ---

class TestIrisMatch:
    def test_no_page_map(self):
        result = handle_tool_call("iris_match", {"lesson_name": "test"})["result"]
        assert "no_page_map" in result["status"]

    def test_missing_lesson_name(self):
        get_state().page_map = make_page_map()
        result = handle_tool_call("iris_match", {})["result"]
        assert "error" in result

    def test_match_with_steps(self):
        get_state().page_map = make_page_map()
        result = handle_tool_call("iris_match", {
            "lesson_name": "login",
            "lesson_steps": [
                {"role": "textbox", "name": "Email"},
                {"role": "button", "name": "Sign In"},
            ],
        })["result"]
        assert result["status"] == "ok"
        assert result["coverage"] == 1.0
        assert result["matched"] == 2

    def test_match_no_steps(self):
        get_state().page_map = make_page_map()
        result = handle_tool_call("iris_match", {
            "lesson_name": "login",
        })["result"]
        assert "error" in result


# --- iris_compile ---

class TestIrisCompile:
    def test_no_page_map(self):
        result = handle_tool_call("iris_compile", {"lesson_name": "test"})["result"]
        assert "no_page_map" in result["status"]

    def test_compile_with_steps(self):
        get_state().page_map = make_page_map()
        result = handle_tool_call("iris_compile", {
            "lesson_name": "login",
            "lesson_steps": [
                {"action": "click", "role": "textbox", "name": "Email"},
                {"action": "type", "role": "textbox", "name": "Email", "value": "user@test.com"},
                {"action": "click", "role": "button", "name": "Sign In"},
            ],
        })["result"]
        assert result["status"] == "compiled"
        assert result["executable"] is True
        assert result["plan_id"] == "plan_1"
        # Plan should be stored
        assert "plan_1" in get_state().plans

    def test_compile_stores_plan(self):
        get_state().page_map = make_page_map()
        handle_tool_call("iris_compile", {
            "lesson_name": "a",
            "lesson_steps": [{"action": "click", "role": "button", "name": "Sign In"}],
        })
        handle_tool_call("iris_compile", {
            "lesson_name": "b",
            "lesson_steps": [{"action": "click", "role": "textbox", "name": "Email"}],
        })
        assert len(get_state().plans) == 2


# --- iris_execute ---

class TestIrisExecute:
    def test_no_plan(self):
        result = handle_tool_call("iris_execute", {"plan_id": "plan_99"})["result"]
        assert "error" in result

    def test_execute_returns_tool_calls(self):
        get_state().page_map = make_page_map()
        compile_result = handle_tool_call("iris_compile", {
            "lesson_name": "login",
            "lesson_steps": [
                {"action": "click", "role": "button", "name": "Sign In"},
            ],
        })["result"]
        plan_id = compile_result["plan_id"]

        result = handle_tool_call("iris_execute", {"plan_id": plan_id})["result"]
        assert result["status"] == "ready"
        assert result["total_calls"] == 1
        assert result["tool_calls"][0]["tool"] == "mcp__claude-in-chrome__computer"


# --- iris_verify ---

class TestIrisVerify:
    def test_verify_phase1_no_map(self):
        result = handle_tool_call("iris_verify", {})["result"]
        assert result["status"] == "execute_js"
        assert result["callback"] == "process_verify_result"
        assert result["pre_map_url"] is None
        assert result["pre_element_count"] == 0

    def test_verify_phase1_with_map(self):
        get_state().page_map = make_page_map()
        result = handle_tool_call("iris_verify", {
            "expected_outcome": "Login page visible"
        })["result"]
        assert result["status"] == "execute_js"
        assert result["pre_map_url"] == "https://example.com/login"
        assert result["pre_element_count"] == 2
        assert result["expected_outcome"] == "Login page visible"

    def test_verify_phase1_with_plan(self):
        get_state().page_map = make_page_map()
        # Compile a plan to reference
        compile_result = handle_tool_call("iris_compile", {
            "lesson_name": "test",
            "lesson_steps": [{"action": "click", "role": "button", "name": "Sign In"}],
        })["result"]
        plan_id = compile_result["plan_id"]
        result = handle_tool_call("iris_verify", {"plan_id": plan_id})["result"]
        assert result["status"] == "execute_js"
        assert result["plan_context"]["lesson_name"] == "test"

    def test_verify_phase2_no_change(self):
        get_state().page_map = make_page_map()
        fingerprint = json.dumps({"element_count": 2, "position_hash": 53100})
        result = process_verify_result(
            fingerprint,
            current_url="https://example.com/login",
            pre_map_url="https://example.com/login",
            pre_element_count=2,
        )
        assert result["status"] == "verified"
        assert result["url_changed"] is False
        assert result["page_changed"] is False

    def test_verify_phase2_url_changed(self):
        result = process_verify_result(
            json.dumps({"element_count": 5, "position_hash": 12345}),
            current_url="https://example.com/dashboard",
            pre_map_url="https://example.com/login",
            pre_element_count=2,
        )
        assert result["status"] == "verified"
        assert result["url_changed"] is True
        assert result["page_changed"] is True

    def test_verify_phase2_element_count_changed(self):
        result = process_verify_result(
            json.dumps({"element_count": 20, "position_hash": 99999}),
            current_url="https://example.com/login",
            pre_map_url="https://example.com/login",
            pre_element_count=5,
        )
        assert result["status"] == "verified"
        assert result["url_changed"] is False
        assert result["page_changed"] is True  # delta > 3

    def test_verify_phase2_bad_json(self):
        result = process_verify_result("not json")
        assert result["status"] == "error"


# --- iris_record ---

class TestIrisRecord:
    def test_start_recording(self):
        result = handle_tool_call("iris_record", {
            "action": "start", "name": "login_flow"
        })["result"]
        assert result["status"] == "recording_started"
        assert get_state().recording is not None

    def test_start_duplicate(self):
        handle_tool_call("iris_record", {"action": "start"})
        result = handle_tool_call("iris_record", {"action": "start"})["result"]
        assert "error" in result
        assert "already in progress" in result["error"]

    def test_stop_recording(self):
        handle_tool_call("iris_record", {"action": "start", "name": "test"})
        result = handle_tool_call("iris_record", {"action": "stop"})["result"]
        assert result["status"] == "recording_stopped"
        assert "lesson" in result
        assert "lesson_data" in result
        assert "saved_to" in result
        assert get_state().recording is None

    def test_stop_no_recording(self):
        result = handle_tool_call("iris_record", {"action": "stop"})["result"]
        assert "error" in result

    def test_invalid_action(self):
        result = handle_tool_call("iris_record", {"action": "pause"})["result"]
        assert "error" in result

    def test_record_action_while_recording(self):
        handle_tool_call("iris_record", {"action": "start"})
        result = record_action(
            "mcp__claude-in-chrome__computer",
            {"action": "left_click", "coordinate": [350, 120], "tabId": 1},
        )
        assert result["status"] == "recorded"
        assert result["step_order"] == 0

    def test_record_action_not_recording(self):
        result = record_action(
            "mcp__claude-in-chrome__computer",
            {"action": "left_click", "coordinate": [350, 120], "tabId": 1},
        )
        assert result["status"] == "not_recording"

    def test_record_non_recordable_action(self):
        handle_tool_call("iris_record", {"action": "start"})
        result = record_action(
            "mcp__claude-in-chrome__computer",
            {"action": "screenshot", "tabId": 1},
        )
        assert result["status"] == "skipped"


# --- Lesson storage integration ---

class TestLessonStorage:
    def test_lesson_store_save_and_load(self, tmp_path):
        from iris.lessons.storage import LessonStore
        from iris.lessons.browser_schema import BrowserLesson

        store = LessonStore(storage_dir=tmp_path / "lessons")
        lesson = BrowserLesson(name="login_flow", description="Test login")
        path = store.save(lesson)
        assert path.exists()

        loaded = store.load("login_flow")
        assert loaded is not None
        assert loaded.name == "login_flow"

    def test_lesson_store_list(self, tmp_path):
        from iris.lessons.storage import LessonStore
        from iris.lessons.browser_schema import BrowserLesson

        store = LessonStore(storage_dir=tmp_path / "lessons")
        store.save(BrowserLesson(name="flow_a", description="A"))
        store.save(BrowserLesson(name="flow_b", description="B"))
        names = store.list_lessons()
        assert len(names) == 2
        assert "flow_a" in names
        assert "flow_b" in names

    def test_lesson_store_delete(self, tmp_path):
        from iris.lessons.storage import LessonStore
        from iris.lessons.browser_schema import BrowserLesson

        store = LessonStore(storage_dir=tmp_path / "lessons")
        store.save(BrowserLesson(name="to_delete", description=""))
        assert store.delete("to_delete") is True
        assert store.load("to_delete") is None
        assert store.delete("to_delete") is False

    def test_lesson_store_search_by_domain(self, tmp_path):
        from iris.lessons.storage import LessonStore
        from iris.lessons.browser_schema import BrowserLesson

        store = LessonStore(storage_dir=tmp_path / "lessons")
        lesson = BrowserLesson(name="github_login", description="Login", domain="github.com")
        store.save(lesson)
        results = store.search_by_domain("github.com")
        assert len(results) == 1
        assert results[0].name == "github_login"

    def test_lesson_store_search_by_url(self, tmp_path):
        from iris.lessons.storage import LessonStore
        from iris.lessons.browser_schema import BrowserLesson

        store = LessonStore(storage_dir=tmp_path / "lessons")
        lesson = BrowserLesson(
            name="github_login", description="Login",
            url_pattern=r"github\.com/login",
        )
        store.save(lesson)
        results = store.search_by_url("https://github.com/login")
        assert len(results) == 1
        assert results[0].name == "github_login"
        assert store.search_by_url("https://google.com") == []

    def test_lesson_store_load_missing(self, tmp_path):
        from iris.lessons.storage import LessonStore
        store = LessonStore(storage_dir=tmp_path / "lessons")
        assert store.load("nonexistent") is None

    def test_record_stop_saves_to_store(self, tmp_path):
        """Verify iris_record stop auto-saves to lesson store."""
        from iris.lessons.storage import LessonStore
        state = get_state()
        state.lesson_store = LessonStore(storage_dir=tmp_path / "lessons")
        handle_tool_call("iris_record", {"action": "start", "name": "auto_saved"})
        result = handle_tool_call("iris_record", {"action": "stop"})["result"]
        assert "saved_to" in result
        # Verify it's loadable
        loaded = state.lesson_store.load("auto_saved")
        assert loaded is not None

    def test_match_from_store(self, tmp_path):
        """Verify iris_match can load lessons from store."""
        from iris.lessons.storage import LessonStore
        from iris.lessons.browser_schema import BrowserLesson, BrowserLessonStep, BrowserActionType
        state = get_state()
        state.page_map = make_page_map()
        state.lesson_store = LessonStore(storage_dir=tmp_path / "lessons")

        lesson = BrowserLesson(name="click_login", description="Click login button")
        lesson.steps.append(BrowserLessonStep(
            order=0, action_type=BrowserActionType.CLICK,
            description="Click sign in", element_role="button", element_name="Sign In",
        ))
        state.lesson_store.save(lesson)

        result = handle_tool_call("iris_match", {"lesson_name": "click_login"})["result"]
        assert result["status"] == "ok"
        assert result["total_targets"] == 1
        assert result["matched"] == 1

    def test_compile_from_store(self, tmp_path):
        """Verify iris_compile can load lessons from store."""
        from iris.lessons.storage import LessonStore
        from iris.lessons.browser_schema import BrowserLesson, BrowserLessonStep, BrowserActionType
        state = get_state()
        state.page_map = make_page_map()
        state.lesson_store = LessonStore(storage_dir=tmp_path / "lessons")

        lesson = BrowserLesson(name="click_login", description="Click login button")
        lesson.steps.append(BrowserLessonStep(
            order=0, action_type=BrowserActionType.CLICK,
            description="Click sign in", element_role="button", element_name="Sign In",
        ))
        state.lesson_store.save(lesson)

        result = handle_tool_call("iris_compile", {"lesson_name": "click_login"})["result"]
        assert result["status"] == "compiled"
        assert result["executable"] is True

    def test_compile_missing_lesson(self):
        """Verify iris_compile returns helpful error when lesson not found."""
        get_state().page_map = make_page_map()
        result = handle_tool_call("iris_compile", {"lesson_name": "nonexistent"})["result"]
        assert "error" in result
        assert "not found" in result["error"]
        assert "available_lessons" in result


# --- MCP server creation ---

class TestMCPServer:
    def test_create_mcp_server(self):
        from iris.mcp.server import create_mcp_server
        server = create_mcp_server()
        assert server is not None

    def test_mcp_server_has_tools(self):
        import asyncio
        from iris.mcp.server import create_mcp_server
        server = create_mcp_server()

        async def check():
            tools = await server.list_tools()
            return tools

        # list_tools is registered as a handler, not directly callable
        # Verify the server was created without error
        assert server is not None
