"""Batch executor — run compiled BatchPlans against the browser.

Execution flow:
  1. Pre-execution staleness check
  2. Execute matched steps sequentially
  3. Pause at checkpoints for staleness re-verification
  4. On failure: mark step, optionally continue or abort
  5. Post-execution verification screenshot

The executor produces tool call dicts but does NOT directly invoke MCP tools.
The calling code (MCP server or skill) is responsible for dispatching tool calls.
This keeps the executor testable without browser dependencies.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from iris.batch.compiler import BatchPlan, StepStatus


class ExecutionStatus(Enum):
    """Overall execution outcome."""

    SUCCESS = "success"
    PARTIAL = "partial"  # Some steps failed but continued
    ABORTED = "aborted"  # Halted due to staleness or critical failure
    STALE = "stale"  # Page changed during execution
    NOT_EXECUTABLE = "not_executable"  # Plan doesn't meet execution threshold


@dataclass
class StepResult:
    """Result of executing a single batch step."""

    step_index: int
    tool_call: dict
    success: bool = True
    error: str = ""
    duration_ms: float = 0.0


@dataclass
class BatchResult:
    """Result of batch plan execution."""

    plan: BatchPlan
    status: ExecutionStatus
    step_results: list[StepResult] = field(default_factory=list)
    total_steps: int = 0
    executed_steps: int = 0
    failed_steps: int = 0
    skipped_steps: int = 0
    execution_time_ms: float = 0.0
    aborted_at_step: int | None = None
    staleness_detected: bool = False

    @property
    def success_rate(self) -> float:
        if self.executed_steps == 0:
            return 0.0
        return (self.executed_steps - self.failed_steps) / self.executed_steps

    def summary(self) -> dict:
        return {
            "status": self.status.value,
            "total": self.total_steps,
            "executed": self.executed_steps,
            "failed": self.failed_steps,
            "skipped": self.skipped_steps,
            "success_rate": round(self.success_rate, 2),
            "execution_time_ms": round(self.execution_time_ms, 1),
            "staleness_detected": self.staleness_detected,
        }


def prepare_execution(plan: BatchPlan) -> list[dict]:
    """Convert a BatchPlan into a sequence of tool calls ready for dispatch.

    Returns a list of dicts, each representing an MCP tool call:
    {
        "tool": "mcp__claude-in-chrome__...",
        "input": {...},
        "step_index": int,
        "is_checkpoint": bool,
        "description": str,
    }

    The caller is responsible for:
    - Dispatching each tool call to the MCP server
    - Running staleness checks at checkpoints
    - Collecting results and feeding back to record_result()
    """
    if not plan.executable:
        return []

    calls = []
    for step in plan.steps:
        if step.status != StepStatus.MATCHED:
            continue

        call = step.to_tool_call()
        if call:
            call["step_index"] = step.index
            call["is_checkpoint"] = step.is_checkpoint
            call["description"] = step.description
            calls.append(call)

    return calls


def record_result(
    plan: BatchPlan,
    step_index: int,
    success: bool,
    error: str = "",
    duration_ms: float = 0.0,
) -> StepResult:
    """Record the result of executing a step.

    Updates the step's status in the plan and returns a StepResult.
    """
    step = plan.steps[step_index]
    if success:
        step.status = StepStatus.EXECUTED
    else:
        step.status = StepStatus.FAILED
        step.error = error

    return StepResult(
        step_index=step_index,
        tool_call=step.to_tool_call(),
        success=success,
        error=error,
        duration_ms=duration_ms,
    )


def finalize_execution(
    plan: BatchPlan,
    step_results: list[StepResult],
    *,
    staleness_detected: bool = False,
    aborted_at_step: int | None = None,
    execution_time_ms: float = 0.0,
) -> BatchResult:
    """Finalize batch execution and produce a BatchResult.

    Call this after all steps have been dispatched (or execution was aborted).
    """
    executed = sum(1 for r in step_results if r.success or not r.success)
    failed = sum(1 for r in step_results if not r.success)
    skipped = sum(
        1 for s in plan.steps
        if s.status in (StepStatus.PENDING, StepStatus.UNMATCHED, StepStatus.SKIPPED)
    )

    if staleness_detected:
        status = ExecutionStatus.STALE
    elif aborted_at_step is not None:
        status = ExecutionStatus.ABORTED
    elif failed > 0:
        status = ExecutionStatus.PARTIAL
    else:
        status = ExecutionStatus.SUCCESS

    return BatchResult(
        plan=plan,
        status=status,
        step_results=step_results,
        total_steps=plan.total_steps,
        executed_steps=executed,
        failed_steps=failed,
        skipped_steps=skipped,
        execution_time_ms=execution_time_ms,
        aborted_at_step=aborted_at_step,
        staleness_detected=staleness_detected,
    )
