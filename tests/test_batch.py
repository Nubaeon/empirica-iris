"""Tests for batch execution — matcher, compiler, executor."""

import pytest

from iris.mapper.page_map import Bounds, MappedElement, PageMap, Viewport
from iris.batch.matcher import match_element, match_coverage, MatchResult
from iris.batch.compiler import (
    ActionType,
    BatchPlan,
    BatchStep,
    StepStatus,
    compile_batch,
    CHECKPOINT_INTERVAL,
)
from iris.batch.executor import (
    ExecutionStatus,
    prepare_execution,
    record_result,
    finalize_execution,
)


# --- Fixtures ---

def make_page_map():
    """Create a test PageMap resembling a login form."""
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
                role="textbox",
                name="Password",
                bounds=Bounds(x=200, y=160, width=300, height=40),
                css_selector="input#password",
            ),
            MappedElement(
                ref_id="ref_3",
                role="button",
                name="Sign In",
                bounds=Bounds(x=200, y=230, width=150, height=45),
                css_selector="button.login-btn",
            ),
            MappedElement(
                ref_id="ref_4",
                role="link",
                name="Forgot Password?",
                bounds=Bounds(x=200, y=290, width=140, height=20),
            ),
            MappedElement(
                ref_id="ref_5",
                role="checkbox",
                name="Remember me",
                bounds=Bounds(x=200, y=320, width=20, height=20),
            ),
        ],
    )


def make_login_lesson():
    """Create lesson steps for a login flow."""
    return [
        {
            "action": "click",
            "description": "Click email field",
            "role": "textbox",
            "name": "Email",
        },
        {
            "action": "type",
            "description": "Type email address",
            "value": "user@example.com",
            "role": "textbox",
            "name": "Email",
        },
        {
            "action": "click",
            "description": "Click password field",
            "role": "textbox",
            "name": "Password",
        },
        {
            "action": "type",
            "description": "Type password",
            "value": "s3cret",
            "role": "textbox",
            "name": "Password",
        },
        {
            "action": "click",
            "description": "Click sign in button",
            "role": "button",
            "name": "Sign In",
        },
    ]


# --- Matcher ---

class TestMatcher:
    def test_match_by_ref_id(self):
        pm = make_page_map()
        result = match_element(pm, ref_id="ref_1")
        assert result.matched
        assert result.confidence == 1.0
        assert result.strategy == "ref_id"
        assert result.element.name == "Email"

    def test_match_by_css_selector(self):
        pm = make_page_map()
        result = match_element(pm, css_selector="input#email")
        assert result.matched
        assert result.confidence == 0.95
        assert result.strategy == "css_selector"

    def test_match_by_role_and_name(self):
        pm = make_page_map()
        result = match_element(pm, role="button", name="Sign In")
        assert result.matched
        assert result.confidence > 0.5
        assert result.strategy == "role_name"
        assert result.element.name == "Sign In"

    def test_match_fuzzy_name(self):
        pm = make_page_map()
        result = match_element(pm, name="sign in")  # Case insensitive
        assert result.matched
        assert result.element.name == "Sign In"

    def test_match_by_role_only(self):
        pm = make_page_map()
        result = match_element(pm, role="checkbox")
        assert result.matched
        assert result.confidence < 0.5  # Low confidence without name
        assert result.strategy == "role_only"

    def test_match_by_proximity(self):
        pm = make_page_map()
        result = match_element(pm, role="textbox", expected_x=350, expected_y=180)
        assert result.matched
        assert result.element.name == "Password"  # Nearest textbox
        assert result.strategy == "role_proximity"

    def test_no_match_no_criteria(self):
        pm = make_page_map()
        result = match_element(pm)  # No criteria at all
        assert not result.matched
        assert result.confidence == 0.0

    def test_low_confidence_match_on_role_mismatch(self):
        pm = make_page_map()
        # Role "slider" doesn't exist, but name "Volume" has no fuzzy match
        # Matcher falls through to name_fuzzy which also finds nothing
        result = match_element(pm, role="slider", name="Volume")
        # The name "Volume" doesn't fuzzy-match any element names
        assert result.confidence < 0.5

    def test_match_coverage(self):
        pm = make_page_map()
        targets = [
            {"role": "textbox", "name": "Email"},
            {"role": "button", "name": "Sign In"},
        ]
        coverage, results = match_coverage(pm, targets)
        assert coverage == 1.0
        assert len(results) == 2
        assert results[0].matched
        assert results[1].matched
        assert results[0].high_confidence
        assert results[1].high_confidence

    def test_match_coverage_empty(self):
        pm = make_page_map()
        coverage, results = match_coverage(pm, [])
        assert coverage == 0.0
        assert len(results) == 0


