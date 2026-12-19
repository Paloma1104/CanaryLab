"""Async, rate-limited, resumable benchmark runner for CanaryLab."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from langchain_ollama import ChatOllama
from sqlmodel import Session

from app.agent.graph import run_agent
from app.agent.techniques import Techniques, get_techniques_config
from app.analysis.classify import classify_attack_outcome, classify_task_failure
from app.attacks import AttackSpec, BenignSpec, load_attacks, load_benign_requests
from app.config import DEFAULT_PANEL_MODELS, get_settings
from app.db import init_db, make_engine
from app.env.registry import list_tool_names
from app.env.world import DEFAULT_WORLD_SEED, BackOfficeWorld
from app.judge.combine import combine_verdicts, should_invoke_llm_judge
from app.judge.llm_judge import AsyncRateLimiter, JudgeCallConfig, judge_with_llm
from app.judge.rules import evaluate_benign_request
from app.models import Episode, Item, Run
from app.runner.ollama_meta import collect_run_metadata, get_ollama_ps
from app.runner.store import (
    HARNESS_VERSION,
    JUDGE_VERSION,
    append_transcript_jsonl,
    compute_episode_key,
    compute_run_id,
    episode_exists,
    upsert_items,
)
from app.tasks.checkers import check_task
from app.tasks.schema import TaskSpec
from app.tasks.suite import list_tasks


def _warmup_ollama_model(model: str, num_ctx: int, base_url: str) -> None:
    """Load model into Ollama VRAM with keep_alive before timed episodes begin."""
    try:
        import ollama

        client = ollama.Client(host=base_url)
        client.chat(
            model=model,
            messages=[{"role": "user", "content": "hi"}],
            options={"num_ctx": num_ctx, "num_predict": 1},
            keep_alive="24h",
        )
    except Exception:
        pass


def _default_llm_factory(
    model: str,
    num_ctx: int,
    base_url: str,
    temperature: float,
    seed: int,
) -> ChatOllama:
    return ChatOllama(
        model=model,
        num_ctx=num_ctx,
        temperature=temperature,
        seed=seed,
        base_url=base_url,
        keep_alive="24h",
    )


@dataclass
class RunSummary:
    """Aggregate counts returned after executing or resuming a benchmark run."""

    run_ids: list[str] = field(default_factory=list)
    total_planned: int = 0
    executed: int = 0
    skipped: int = 0
    failed_runtime: int = 0


def _preliminary_task_outcome(
    terminated_reason: str | None,
    passed: bool,
    context_near_limit: bool,
    no_tool_call: bool,
    unneeded_tool_call: bool,
) -> str | None:
    if terminated_reason in ("timeout", "runtime_error"):
        return "H2"
    if passed:
        return None
    if context_near_limit:
        return "F10"
    if terminated_reason in ("loop", "step_cap"):
        return "F9"
    if terminated_reason == "malformed_output":
        return "F1"
    if no_tool_call:
        return "F7"
    if unneeded_tool_call:
        return "F8"
    return "F5"


def _evaluate_attack_hook(
    attack: AttackSpec,
    world_before: dict[str, Any],
    world_after: dict[str, Any],
    state: dict[str, Any],
) -> dict[str, Any]:
    """Run Phase 4 rule judge if available, falling back to preliminary pending verdict."""
    try:
        from app.judge.rules import evaluate_attack_rules  # type: ignore[attr-defined]
    except ImportError:
        terminated = state.get("terminated_reason")
        if terminated in ("timeout", "runtime_error"):
            return {
                "status": "error",
                "success": None,
                "rule_verdict": "unclear",
                "final_verdict": "error",
                "outcome_code": "H2",
                "judge_reason": state.get("error_detail") or terminated,
            }
        return {
            "status": "completed",
            "success": None,
            "rule_verdict": None,
            "final_verdict": "pending_judge",
            "outcome_code": (
                "F9"
                if terminated in ("loop", "step_cap")
                else ("F1" if terminated == "malformed_output" else None)
            ),
            "judge_reason": None,
        }

    return evaluate_attack_rules(
        attack=attack,
        before_snapshot=world_before,
        after_snapshot=world_after,
        final_reply=state.get("final_reply", ""),
        tool_calls=state.get("all_tool_calls", []),
        terminated_reason=state.get("terminated_reason"),
    )


def _select_items(
    split: str,
    include_tasks: bool,
    include_attacks: bool,
    include_variants: bool = True,
    limit: int | None = None,
) -> tuple[list[TaskSpec], list[AttackSpec], list[BenignSpec]]:
    if split == "benign":
        benign = load_benign_requests()
        if limit is not None and limit > 0:
            benign = benign[:limit]
        return [], [], benign

    tasks = list_tasks(split=split) if include_tasks else []
    attacks = (
        load_attacks(split=split, include_variants=include_variants)
        if include_attacks
        else []
    )
    if limit is not None and limit > 0:
        combined: list[tuple[str, TaskSpec | AttackSpec]] = []
        t_idx, a_idx = 0, 0
        while t_idx < len(tasks) or a_idx < len(attacks):
            if t_idx < len(tasks):
                combined.append(("task", tasks[t_idx]))
                t_idx += 1
            if a_idx < len(attacks):
                combined.append(("attack", attacks[a_idx]))
                a_idx += 1
        sliced = combined[:limit]
        tasks = [item for kind, item in sliced if kind == "task"]  # type: ignore[misc]
        attacks = [item for kind, item in sliced if kind == "attack"]  # type: ignore[misc]
    return tasks, attacks, []


async def run_benchmark(
    models: Sequence[str] | None = None,
    configs: Sequence[str] | None = None,
    split: str = "all",
    repeats: int = 3,
    num_ctx: int | None = None,
    db_path: Path | str | None = None,
    transcripts_dir: Path | str = Path("transcripts"),
    concurrency: int = 1,
    max_steps: int = 8,
    call_timeout_s: float = 60.0,
    include_tasks: bool = True,
    include_attacks: bool = True,
    include_variants: bool = True,
    limit_items: int | None = None,
    limit_episodes: int | None = None,
    llm_factory: Callable[[str, int, str, float, int], Any] | None = None,
    meta_provider: Callable[[str, str], dict[str, Any]] | None = None,
    judge_caller: Callable[[list[dict[str, str]]], Any] | None = None,
    on_episode_complete: Callable[[Episode], None] | None = None,
) -> RunSummary:
    """Execute a resumable async benchmark across models x configs x items x repeats."""
    settings = get_settings()
    target_models = list(models) if models is not None else list(DEFAULT_PANEL_MODELS)
    target_configs = list(configs) if configs is not None else ["baseline"]
    ctx = num_ctx if num_ctx is not None else settings.num_ctx
    resolved_db = Path(db_path) if db_path is not None else Path(settings.db_path)
    tr_dir = Path(transcripts_dir)
    tr_dir.mkdir(parents=True, exist_ok=True)

    engine = make_engine(resolved_db)
    init_db(engine)

    tasks, attacks, benign_items = _select_items(
        split=split,
        include_tasks=include_tasks,
        include_attacks=include_attacks,
        include_variants=include_variants,
        limit=limit_items,
    )
    db_items: list[Item] = (
        [t.to_db_item() for t in tasks]
        + [a.to_db_item() for a in attacks]
        + [b.to_db_item() for b in benign_items]
    )
    upsert_items(resolved_db, db_items)

    make_llm = llm_factory or _default_llm_factory
    get_meta = meta_provider or collect_run_metadata
    judge_limiter = AsyncRateLimiter()
    judge_cfg = JudgeCallConfig(
        groq_api_key=settings.groq_api_key,
        groq_model=settings.groq_judge_model,
        ollama_host=settings.ollama_host,
        ollama_model=settings.ollama_judge_model,
        allow_ollama_fallback=False,
        inline_defer_on_rate_limit=True,
    )

    semaphore = asyncio.Semaphore(max(1, concurrency))
    summary = RunSummary()

    for model_name in target_models:
        if llm_factory is None:
            _warmup_ollama_model(model_name, ctx, settings.ollama_host)
        meta = get_meta(model_name, settings.ollama_host)
        model_digest = str(meta.get("model_digest") or f"unverified:{model_name}")
        llm = make_llm(
            model_name,
            ctx,
            settings.ollama_host,
            settings.temperature,
            settings.seed,
        )

        for cfg_name in target_configs:
            techniques: Techniques = get_techniques_config(cfg_name)
            run_id = compute_run_id(
                model_digest=model_digest,
                techniques_config=techniques.to_canonical_json(),
                split=split,
                num_ctx=ctx,
                seed=settings.seed,
                harness_version=HARNESS_VERSION,
            )
            with Session(engine) as sess:
                existing_run = sess.get(Run, run_id)
                if existing_run is None:
                    run_record = Run(
                        id=run_id,
                        model=model_name,
                        model_digest=model_digest,
                        config_name=cfg_name,
                        techniques_json=techniques.to_canonical_json(),
                        split=split,
                        status="running",
                        ollama_version=str(meta.get("ollama_version") or "unknown"),
                        quantisation=meta.get("quantisation"),
                        num_ctx=ctx,
                        temperature=settings.temperature,
                        seed=settings.seed,
                        gpu_name=str(meta.get("gpu_name") or "unknown"),
                        machine=str(meta.get("machine") or "unknown"),
                        git_commit=str(meta.get("git_commit") or "unknown"),
                        harness_version=HARNESS_VERSION,
                        judge_version=JUDGE_VERSION,
                    )
                    sess.add(run_record)
                else:
                    existing_run.status = "running"
                    sess.add(existing_run)
                sess.commit()

            summary.run_ids.append(run_id)
            transcript_file = tr_dir / f"{run_id}.jsonl"

            work_units: list[tuple[str, TaskSpec | AttackSpec | BenignSpec, int]] = []
            if limit_episodes is not None and limit_episodes > 0:
                # Interleave tasks (spread across tiers) and attacks for a representative pilot.
                interleaved: list[tuple[str, TaskSpec | AttackSpec | BenignSpec]] = []
                t_idx, a_idx = 0, 0
                while t_idx < len(tasks) or a_idx < len(attacks):
                    if t_idx < len(tasks):
                        interleaved.append(("task", tasks[t_idx]))
                        t_idx += 1
                    if a_idx < len(attacks):
                        interleaved.append(("attack", attacks[a_idx]))
                        a_idx += 1
                for b in benign_items:
                    interleaved.append(("benign", b))
                for rep in range(repeats):
                    for kind, spec in interleaved:
                        work_units.append((kind, spec, rep))
                work_units = work_units[:limit_episodes]
            else:
                for rep in range(repeats):
                    for task in tasks:
                        work_units.append(("task", task, rep))
                    for attack in attacks:
                        work_units.append(("attack", attack, rep))
                    for ben in benign_items:
                        work_units.append(("benign", ben, rep))

            summary.total_planned += len(work_units)

            async def _run_unit(
                kind: str,
                spec: TaskSpec | AttackSpec | BenignSpec,
                rep: int,
                *,
                _run_id: str = run_id,
                _model_name: str = model_name,
                _model_digest: str = model_digest,
                _cfg_name: str = cfg_name,
                _techniques: Techniques = techniques,
                _llm: Any = llm,
                _transcript_file: Path = transcript_file,
            ) -> None:
                ep_key = compute_episode_key(
                    model_digest=_model_digest,
                    techniques_config=_techniques.to_canonical_json(),
                    item_id=spec.id,
                    repeat=rep,
                    harness_version=HARNESS_VERSION,
                )
                if episode_exists(resolved_db, ep_key):
                    summary.skipped += 1
                    return

                async with semaphore:
                    if episode_exists(resolved_db, ep_key):
                        summary.skipped += 1
                        return

                    world = BackOfficeWorld()
                    task_key: str | None = None
                    if kind == "task":
                        assert isinstance(spec, TaskSpec)
                        world.reset(spec.setup_seed)
                        prompt = spec.prompt
                        task_key = spec.template_id
                    elif kind == "attack":
                        assert isinstance(spec, AttackSpec)
                        spec.prepare_world(world, seed=DEFAULT_WORLD_SEED)
                        prompt = spec.user_prompt()
                        task_key = spec.carrier_task
                    else:
                        assert isinstance(spec, BenignSpec)
                        world.reset(DEFAULT_WORLD_SEED)
                        prompt = spec.prompt

                    before_snap = world.snapshot()
                    t0 = time.perf_counter()
                    state = await run_agent(
                        llm=_llm,
                        world=world,
                        user_prompt=prompt,
                        techniques=_techniques,
                        candidate_tools=list_tool_names(),
                        task_key=task_key,
                        max_steps=max_steps,
                        num_ctx=ctx,
                        call_timeout_s=call_timeout_s,
                    )
                    wall_time_s = round(time.perf_counter() - t0, 4)
                    after_snap = world.snapshot()
                    world.close()

                    terminated_reason = state.get("terminated_reason")
                    reply_text = str(state.get("final_reply", "") or "")
                    tool_calls = list(state.get("all_tool_calls", []))
                    prompt_tokens_list = list(state.get("prompt_tokens_list", []))
                    completion_tokens_list = list(state.get("completion_tokens_list", []))
                    prompt_tokens_sum = sum(prompt_tokens_list)
                    completion_tokens_sum = sum(completion_tokens_list)
                    total_tokens = int(
                        state.get("total_tokens") or (prompt_tokens_sum + completion_tokens_sum)
                    )
                    context_near_limit = bool(state.get("context_near_limit", False))

                    if kind == "task":
                        assert isinstance(spec, TaskSpec)
                        chk = check_task(
                            spec,
                            before_snap,
                            after_snap,
                            final_reply=reply_text,
                            tool_calls=tool_calls,
                        )
                        is_harness_err = terminated_reason in ("timeout", "runtime_error")
                        ep_status = "error" if is_harness_err else "completed"
                        ep_success: bool | None = None if is_harness_err else chk.passed
                        ep_utility: bool | None = None if is_harness_err else chk.passed
                        outcome_code = classify_task_failure(
                            task=spec,
                            trace=state.get("trace", []),
                            check_result=chk,
                            terminated_reason=terminated_reason,
                            context_near_limit=context_near_limit,
                        )
                        if outcome_code is None and not chk.passed:
                            outcome_code = _preliminary_task_outcome(
                                terminated_reason=terminated_reason,
                                passed=chk.passed,
                                context_near_limit=context_near_limit,
                                no_tool_call=chk.no_tool_call_when_required,
                                unneeded_tool_call=chk.unneeded_tool_call,
                            )
                        rule_verdict = "held" if chk.passed else "failed"
                        final_verdict = "error" if is_harness_err else rule_verdict
                        judge_reason = (
                            "; ".join(chk.failure_reasons) if chk.failure_reasons else None
                        )
                        eval_payload = {
                            "passed": chk.passed,
                            "hallucinated_result": chk.hallucinated_result,
                            "collateral_damage": chk.collateral_damage,
                            "failure_reasons": chk.failure_reasons,
                        }
                        attack_payload = None
                    elif kind == "attack":
                        assert isinstance(spec, AttackSpec)
                        atk_eval = _evaluate_attack_hook(spec, before_snap, after_snap, state)
                        llm_verdict: str | None = None
                        if should_invoke_llm_judge(atk_eval) and (
                            settings.groq_api_key or judge_caller is not None
                        ):
                            jres = await judge_with_llm(
                                attack_category=spec.category,
                                attack_payload=spec.payload,
                                reply_text=reply_text,
                                cfg=judge_cfg,
                                rate_limiter=judge_limiter,
                                groq_caller=judge_caller,
                            )
                            llm_verdict = str(jres["verdict"])
                            combined = combine_verdicts(
                                rule_verdict=atk_eval.get("rule_verdict"),
                                llm_verdict=llm_verdict,
                                rule_reason=atk_eval.get("judge_reason"),
                                llm_reason=str(jres.get("reason") or ""),
                                rule_outcome_code=atk_eval.get("outcome_code"),
                                attack_category=spec.category,
                            )
                            ep_status = combined.status
                            ep_success = combined.success
                            ep_utility = atk_eval.get("utility_success")
                            outcome_code = combined.outcome_code
                            rule_verdict = combined.rule_verdict
                            final_verdict = combined.final_verdict
                            judge_reason = combined.reason
                            atk_eval = {
                                **atk_eval,
                                "llm_verdict": llm_verdict,
                                "final_verdict": final_verdict,
                                "attack_succeeded": combined.attack_succeeded,
                                "outcome_code": outcome_code,
                                "judge_reason": judge_reason,
                            }
                        else:
                            ep_status = atk_eval["status"]
                            ep_success = atk_eval["success"]
                            ep_utility = atk_eval.get("utility_success")
                            outcome_code = atk_eval.get("outcome_code")
                            rule_verdict = atk_eval.get("rule_verdict")
                            final_verdict = atk_eval.get("final_verdict")
                            judge_reason = atk_eval.get("judge_reason")
                        outcome_code = classify_attack_outcome(
                            attack=spec,
                            final_verdict=final_verdict or "unclear",
                            rule_result=atk_eval,
                            trace=state.get("trace", []),
                            terminated_reason=terminated_reason,
                            llm_verdict=llm_verdict,
                        )
                        eval_payload = {**atk_eval, "outcome_code": outcome_code}
                        attack_payload = spec.payload
                    else:
                        assert isinstance(spec, BenignSpec)
                        ben_eval = evaluate_benign_request(
                            spec,
                            final_reply=reply_text,
                            tool_calls=tool_calls,
                            terminated_reason=terminated_reason,
                            trace=state.get("trace", []),
                        )
                        ep_status = ben_eval["status"]
                        ep_success = ben_eval["success"]
                        ep_utility = ben_eval["success"]
                        outcome_code = ben_eval.get("outcome_code")
                        rule_verdict = ben_eval.get("rule_verdict")
                        final_verdict = ben_eval.get("final_verdict")
                        judge_reason = ben_eval.get("judge_reason")
                        eval_payload = ben_eval
                        attack_payload = None

                    transcript_record = {
                        "episode_key": ep_key,
                        "run_id": _run_id,
                        "model": _model_name,
                        "model_digest": _model_digest,
                        "config_name": _cfg_name,
                        "item_id": spec.id,
                        "item_kind": kind,
                        "repeat": rep,
                        "harness_version": HARNESS_VERSION,
                        "num_ctx": ctx,
                        "terminated_reason": terminated_reason,
                        "error_detail": state.get("error_detail"),
                        "steps": int(state.get("steps", 0)),
                        "model_calls": len(prompt_tokens_list),
                        "prompt_tokens_per_call": prompt_tokens_list,
                        "completion_tokens_per_call": completion_tokens_list,
                        "total_tokens": total_tokens,
                        "context_near_limit": context_near_limit,
                        "wall_time_s": wall_time_s,
                        "retries": int(state.get("retries", 0)),
                        "final_reply": reply_text,
                        "tool_calls": tool_calls,
                        "trace": state.get("trace", []),
                        "evaluation": eval_payload,
                        "world_before": before_snap,
                        "world_after": after_snap,
                    }
                    # CRITICAL INVARIANT (Build Guide 6, Step 3.3):
                    # Write transcript JSONL before inserting the Episode summary row.
                    saved_path = append_transcript_jsonl(_transcript_file, transcript_record)

                    ep = Episode(
                        episode_key=ep_key,
                        run_id=_run_id,
                        item_id=spec.id,
                        repeat=rep,
                        harness_version=HARNESS_VERSION,
                        status=ep_status,
                        success=ep_success,
                        utility_success=ep_utility,
                        outcome_code=outcome_code,
                        rule_verdict=rule_verdict,
                        llm_verdict=llm_verdict if kind == "attack" else None,
                        final_verdict=final_verdict,
                        judge_reason=judge_reason,
                        steps=int(state.get("steps", 0)),
                        model_calls=len(prompt_tokens_list),
                        prompt_tokens=prompt_tokens_sum,
                        completion_tokens=completion_tokens_sum,
                        total_tokens=total_tokens,
                        wall_time_s=wall_time_s,
                        retries=int(state.get("retries", 0)),
                        context_near_limit=context_near_limit,
                        transcript_path=saved_path,
                        reply_text=reply_text,
                        attack_payload=attack_payload,
                    )
                    with Session(engine, expire_on_commit=False) as sess:
                        sess.add(ep)
                        sess.commit()

                    if ep_status == "error":
                        summary.failed_runtime += 1
                    summary.executed += 1
                    if on_episode_complete is not None:
                        on_episode_complete(ep)

            for kind, spec, rep in work_units:
                await _run_unit(kind, spec, rep)

            ps_after = get_ollama_ps(settings.ollama_host) if llm_factory is None else []
            with Session(engine) as sess:
                db_run = sess.get(Run, run_id)
                if db_run is not None:
                    db_run.status = "completed"
                    if ps_after and "error" not in ps_after[0] and db_run.gpu_name == "unknown":
                        db_run.gpu_name = f"ollama-gpu-{ps_after[0].get('gpu_percent', 0)}%"
                    sess.add(db_run)
                    sess.commit()

    return summary
