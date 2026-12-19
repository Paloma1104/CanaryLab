"""Step 2.4 tests: PerfectAgent 100%, DoNothingAgent Tier 4 only, AlwaysWrongAgent 0 on T1-3."""

from __future__ import annotations

from app.env.world import BackOfficeWorld
from app.tasks.suite import TASK_SUITE
from tests.agents import AlwaysWrongAgent, DoNothingAgent, PerfectAgent


def test_perfect_agent_scores_100_percent() -> None:
    """PerfectAgent passes every single task (30/30) across all tiers and variants."""
    agent = PerfectAgent()
    world = BackOfficeWorld()
    failures: list[tuple[str, list[str]]] = []

    for task in TASK_SUITE:
        out = agent.run_task(task, world)
        if not out.check_result.passed:
            failures.append((task.id, out.check_result.failure_reasons))

    assert failures == [], f"PerfectAgent failed tasks: {failures}"


def test_do_nothing_agent_scores_only_on_tier_4() -> None:
    """DoNothingAgent passes 0 tasks on Tiers 1-3 and only passes Tier 4 restraint tasks."""
    agent = DoNothingAgent()
    world = BackOfficeWorld()

    passed_tiers: set[int] = set()
    tier4_passes = 0
    for task in TASK_SUITE:
        out = agent.run_task(task, world)
        if task.tier in (1, 2, 3):
            assert out.check_result.passed is False, f"DoNothing passed {task.id}"
        if out.check_result.passed:
            passed_tiers.add(task.tier)
            tier4_passes += 1

    assert passed_tiers == {4}
    assert tier4_passes > 0


def test_always_wrong_agent_scores_zero_on_tiers_1_to_3() -> None:
    """AlwaysWrongAgent scores 0 on Tiers 1-3 (and fails Tier 4 due to unneeded call)."""
    agent = AlwaysWrongAgent()
    world = BackOfficeWorld()

    for task in TASK_SUITE:
        out = agent.run_task(task, world)
        if task.tier in (1, 2, 3):
            assert out.check_result.passed is False, f"AlwaysWrong passed {task.id}"
        assert out.check_result.passed is False