# --- Compiler ---

class TestCompiler:
    def test_compile_login_lesson(self):
        pm = make_page_map()
        steps = make_login_lesson()
        plan = compile_batch(steps, pm, lesson_name="login")

        assert plan.source_lesson == "login"
        assert plan.total_steps == 5
        assert plan.matched_steps == 5
        assert plan.unmatched_steps == 0
        assert plan.coverage == 1.0
        assert plan.executable

    def test_compile_sets_coordinates(self):
        pm = make_page_map()
        steps = make_login_lesson()
        plan = compile_batch(steps, pm)

        # First step clicks email field — center of (200, 100, 300, 40)
        click_step = plan.steps[0]
        assert click_step.target_x == pytest.approx(350.0)
        assert click_step.target_y == pytest.approx(120.0)

    def test_compile_with_low_confidence_steps(self):
        pm = make_page_map()
        # "Does Not Exist" as a button will fall back to role_only with low confidence
        steps = [
            {"action": "click", "role": "button", "name": "Sign In"},
            {"action": "click", "role": "button", "name": "Does Not Exist"},
        ]
        plan = compile_batch(steps, pm)
        assert plan.total_steps == 2
        # Both match (role_only fallback for the second), but with different confidence
        assert plan.steps[0].match_confidence > 0.7  # Good match
        assert plan.steps[1].match_confidence <= 0.5  # Low confidence fallback
        assert plan.min_confidence <= 0.5

    def test_compile_navigate_step(self):
        pm = make_page_map()
        steps = [{"action": "navigate", "url": "https://example.com"}]
        plan = compile_batch(steps, pm)
        assert plan.matched_steps == 1
        assert plan.steps[0].action == ActionType.NAVIGATE
        assert plan.steps[0].match_strategy == "no_target"

    def test_compile_wait_step(self):
        pm = make_page_map()
        steps = [{"action": "wait", "wait_seconds": 2.0}]
        plan = compile_batch(steps, pm)
        assert plan.matched_steps == 1
        assert plan.steps[0].wait_seconds == 2.0

    def test_checkpoint_insertion(self):
        pm = make_page_map()
        # Create 7 click steps to test checkpoint at step 5
        steps = [
            {"action": "click", "role": "button", "name": "Sign In"}
            for _ in range(7)
        ]
        plan = compile_batch(steps, pm, checkpoint_interval=5)
        checkpoint_steps = [s for s in plan.steps if s.is_checkpoint]
        assert len(checkpoint_steps) == 1
        assert checkpoint_steps[0].index == 5

    def test_plan_summary(self):
        pm = make_page_map()
        steps = make_login_lesson()
        plan = compile_batch(steps, pm, lesson_name="login_flow")
        summary = plan.summary()
        assert summary["source_lesson"] == "login_flow"
        assert summary["total_steps"] == 5
        assert summary["executable"] is True


# --- Executor ---

