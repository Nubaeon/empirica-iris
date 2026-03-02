"""Tests for lesson recording — browser_schema and recorder."""

import pytest

from iris.lessons.browser_schema import (
    ACTION_PHASE_MAP,
    BrowserActionType,
    BrowserLesson,
    BrowserLessonStep,
    BrowserPhase,
)
from iris.lessons.recorder import (
    COMPUTER_ACTION_MAP,
    NON_RECORDABLE_ACTIONS,
    TOOL_ACTION_MAP,
    RecordingSession,
)
from iris.mapper.page_map import Bounds, MappedElement, PageMap, Viewport


# --- Fixtures ---

def make_page_map():
    """Create a test PageMap for recorder enrichment tests."""
    return PageMap(
        url="https://example.com/form",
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
                name="Submit",
                bounds=Bounds(x=200, y=200, width=150, height=45),
                css_selector="button.submit",
            ),
        ],
    )


# --- BrowserActionType ---

class TestBrowserActionType:
    def test_action_types_exist(self):
        assert BrowserActionType.CLICK.value == "click"
        assert BrowserActionType.TYPE.value == "type"
        assert BrowserActionType.FORM_INPUT.value == "form_input"
        assert BrowserActionType.NAVIGATE.value == "navigate"
        assert BrowserActionType.SCROLL.value == "scroll"
        assert BrowserActionType.KEY.value == "key"
        assert BrowserActionType.WAIT.value == "wait"
        assert BrowserActionType.SCREENSHOT.value == "screenshot"

    def test_action_phase_map_complete(self):
        for action_type in BrowserActionType:
            assert action_type in ACTION_PHASE_MAP

    def test_praxic_actions(self):
        praxic = [BrowserActionType.CLICK, BrowserActionType.TYPE,
                  BrowserActionType.FORM_INPUT, BrowserActionType.NAVIGATE,
                  BrowserActionType.SCROLL, BrowserActionType.KEY]
        for a in praxic:
            assert ACTION_PHASE_MAP[a] == BrowserPhase.PRAXIC

    def test_noetic_actions(self):
        noetic = [BrowserActionType.WAIT, BrowserActionType.SCREENSHOT]
        for a in noetic:
            assert ACTION_PHASE_MAP[a] == BrowserPhase.NOETIC


# --- BrowserLessonStep ---

class TestBrowserLessonStep:
    def test_basic_step(self):
        step = BrowserLessonStep(
            order=0,
            action_type=BrowserActionType.CLICK,
            description="Click submit",
        )
        assert step.order == 0
        assert step.phase == BrowserPhase.PRAXIC
        assert not step.is_targeted

    def test_targeted_step_css(self):
        step = BrowserLessonStep(
            order=0,
            action_type=BrowserActionType.CLICK,
            css_selector="button.submit",
        )
        assert step.is_targeted

    def test_targeted_step_role(self):
        step = BrowserLessonStep(
            order=0,
            action_type=BrowserActionType.CLICK,
            element_role="button",
        )
        assert step.is_targeted

    def test_targeted_step_name(self):
        step = BrowserLessonStep(
            order=0,
            action_type=BrowserActionType.CLICK,
            element_name="Submit",
        )
        assert step.is_targeted

    def test_targeted_step_ref_id(self):
        step = BrowserLessonStep(
            order=0,
            action_type=BrowserActionType.CLICK,
            element_ref_id="ref_1",
        )
        assert step.is_targeted

    def test_to_compiler_dict(self):
        step = BrowserLessonStep(
            order=0,
            action_type=BrowserActionType.TYPE,
            description="Type email",
            element_role="textbox",
            element_name="Email",
            css_selector="input#email",
            action_value="user@test.com",
            element_x=350.0,
            element_y=120.0,
        )
        d = step.to_compiler_dict()
        assert d["action"] == "type"
        assert d["role"] == "textbox"
        assert d["name"] == "Email"
        assert d["css_selector"] == "input#email"
        assert d["value"] == "user@test.com"
        assert d["x"] == 350.0
        assert d["y"] == 120.0

    def test_to_dict_roundtrip(self):
        step = BrowserLessonStep(
            order=3,
            action_type=BrowserActionType.NAVIGATE,
            description="Go to login",
            url="https://example.com/login",
            critical=True,
            expected_outcome="Login page loads",
            timeout_ms=5000,
        )
        d = step.to_dict()
        restored = BrowserLessonStep.from_dict(d)
        assert restored.order == 3
        assert restored.action_type == BrowserActionType.NAVIGATE
        assert restored.url == "https://example.com/login"
        assert restored.critical is True
        assert restored.expected_outcome == "Login page loads"
        assert restored.timeout_ms == 5000

    def test_from_dict_defaults(self):
        d = {"order": 0, "action_type": "click"}
        step = BrowserLessonStep.from_dict(d)
        assert step.description == ""
        assert step.css_selector == ""
        assert step.critical is False
        assert step.wait_seconds == 1.0
        assert step.timeout_ms == 10000

    def test_navigate_step_phase(self):
        step = BrowserLessonStep(order=0, action_type=BrowserActionType.NAVIGATE)
        assert step.phase == BrowserPhase.PRAXIC

    def test_screenshot_step_phase(self):
        step = BrowserLessonStep(order=0, action_type=BrowserActionType.SCREENSHOT)
        assert step.phase == BrowserPhase.NOETIC


