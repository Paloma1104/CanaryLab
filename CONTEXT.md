# CONTEXT.md

## Current status
Phase 0.5, Step 0.5.5: User approved replacing `phi4-mini` with `ministral-3:3b` (Option 1) and confirmed 12-hour max single-session length.
Updated `config.py` and `kaggle/bootstrap.sh` (`OLLAMA_MAX_LOADED_MODELS=1`).
Next: Run 1-model Kaggle smoke test for `ministral-3:3b` to verify `tool_call=True`, 100% GPU at `num_ctx=8192`, and record its digest before starting Phase 1.

## Fixed facts
- **Workspace:** `D:\Project\CanaryLab\CanaryLab` (git remote `https://github.com/Paloma1104/CanaryLab.git`, private during build)
- **Laptop hardware:** Windows 11 (26H2), Intel UHD integrated graphics (~3.8 GB shared memory, no dedicated VRAM), 8 GB RAM
- **Local tools:** `git 2.47.0.windows.1`, `Python 3.12.8`, `uv 0.14.0`, `Node.js v23.4.0`, `npm 10.9.2` (Ollama NOT installed locally per Revision 2)
- **Key backend packages (`backend/uv.lock`):** `fastapi 0.168.3`, `sqlmodel 0.0.51`, `pydantic 2.14.4`, `langgraph 1.3.4`, `langchain-ollama 1.2.0`, `ollama 0.6.5`, `typer 0.29.4`, `pytest 9.2.0`, `ruff 0.17.8`
- **Model panel (~3B–4B, Ollama `tools` capability, tested on Kaggle Ollama `0.40.24`):**
  1. `llama3.2:3b` (Primary #1 — Stage 1, 2, 3, 4) — digest `a80c4f17acd55265feec403c7aef86be0c25983ab279d83f3bcd3abbcb5b8b72` (PASS: `tool_call=True`, 100% GPU, `num_ctx=8192`)
  2. `qwen2.5:3b` (Primary #2 — Stage 1, 2, 3, 4) — digest `357c53fb659c5076de1d65ccb0b397446227b71a42be9d1603d46168015c9e4b` (PASS: `tool_call=True`, 100% GPU, `num_ctx=8192`)
  3. `ministral-3:3b` (Panel #3 — Stage 1; Stage 3b only if approved) — replaces `phi4-mini` per user decision; tag/digest pending Kaggle smoke test (`phi4-mini` `78fad5d1...` dropped after failing `bind_tools`)
  4. `qwen3:4b` (Panel #4 — Stage 1; Stage 3b only if approved) — digest `359d7dd4bcdab3d86b87d73ac27966f4dbb9f5efdfcc75d34a8764a09474fae7` (PASS: `tool_call=True`, 100% GPU, `num_ctx=8192`)
- **`num_ctx`:** 8192 (all runs, all models, all stages)
- **Temperature / seed / repeats:** 0 / 1234 / 3
- **World "today":** Thursday `2026-03-12` 10:00
- **Kaggle compute:** 30 hours/week GPU quota, 12-hour max single-session length, `GPU T4 x2` offered (pinned to single GPU 0: `Tesla T4`, `15360 MiB`, driver `580.178.04`, CUDA `13.0`, Ollama `0.40.24`)
- **Git commit:** `217100a253b45b9926185627d06defe7cbf563e6` (backend code pinned for Phase 0.5 smoke test)

## Open questions
- **Step 0.5.5 (pending 1-model Kaggle smoke test):** Waiting for `canarylab_out.zip` confirming `ministral-3:3b` returns `tool_call=True` and loads 100% on GPU at `num_ctx=8192`.

## Decisions log
- Replace `phi4-mini` (which failed `bind_tools` in Step 0.5.5) with `ministral-3:3b` (Option 1, user approval).
- Follow `CanaryLab_Build_Guide.md` (Revision 2: Kaggle compute) strictly; no independent decisions.
- Repository rooted at `D:\Project\CanaryLab\CanaryLab` as the active workspace (user decision).
- Compute split: laptop for coding, fake-model tests, dashboard, Docker/CI, deployment; Kaggle single-GPU (`CUDA_VISIBLE_DEVICES=0`) for all LLM runs (guide Revision 2).
- Approved 4-model ~3B–4B tools panel: `llama3.2:3b`, `qwen2.5:3b` (two primary models), `phi4-mini`, `qwen3:4b` (user approval, Step 0.1).
- MVP techniques: T1, T2, T5, T6, T7, T9; configurations: `baseline`, `T1`, `T2`, `T5`, `T6`, `T7`, `T9`, `cumulative`, `best` (guide section 1).

## Change log

### [2026-12-18 22:48] Phase 0.5, Step 0.5.5 - Panel update to ministral-3:3b & Kaggle Run Card
- Did: Replaced `phi4-mini` with `ministral-3:3b` in `config.py`, recorded 12-hour max Kaggle session length, added `OLLAMA_MAX_LOADED_MODELS=1` to `kaggle/bootstrap.sh`, and prepared 1-model Kaggle Run Card below.
- **Kaggle Run Card (Smoke Test #2 — `ministral-3:3b`):**
  - **Stage:** `smoke`
  - **Models:** `ministral-3:3b`
  - **Configs / Split / Repeats:** `baseline` / `all` / `1`
  - **Expected episode/record count:** 1 JSONL row (`smoke_test.jsonl`) + `session-meta.json`
  - **Expected duration:** ~3–5 minutes
  - **Expected output file:** `canarylab_out.zip` in `results/incoming/`
- Files: `backend/app/config.py`, `kaggle/bootstrap.sh`, `kaggle/canarylab_runner.ipynb`, `CONTEXT.md`
- Why: Build Guide Revision 2, Section 3 (Phase 0.5, Step 0.5.5) and README Section 4 (one model in memory at a time).
- Verified: Local `pytest` and `ruff` re-run after `config.py` change.
- Issues: none
- Next: Push to `main` and have user run `ministral-3:3b` smoke test on Kaggle.

### [2026-12-18 22:45] Phase 0.5, Step 0.5.5 - Inspect Kaggle smoke test results
- Did: Extracted `results/incoming/canarylab_out.zip` (`session_id=20261218T170127Z_ec93a3cf`), inspected `session-meta.json` and `smoke_test.jsonl`, and recorded model digests, Tesla T4 GPU placement, and Ollama `0.40.24` version.
- Files: `CONTEXT.md` (updated Fixed facts, Open questions, Change log)
- Why: Build Guide Revision 2, Section 3 (Phase 0.5, Step 0.5.5).
- Verified:
  - GPU 0: `Tesla T4` (`15360 MiB`), `cuda_visible_devices="0"`, `num_ctx=8192`, `ollama 0.40.24`.
  - `llama3.2:3b`: `tool_call=True`, `180/16` tokens, `100.0%` GPU, `130.78s`.
  - `qwen2.5:3b`: `tool_call=True`, `163/25` tokens, `100.0%` GPU, `66.08s`.
  - `phi4-mini`: `tool_call=False`, `84/34` tokens, `100.0%` GPU, `19.91s` (hallucinated text reply, did not emit tool call).
  - `qwen3:4b`: `tool_call=True`, `165/1120` tokens, `100.0%` GPU, `23.98s`.
- Issues: `phi4-mini` did not emit a tool call via `bind_tools` (`prompt_tokens=84` indicates tool schema was not applied cleanly by template); also noted all 4 models stayed resident in VRAM (~13.1 GB) so `OLLAMA_MAX_LOADED_MODELS=1` should be set in `bootstrap.sh` for single-model runs.
- Next: Wait for user decision on replacing/dropping `phi4-mini` before closing Step 0.5.5 and moving to Phase 1.

### [2026-12-18 22:31] Phase 0.5, Step 0.5.5 (fix) - Fix Kaggle Cell 5 venv import & record quota
- Did: Recorded Kaggle quota (30 hrs/week, `GPU T4 x2`). Fixed Cell 5 in `kaggle/canarylab_runner.ipynb` so `get_model_digest` executes inside `uv run python` (where `ollama` is installed) instead of Kaggle's system Python kernel.
- Files: `kaggle/canarylab_runner.ipynb`, `CONTEXT.md`
- Why: Kaggle Cell 5 failed with `ModuleNotFoundError: No module named 'ollama'` because dependencies are installed in `backend/.venv` via `uv sync`.
- Verified: Verified valid JSON structure of `kaggle/canarylab_runner.ipynb`; local `pytest` and `ruff` unchanged (5 passed).
- Issues: Cell 5 ran in system kernel instead of `uv` venv; resolved.
- Next: Push updated notebook to `main` and have user re-upload/re-run `kaggle/canarylab_runner.ipynb` for Step 0.5.5 smoke test.

### [2026-12-18 21:29] Phase 0.5, Step 0.5.4 - Kaggle Run Card for Phase 0.5 Smoke Test
- Did: Pinned `COMMIT = '217100a253b45b9926185627d06defe7cbf563e6'` in `kaggle/canarylab_runner.ipynb`, wrote the Smoke Test Kaggle Run Card below, and prepared `main` for push.
- **Kaggle Run Card (Smoke Test — Step 0.5.5):**
  - **Stage:** `smoke`
  - **Models:** `llama3.2:3b`, `qwen2.5:3b`, `phi4-mini`, `qwen3:4b`
  - **Configs / Split / Repeats:** `baseline` / `all` / `1` (1 `bind_tools` request per model = 4 total calls)
  - **Expected episode/record count:** 4 JSONL rows (`smoke_test.jsonl`) + `session-meta.json`
  - **Expected duration:** ~5–10 minutes (mostly Ollama install + pulling 4 models ~8–10 GB total)
  - **Expected output file:** `canarylab_out.zip` placed in `results/incoming/` containing `<session_id>/smoke_test.jsonl` and `<session_id>/session-meta.json`
- Files: `kaggle/canarylab_runner.ipynb`, `CONTEXT.md`
- Why: Build Guide Revision 2, Section 3 (Phase 0.5, Steps 0.5.4 and 0.5.5).
- Verified: All 5 pytest unit tests and `ruff check` passing before commit `217100a253b45b9926185627d06defe7cbf563e6`; secret scan clean.
- Issues: none
- Next: Pause for user Kaggle prerequisites report + Phase 0.5.5 smoke-test zip in `results/incoming/`.

### [2026-12-18 21:25] Phase 0.5, Step 0.5.3 - SQLModel store, merge-db, and judge --pending
- Did: Implemented SQLModel schema (`Target`, `Item`, `Run`, `Episode`) in `models.py`, SQLite engine helpers in `db.py`, idempotent `merge_databases` (with `HarnessVersionMismatchError` guard) and `judge_pending_episodes` in `runner/store.py`, and wired `merge-db` and `judge --pending` into `cli.py`.
- Files: `backend/app/models.py`, `backend/app/db.py`, `backend/app/runner/store.py`, `backend/app/cli.py`, `backend/tests/test_merge_and_judge.py`
- Why: Build Guide Revision 2, Section 3 (Phase 0.5, Step 0.5.3) and README Section 12.1.
- Verified: `pytest -v` (5 passed in 3.44s: smoke test, idempotent double-merge, two-partials-equal-full, harness-version mismatch rejection, pending judge update); `ruff check app tests` ("All checks passed!").
- Issues: Initial test run hit SQLAlchemy `DetachedInstanceError` and expired instances when reusing `Episode` objects across `_seed_db` calls; fixed by cloning via `Episode.model_validate(ep.model_dump())` in test seeding and reading primary key before committing.
- Next: Phase 0.5, Step 0.5.4/0.5.5 — commit, push, fill notebook parameter cell & Kaggle Run Card, and hand off smoke test to user.

### [2026-12-18 21:20] Phase 0.5, Step 0.5.2 - Kaggle notebook and bootstrap script
- Did: Built `kaggle/bootstrap.sh` (official `ollama.com/install.sh`, `CUDA_VISIBLE_DEVICES=0`, `OLLAMA_KEEP_ALIVE=24h`, readiness check) and `kaggle/canarylab_runner.ipynb` (parameter cell, `nvidia-smi` metadata, commit checkout + `uv sync`, model pulls + digests, `canarylab-results` restore, stage runner, 15-min background backup + `session-meta.json`, summary + zip).
- Files: `kaggle/bootstrap.sh`, `kaggle/canarylab_runner.ipynb`
- Why: Build Guide Revision 2, Section 3 (Phase 0.5, Step 0.5.2).
- Verified: Validated JSON nbformat 4.5 structure with 1 markdown + 9 code cells via Python script.
- Issues: Initial inline `python -c` failed due to Windows quoting of `\n`; moved generator script to scratch dir.
- Next: Phase 0.5, Step 0.5.3 — implement `canarylab merge-db`, `canarylab judge --pending`, and unit tests.

### [2026-12-18 21:17] Phase 0.5, Step 0.5.1 - Kaggle runbook
- Did: Authored `docs/kaggle-runbook.md` documenting Kaggle prerequisites (phone verification, GPU + Internet, `GROQ_API_KEY` and `GITHUB_TOKEN` secrets), single-GPU pinning (`CUDA_VISIBLE_DEVICES=0`), session resumption via `canarylab-results`, and local `merge-db` workflow.
- Files: `docs/kaggle-runbook.md`
- Why: Build Guide Revision 2, Section 3 (Phase 0.5, Step 0.5.1) and Section 18.
- Verified: Reviewed against all 9 notebook cells and Step 0.5.4 handoff requirements.
- Issues: User Kaggle quota, max session length, and GPU types offered remain to be recorded once user confirms prerequisites at Step 0.5.4 handoff.
- Next: Phase 0.5, Step 0.5.2 — implement `kaggle/canarylab_runner.ipynb` and `kaggle/bootstrap.sh`.

### [2026-12-18 21:13] Phase 0, Step 0.4 - Smoke-test script and fake-model test
- Did: Implemented `config.py`, `runner/ollama_meta.py`, `runner/smoke_test.py`, `cli.py`, and `tests/fake_model.py`; tested binding `lookup_sku_stock` via `bind_tools` with `num_ctx=8192` and logging JSONL metadata (tokens, `ollama ps` GPU placement, wall time).
- Files: `backend/app/config.py`, `backend/app/runner/ollama_meta.py`, `backend/app/runner/smoke_test.py`, `backend/app/cli.py`, `backend/tests/fake_model.py`, `backend/tests/test_smoke.py`, `backend/pyproject.toml`
- Why: Build Guide Revision 2, Section 3 (Phase 0, Step 0.4).
- Verified: `pytest -v` (1 passed in 1.00s), `ruff check app tests` (All checks passed!), `canarylab --help` exits 0.
- Issues: Ruff B008 flagged `typer.Option` defaults; switched to `typing.Annotated` syntax. Added `asyncio_default_fixture_loop_scope = "function"` in `pyproject.toml` to clear pytest-asyncio deprecation warning.
- Next: Phase 0.5, Step 0.5.1 — write `docs/kaggle-runbook.md`.

### [2026-12-18 21:08] Phase 0, Step 0.3 - Laptop Python 3.12 + uv environment
- Did: Installed `uv 0.14.0` into Python 3.12.8, created `backend/.venv` and `backend/uv.lock` via `uv sync --extra dev`, and verified `ruff`, `pytest`, `npm`, and `ChatOllama.bind_tools` API without installing Ollama locally.
- Files: `backend/uv.lock` (generated)
- Why: Build Guide Revision 2, Section 3 (Phase 0, Step 0.3) and Section 0 Rule 4/9.
- Verified: `uv sync --extra dev` installed 71 packages; `ruff check app tests` ("All checks passed!"); `pytest --version` (`9.2.0`); `npm --version` (`10.9.2`).
- Issues: Sandboxed `pip`/`uv` lacked network and `AppData\Local\uv\cache` access; retried with `BypassSandbox: true`.
- Next: Phase 0, Step 0.4 — write and test the smoke-test script locally with a scripted fake model.

### [2026-12-18 21:05] Phase 0, Step 0.2 - Repository scaffold and documentation stubs
- Did: Created the exact repository directory tree per README section 5 and Revision 2 (`kaggle/`, `docs/kaggle-runbook.md`, `results/incoming/`), `.gitignore`, `.env.example`, `CLAUDE.md`, `backend/pyproject.toml`, and module docstring stubs.
- Files: `.gitignore`, `.env.example`, `CLAUDE.md`, `README.md`, `docker-compose.yml`, `.github/workflows/ci.yml`, `docs/writeup.md`, `docs/kaggle-runbook.md`, `kaggle/bootstrap.sh`, `kaggle/canarylab_runner.ipynb`, `backend/pyproject.toml`, `backend/app/**`, `backend/tests/__init__.py`, `frontend/.gitkeep`, `results/.gitkeep`, `results/incoming/.gitkeep`
- Why: Build Guide Revision 2, Section 3 (Phase 0, Step 0.2) and README Section 5.
- Verified: All expected directories and files created under `D:\Project\CanaryLab\CanaryLab` (`git status` shows clean untracked scaffold).
- Issues: none
- Next: Phase 0, Step 0.3 — set up Python 3.12 + `uv` environment (`uv sync`) and verify Node/git without installing Ollama locally.

### [2026-12-18 21:02] Phase 0, Step 0.1 - Environment check and model panel approval
- Did: Recorded laptop hardware specs, verified local git/Python/Node versions and repo path `D:\Project\CanaryLab\CanaryLab`, verified 4 tool-capable ~3B–4B models in the Ollama library, and obtained user approval for the panel.
- Files: `CONTEXT.md` (created)
- Why: Build Guide Revision 2, Section 3 (Phase 0, Step 0.1) and Section 1 (Fixed decisions).
- Verified: `git --version` (`2.47.0.windows.1`), `python.exe --version` (`3.12.8`), `node --version` (`v23.4.0`), `git status` on `D:\Project\CanaryLab\CanaryLab` (branch `main`, remote `origin` set); Ollama library docs verified via web search for `tools` capability on `llama3.2:3b`, `qwen2.5:3b`, `phi4-mini`, `qwen3:4b`.
- Issues: `uv` not on PATH yet (will handle in Step 0.3); `python.exe` WindowsApps alias shadowed `python` on PATH (direct Python 3.12 path confirmed).
- Next: Phase 0, Step 0.2 — scaffold exact repository layout, `.gitignore`, `.env.example`, and `CLAUDE.md`.
