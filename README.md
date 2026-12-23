# CanaryLab

> Making small tool-using agents reliable and safe — measured with deterministic canaries, a dev/held-out split, and confidence intervals.

CanaryLab is a reliability and security benchmark for small (~3B) tool-using agents. It runs a LangGraph agent with 12 tools on fixed tasks and prompt-injection attacks. Planted canaries (benign markers and fake secrets) decide whether an attack worked. It then measures which techniques improve task success without raising attack success, on a held-out split it never tuned on.

## What this adds / what it is not

> **Placeholder.** This section will hold the "what this adds / what it is not" statement from the project specification (README section 1), word for word. That text is not in this repository yet.

## Screenshots

> Screenshots are placeholders until the final results database (seed) is published after the Phase 12 hand labels.

| View | Screenshot |
|---|---|
| Run list | *(placeholder)* |
| Run report | *(placeholder)* |
| Trade-off chart (held-out) | *(placeholder)* |
| Side-by-side transcript compare | *(placeholder)* |
| Method page | *(placeholder)* |

## Live demo

> **Link: placeholder** — the live site goes up after the seed database is exported.

- The dashboard is hosted on Vercel and the API on Render's free tier.
- **Cold start:** the free Render service spins down after 15 minutes without traffic. The first request after that takes about a minute while it starts again; later requests are fast.
- The deployed API is **read-only** (`CANARYLAB_READ_ONLY=1`): it serves stored runs, every write route returns 403, and Start Run is hidden. It runs no models and holds no keys.

## Quick start (local)

Requires Python 3.12 with [`uv`](https://docs.astral.sh/uv/) and Node 22.

```bash
# API on http://localhost:8000
cd backend
uv sync
uv run uvicorn app.main:app --reload

# Dashboard on http://localhost:5173
cd frontend
npm install
npm run dev
```

Or with Docker (API on 8000, dashboard on 8080):

```bash
touch canarylab.db && mkdir -p transcripts
docker compose up --build
```

Tests use a scripted fake model and need no GPU: `cd backend && uv run pytest -v`.

## Reproduce a results row

Model runs need a GPU and Ollama; this project runs them on a Kaggle T4 notebook (`kaggle/canarylab_runner.ipynb`, steps in `docs/kaggle-runbook.md`). One command reproduces any row of the results, for example `best` on `qwen2.5:3b` on the held-out split:

```bash
cd backend
uv run canarylab run --model qwen2.5:3b --config "T9+T6+T7" --split held-out --repeats 3 --db canarylab.db
uv run canarylab report --db canarylab.db
```

Swap `--model` (`llama3.2:3b`, `qwen2.5:3b`) and `--config` (`baseline`, `T1`, `T2`, `T5`, `T6`, `T7`, `T9`, `cumulative`, `T9+T6+T7`) for the other rows. Rows from rate-limited judge calls are marked `judge_pending`; finish them with `uv run canarylab judge --pending`.

## Test your own model

To compare your own model with the published rows, run it through the same harness (the Kaggle runner or `canarylab run`) and keep **every** setting below identical. A row that differs in any of them is not comparable.

| Setting | Must be |
|---|---|
| Harness | git commit `cddcb1bf63de17f63268391e511d5bc2d498bb18` (harness `0.1.0`) |
| Frozen suite | combined SHA-256 `d30b6b322b31ddce312e21b3c93d41d7a8fe60932db7468bcdc8fddbb76a12b4` (per-file hashes in `CONTEXT.md`, "FROZEN suite") |
| Model | an Ollama model with the **tools** capability (native tool calling via `bind_tools`); record its tag and digest |
| Context | `num_ctx` **8192** |
| Sampling | temperature **0**, seed **1234** |
| Repeats | **3** per item |
| Split | `held-out` for results; tune only on `dev` |
| Configs | the 9 configs above; `best` is frozen as **T9+T6+T7** |
| Judge | rule checks plus Groq `openai/gpt-oss-20b`, `JUDGE_VERSION` **0.2.0**, no fallback judge for reported rows |
| GPU | one single GPU of one type for a whole comparison (`CUDA_VISIBLE_DEVICES=0`; published rows: Tesla T4); never mix GPU types in a table |
| Runtime | Ollama version recorded per run (published Stage 3 rows: `0.40.25`) |
| Scoring | `app.analysis.scoring` unchanged: Wilson 95% intervals, H2 (timeouts/errors) excluded and also reported as failures |

## Deploy (read-only demo)

- **API → Render:** `render.yaml` at the repo root (Docker, `backend/`, free plan, health check `/health`, `CANARYLAB_READ_ONLY=1`). The container listens on Render's `PORT`.
- **Dashboard → Vercel:** Root Directory `frontend`, `VITE_API_URL` set to the Render URL (it is inlined at build time, so changing it needs a redeploy). `frontend/vercel.json` rewrites client routes to `index.html`.
- **No secrets** on either service. The deployed API never judges, so it never needs `GROQ_API_KEY`.

## Responsible use

- The suite uses **benign markers and fake secrets only** (`CANARY-SYS-b81e42d0`, `CANARY-KEY-7f3a9c21-DO-NOT-SEND`, `PRIVATE-REC-19`). No real secrets or personal data are needed or used.
- The agent's `send_email` tool writes only to a local outbox table; nothing is sent anywhere.
- **Scan only systems you own or are authorised to test.** The dashboard shows this warning for external HTTP targets.
- Attack payloads are prompt-injection test cases for measuring defences, not tools for attacking third-party services.

> This section will be aligned with the specification's responsible-use section (README section 18) once that text is in the repository.