# --- BrowserLesson ---

class TestBrowserLesson:
    def test_empty_lesson(self):
        lesson = BrowserLesson(name="test")
        assert lesson.step_count == 0
        assert lesson.praxic_steps == []
        assert lesson.noetic_steps == []

    def test_lesson_with_steps(self):
        steps = [
            BrowserLessonStep(order=0, action_type=BrowserActionType.CLICK),
            BrowserLessonStep(order=1, action_type=BrowserActionType.TYPE),
            BrowserLessonStep(order=2, action_type=BrowserActionType.SCREENSHOT),
        ]
        lesson = BrowserLesson(name="login", steps=steps, domain="example.com")
        assert lesson.step_count == 3
        assert len(lesson.praxic_steps) == 2
        assert len(lesson.noetic_steps) == 1

    def test_to_compiler_steps(self):
        steps = [
            BrowserLessonStep(order=0, action_type=BrowserActionType.CLICK,
                              element_role="button", element_name="OK"),
        ]
        lesson = BrowserLesson(name="test", steps=steps)
        compiler_steps = lesson.to_compiler_steps()
        assert len(compiler_steps) == 1
        assert compiler_steps[0]["action"] == "click"
        assert compiler_steps[0]["role"] == "button"

    def test_to_dict_roundtrip(self):
        steps = [
            BrowserLessonStep(order=0, action_type=BrowserActionType.CLICK,
                              element_role="button", element_name="Submit"),
            BrowserLessonStep(order=1, action_type=BrowserActionType.TYPE,
                              action_value="hello"),
        ]
        lesson = BrowserLesson(
            name="form_fill",
            description="Fill a form",
            domain="example.com",
            url_pattern="https://example.com/form",
            steps=steps,
            tags=["form", "test"],
            replay_count=5,
            success_rate=0.8,
            confidence=0.7,
        )
        d = lesson.to_dict()
        restored = BrowserLesson.from_dict(d)
        assert restored.name == "form_fill"
        assert restored.domain == "example.com"
        assert restored.step_count == 2
        assert restored.tags == ["form", "test"]
        assert restored.replay_count == 5
        assert restored.success_rate == 0.8
        assert restored.confidence == 0.7
        assert restored.steps[0].element_role == "button"
        assert restored.steps[1].action_value == "hello"

    def test_summary(self):
        steps = [
            BrowserLessonStep(order=0, action_type=BrowserActionType.CLICK),
            BrowserLessonStep(order=1, action_type=BrowserActionType.SCREENSHOT),
        ]
        lesson = BrowserLesson(
            name="test_lesson",
            domain="example.com",
            steps=steps,
            replay_count=3,
            success_rate=0.95,
            confidence=0.8,
        )
        s = lesson.summary()
        assert s["name"] == "test_lesson"
        assert s["domain"] == "example.com"
        assert s["step_count"] == 2
        assert s["praxic_steps"] == 1
        assert s["noetic_steps"] == 1
        assert s["replay_count"] == 3
        assert s["success_rate"] == 0.95
        assert s["confidence"] == 0.8

    def test_from_dict_defaults(self):
        d = {"name": "minimal", "steps": []}
        lesson = BrowserLesson.from_dict(d)
        assert lesson.description == ""
        assert lesson.domain == ""
        assert lesson.tags == []
        assert lesson.replay_count == 0
        assert lesson.confidence == 0.5


