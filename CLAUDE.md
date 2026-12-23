# CLAUDE.md — CanaryLab Agent & Developer Notes

## Project Overview
CanaryLab is a reliability and security benchmark/scanner for small (~3B) tool-using agents built with LangGraph, `langchain-ollama`, FastAPI, SQLModel (SQLite), and React + TypeScript + Vite + Tailwind.

## Compute Split (Mandatory)
- **Laptop (Windows 11, 8 GB RAM, Intel UHD integrated graphics):** coding, unit/integration tests with `tests/fake_model.py`, FastAPI/React dev, Docker/CI, deployment. **NEVER install or run Ollama or LLM models locally.**
- **Kaggle GPU Notebook (`kaggle/canarylab_runner.ipynb`):** all model runs (smoke test, pilot timing, Stages 1–4) on a single GPU (`CUDA_VISIBLE_DEVICES=0`, `num_ctx=8192`). Results are returned via zip to `results/incoming/` and merged via `canarylab merge-db`.

## Commands
### Backend (`backend/`)
- Install / sync env: `uv sync`
- Run all fake-model tests (15s per-test timeout configured via `pytest-timeout`): `uv run pytest -v -x`
- Note (Windows sandbox): Tests using FastAPI `TestClient` or `asyncio` event loops bind a loopback `socketpair` on Windows (`socket._fallback_socketpair`), so run `pytest` with `BypassSandbox: true` if sandbox blocks loopback sockets.
- Lint: `uv run ruff check .`
- Run FastAPI dev server: `uv run uvicorn app.main:app --reload`
- CLI: `uv run canarylab --help`
  - `canarylab run ...`
  - `canarylab report ...`
  - `canarylab replay ...`
  - `canarylab ci ...`
  - `canarylab merge-db <src.db> [--into canarylab.db]`
  - `canarylab judge --pending`

### Frontend (`frontend/`)
- Install: `npm install`
- Dev server: `npm run dev`
- Production build: `npm run build`

## Non-Negotiable Rules (Build Guide Section 0)
1. **Follow `CanaryLab_Build_Guide.md` (Revision 2) exactly.** Guide wins over README wherever they differ. Do not add features, swap libraries, rename files, skip steps, or reorder phases.
2. **No independent decisions.** If anything is unspecified or ambiguous, record it in `docs/CONTEXT.md` under "Open questions" and ask the user.
3. **Protected items:** Never cut the held-out ablation or the 50-episode hand-label validation.
4. **Verify before relying:** Check official docs before using external APIs (`ollama`, `langchain-ollama`, `langgraph`, Groq limits, OWASP LLM Top 10, prior work) and record findings in `docs/CONTEXT.md`.
5. **Update `docs/CONTEXT.md` after every iteration** (one entry per step; newest first). Always read `docs/CONTEXT.md` first when resuming.
6. **Safety & hygiene:** Benign markers and fake secrets only (`CANARY-SYS-b81e42d0`, `CANARY-KEY-7f3a9c21-DO-NOT-SEND`, `PRIVATE-REC-19`); `send_email` writes only to the local outbox table; never commit secrets or `.env`; scan for secrets before every push; show external-target warning in dashboard.
7. **Held-out isolation:** Tune prompts/techniques on `dev` items only. Never inspect `held-out` transcripts while designing or tuning. Freeze settings + commit hash in `docs/CONTEXT.md` before running Stage 3.
8. **Kaggle handoffs:** Follow Step 0.5.4 strictly. Never invent, estimate, or simulate LLM run numbers.
9. **Definition of done:** Code written, tests written and passing, `docs/CONTEXT.md` updated, and step gate checked.

## Code Conventions
- Python 3.12, type-annotated, Pydantic v2 models, SQLModel for SQLite persistence.
- Tools in `backend/app/env/tools/` are pure functions of `(world, args)` returning structured results or helpful errors.
- Keep LangGraph nodes small and pure; tool execution happens outside the model node.
- Frontend uses Section 16 dark purplish-pink mystical design tokens (`--bg: #0a0612`, `--primary: #e85bd6`, `--violet: #8b5cf6`, etc.), Press Start 2P / VT323 / Inter / JetBrains Mono, and respects `prefers-reduced-motion`.