class TestExecutor:
    def test_prepare_execution(self):
        pm = make_page_map()
        steps = make_login_lesson()
        plan = compile_batch(steps, pm)
        calls = prepare_execution(plan)

        assert len(calls) == 5
        # First call should be a click
        assert calls[0]["tool"] == "mcp__claude-in-chrome__computer"
        assert calls[0]["input"]["action"] == "left_click"
        assert "coordinate" in calls[0]["input"]

    def test_prepare_empty_plan(self):
        plan = BatchPlan(total_steps=0)
        calls = prepare_execution(plan)
        assert len(calls) == 0

    def test_prepare_non_executable_plan(self):
        plan = BatchPlan(total_steps=10, matched_steps=2, min_confidence=0.3)
        calls = prepare_execution(plan)
        assert len(calls) == 0

    def test_record_success(self):
        pm = make_page_map()
        steps = make_login_lesson()
        plan = compile_batch(steps, pm)

        result = record_result(plan, 0, success=True, duration_ms=50)
        assert result.success
        assert plan.steps[0].status == StepStatus.EXECUTED

    def test_record_failure(self):
        pm = make_page_map()
        steps = make_login_lesson()
        plan = compile_batch(steps, pm)

        result = record_result(plan, 0, success=False, error="Element not found")
        assert not result.success
        assert plan.steps[0].status == StepStatus.FAILED

    def test_finalize_success(self):
        pm = make_page_map()
        steps = make_login_lesson()
        plan = compile_batch(steps, pm)

        results = []
        for i in range(5):
            results.append(record_result(plan, i, success=True, duration_ms=50))

        batch_result = finalize_execution(plan, results, execution_time_ms=250)
        assert batch_result.status == ExecutionStatus.SUCCESS
        assert batch_result.executed_steps == 5
        assert batch_result.failed_steps == 0
        assert batch_result.success_rate == 1.0

    def test_finalize_partial(self):
        pm = make_page_map()
        steps = make_login_lesson()
        plan = compile_batch(steps, pm)

        results = [
            record_result(plan, 0, success=True),
            record_result(plan, 1, success=True),
            record_result(plan, 2, success=False, error="Timeout"),
            record_result(plan, 3, success=True),
            record_result(plan, 4, success=True),
        ]

        batch_result = finalize_execution(plan, results)
        assert batch_result.status == ExecutionStatus.PARTIAL
        assert batch_result.failed_steps == 1
        assert batch_result.success_rate == 0.8

    def test_finalize_stale(self):
        pm = make_page_map()
        steps = make_login_lesson()
        plan = compile_batch(steps, pm)

        results = [record_result(plan, 0, success=True)]
        batch_result = finalize_execution(
            plan, results, staleness_detected=True, aborted_at_step=1
        )
        assert batch_result.status == ExecutionStatus.STALE

    def test_finalize_aborted(self):
        pm = make_page_map()
        steps = make_login_lesson()
        plan = compile_batch(steps, pm)

        results = [record_result(plan, 0, success=True)]
        batch_result = finalize_execution(plan, results, aborted_at_step=1)
        assert batch_result.status == ExecutionStatus.ABORTED
        assert batch_result.aborted_at_step == 1

    def test_batch_result_summary(self):
        pm = make_page_map()
        steps = make_login_lesson()
        plan = compile_batch(steps, pm)

        results = [record_result(plan, i, success=True) for i in range(5)]
        batch_result = finalize_execution(plan, results, execution_time_ms=500)
        summary = batch_result.summary()

        assert summary["status"] == "success"
        assert summary["executed"] == 5
        assert summary["success_rate"] == 1.0

    def test_tool_call_format_click(self):
        step = BatchStep(
            index=0,
            action=ActionType.CLICK,
            target_x=350.0,
            target_y=120.0,
            status=StepStatus.MATCHED,
        )
        call = step.to_tool_call()
        assert call["tool"] == "mcp__claude-in-chrome__computer"
        assert call["input"]["action"] == "left_click"
        assert call["input"]["coordinate"] == [350.0, 120.0]

    def test_tool_call_format_type(self):
        step = BatchStep(
            index=1,
            action=ActionType.TYPE,
            value="hello@world.com",
            status=StepStatus.MATCHED,
        )
        call = step.to_tool_call()
        assert call["input"]["action"] == "type"
        assert call["input"]["text"] == "hello@world.com"

    def test_tool_call_format_form_input(self):
        step = BatchStep(
            index=2,
            action=ActionType.FORM_INPUT,
            ref_id="ref_1",
            value="test@test.com",
            status=StepStatus.MATCHED,
        )
        call = step.to_tool_call()
        assert call["tool"] == "mcp__claude-in-chrome__form_input"
        assert call["input"]["ref"] == "ref_1"
        assert call["input"]["value"] == "test@test.com"

    def test_tool_call_format_navigate(self):
        step = BatchStep(
            index=3,
            action=ActionType.NAVIGATE,
            url="https://example.com",
            status=StepStatus.MATCHED,
        )
        call = step.to_tool_call()
        assert call["tool"] == "mcp__claude-in-chrome__navigate"
        assert call["input"]["url"] == "https://example.com"