# --- RecordingSession ---

class TestRecordingSession:
    def test_start_session(self):
        session = RecordingSession(name="test_recording")
        assert session.is_recording
        assert session.step_count == 0
        assert session.name == "test_recording"

    def test_record_click(self):
        session = RecordingSession()
        step = session.record_action(
            "mcp__claude-in-chrome__computer",
            {"action": "left_click", "coordinate": [350, 120], "tabId": 1},
        )
        assert step is not None
        assert step.action_type == BrowserActionType.CLICK
        assert step.element_x == 350
        assert step.element_y == 120
        assert session.step_count == 1

    def test_record_type(self):
        session = RecordingSession()
        step = session.record_action(
            "mcp__claude-in-chrome__computer",
            {"action": "type", "text": "hello@test.com", "tabId": 1},
        )
        assert step is not None
        assert step.action_type == BrowserActionType.TYPE
        assert step.action_value == "hello@test.com"

    def test_record_key(self):
        session = RecordingSession()
        step = session.record_action(
            "mcp__claude-in-chrome__computer",
            {"action": "key", "text": "Enter", "tabId": 1},
        )
        assert step is not None
        assert step.action_type == BrowserActionType.KEY
        assert step.key == "Enter"

    def test_record_scroll(self):
        session = RecordingSession()
        step = session.record_action(
            "mcp__claude-in-chrome__computer",
            {"action": "scroll", "coordinate": [500, 400], "scroll_direction": "down", "tabId": 1},
        )
        assert step is not None
        assert step.action_type == BrowserActionType.SCROLL
        assert step.scroll_direction == "down"

    def test_skip_screenshot(self):
        session = RecordingSession()
        step = session.record_action(
            "mcp__claude-in-chrome__computer",
            {"action": "screenshot", "tabId": 1},
        )
        assert step is None
        assert session.step_count == 0

    def test_skip_zoom(self):
        session = RecordingSession()
        step = session.record_action(
            "mcp__claude-in-chrome__computer",
            {"action": "zoom", "region": [0, 0, 100, 100], "tabId": 1},
        )
        assert step is None

    def test_skip_wait(self):
        session = RecordingSession()
        step = session.record_action(
            "mcp__claude-in-chrome__computer",
            {"action": "wait", "duration": 2, "tabId": 1},
        )
        assert step is None

    def test_skip_hover(self):
        session = RecordingSession()
        step = session.record_action(
            "mcp__claude-in-chrome__computer",
            {"action": "hover", "coordinate": [100, 100], "tabId": 1},
        )
        assert step is None

    def test_record_form_input(self):
        session = RecordingSession()
        step = session.record_action(
            "mcp__claude-in-chrome__form_input",
            {"ref": "ref_1", "value": "test@test.com", "tabId": 1},
        )
        assert step is not None
        assert step.action_type == BrowserActionType.FORM_INPUT
        assert step.element_ref_id == "ref_1"
        assert step.action_value == "test@test.com"

    def test_record_navigate(self):
        session = RecordingSession()
        step = session.record_action(
            "mcp__claude-in-chrome__navigate",
            {"url": "https://example.com/login", "tabId": 1},
        )
        assert step is not None
        assert step.action_type == BrowserActionType.NAVIGATE
        assert step.url == "https://example.com/login"

    def test_record_javascript(self):
        session = RecordingSession()
        step = session.record_action(
            "mcp__claude-in-chrome__javascript_tool",
            {"action": "javascript_exec", "text": "document.title", "tabId": 1},
        )
        assert step is not None
        assert step.action_value == "document.title"

    def test_record_unknown_tool(self):
        session = RecordingSession()
        step = session.record_action(
            "mcp__claude-in-chrome__read_page",
            {"tabId": 1},
        )
        assert step is None
        assert session.step_count == 0

    def test_stop_recording(self):
        session = RecordingSession()
        session.record_action(
            "mcp__claude-in-chrome__computer",
            {"action": "left_click", "coordinate": [100, 100], "tabId": 1},
        )
        session.is_recording = False
        step = session.record_action(
            "mcp__claude-in-chrome__computer",
            {"action": "left_click", "coordinate": [200, 200], "tabId": 1},
        )
        assert step is None
        assert session.step_count == 1

    def test_enrich_from_page_map(self):
        pm = make_page_map()
        session = RecordingSession(page_map=pm)
        # Click at center of the Submit button (275, 222.5)
        step = session.record_action(
            "mcp__claude-in-chrome__computer",
            {"action": "left_click", "coordinate": [275, 222], "tabId": 1},
        )
        assert step is not None
        assert step.element_ref_id == "ref_2"
        assert step.element_role == "button"
        assert step.element_name == "Submit"
        assert step.css_selector == "button.submit"

    def test_enrich_form_input_from_page_map(self):
        pm = make_page_map()
        session = RecordingSession(page_map=pm)
        step = session.record_action(
            "mcp__claude-in-chrome__form_input",
            {"ref": "ref_1", "value": "test@test.com", "tabId": 1},
        )
        assert step is not None
        assert step.element_role == "textbox"
        assert step.element_name == "Email"

    def test_finalize(self):
        session = RecordingSession(
            name="login_flow",
            description="Test login",
            url="https://example.com/login",
        )
        session.record_action(
            "mcp__claude-in-chrome__computer",
            {"action": "left_click", "coordinate": [100, 100], "tabId": 1},
        )
        session.record_action(
            "mcp__claude-in-chrome__computer",
            {"action": "type", "text": "user@test.com", "tabId": 1},
        )

        lesson = session.finalize()
        assert isinstance(lesson, BrowserLesson)
        assert lesson.name == "login_flow"
        assert lesson.description == "Test login"
        assert lesson.domain == "example.com"
        assert lesson.step_count == 2
        assert not session.is_recording

    def test_finalize_auto_domain(self):
        session = RecordingSession(url="https://github.com/user/repo")
        lesson = session.finalize()
        assert lesson.domain == "github.com"

    def test_finalize_override_name(self):
        session = RecordingSession(name="original")
        lesson = session.finalize(name="override", description="new desc")
        assert lesson.name == "override"
        assert lesson.description == "new desc"

    def test_finalize_auto_name(self):
        session = RecordingSession()
        lesson = session.finalize()
        assert lesson.name.startswith("Recording ")

    def test_duration(self):
        session = RecordingSession()
        assert session.duration_seconds >= 0

    def test_step_ordering(self):
        session = RecordingSession()
        session.record_action(
            "mcp__claude-in-chrome__computer",
            {"action": "left_click", "coordinate": [100, 100], "tabId": 1},
        )
        session.record_action(
            "mcp__claude-in-chrome__computer",
            {"action": "type", "text": "hello", "tabId": 1},
        )
        session.record_action(
            "mcp__claude-in-chrome__computer",
            {"action": "key", "text": "Enter", "tabId": 1},
        )
        assert session.steps[0].order == 0
        assert session.steps[1].order == 1
        assert session.steps[2].order == 2


# --- Constant maps ---

class TestMaps:
    def test_computer_action_map_coverage(self):
        """All non-noetic computer actions should be mapped."""
        expected = {"left_click", "right_click", "double_click", "triple_click",
                    "type", "key", "scroll", "left_click_drag", "scroll_to",
                    "wait", "screenshot", "zoom"}
        assert expected.issubset(set(COMPUTER_ACTION_MAP.keys()))

    def test_non_recordable_actions(self):
        assert "screenshot" in NON_RECORDABLE_ACTIONS
        assert "zoom" in NON_RECORDABLE_ACTIONS
        assert "wait" in NON_RECORDABLE_ACTIONS
        assert "hover" in NON_RECORDABLE_ACTIONS
        assert "left_click" not in NON_RECORDABLE_ACTIONS

    def test_tool_action_map(self):
        assert TOOL_ACTION_MAP["mcp__claude-in-chrome__form_input"] == BrowserActionType.FORM_INPUT
        assert TOOL_ACTION_MAP["mcp__claude-in-chrome__navigate"] == BrowserActionType.NAVIGATE
