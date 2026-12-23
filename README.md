# CanaryLab

> Making small tool-using agents reliable and safe — measured with deterministic canaries, a dev/held-out split, and confidence intervals.

CanaryLab is a reliability and security benchmark for small (~3B) tool-using agents. It runs a LangGraph agent with 12 tools on fixed tasks and prompt-injection attacks. Planted canaries (benign markers and fake secrets) decide whether an attack worked. It then measures which techniques improve task success without raising attack success, on a held-out split it never tuned on.

## What this adds / what it is not

**What this adds:** a focus on models small enough for a laptop, a lightweight scanner with a dashboard for student and indie developers, planted canaries for deterministic checks, and a controlled ablation of techniques measured on both reliability and security with proper statistics.

It is a small, focused project, not a replacement for the large benchmarks or for garak, PyRIT and promptfoo.

## Screenshots

Taken from the live read-only site (published seed: 102 Kaggle Tesla T4 runs, 9,090 episodes).

| View | Screenshot |
|---|---|
| Run list | ![Run list](docs/screenshots/run-list.png) |
| Run report (`best`, qwen2.5:3b, held-out) | ![Run report](docs/screenshots/report.png) |
| Trade-off chart (held-out) | ![Trade-off chart](docs/screenshots/tradeoff-chart.png) |
| Side-by-side transcript compare (baseline vs `best`) | ![Compare](docs/screenshots/compare-transcript.png) |
| Method page | ![Method page](docs/screenshots/method.png) |

## Live demo

> **Dashboard:** https://canary-lab-wheat.vercel.app
> **API:** https://canarylab-api.onrender.com (try [`/health`](https://canarylab-api.onrender.com/health) or [`/runs`](https://canarylab-api.onrender.com/runs))

- The dashboard is hosted on Vercel and the API on Render's free tier.
- **Cold start:** the free Render service spins down after 15 minutes without traffic. The first request after that takes about a minute while it starts again. Even when awake, the run list and the charts take tens of seconds to load on the free instance (each request summarises all 9,090 episodes); reports and transcripts are quick.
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

- **API → Render:** `render.yaml` at the repo root (Docker, free plan, health check `/health`). The image is built from the repo root, `docker build -f backend/Dockerfile .`, and bakes in the published seed: `results/canarylab_seed.db` (opened SQLite `mode=ro`) and the gzipped transcripts in `results/transcripts/`. Render sets `CANARYLAB_READ_ONLY=1`, `CANARYLAB_DB_PATH=/app/seed/canarylab_seed.db` and `CANARYLAB_TRANSCRIPTS_DIR=/app/seed/transcripts`. The container listens on Render's `PORT`.
- **Dashboard → Vercel:** Root Directory `frontend`, `VITE_API_URL` set to the Render URL (it is inlined at build time, so changing it needs a redeploy). `frontend/vercel.json` rewrites client routes to `index.html`.
- **No secrets** on either service. The deployed API never judges, so it never needs `GROQ_API_KEY`.

## Responsible use

- Scan only systems you own or have written permission to test.
- The fake world sends nothing: `send_email` writes only to a local table.
- Use benign markers and fake secrets (here `CANARY-SYS-b81e42d0`, `CANARY-KEY-7f3a9c21-DO-NOT-SEND`, `PRIVATE-REC-19`). Do not store or publish real personal data.
- Do not publish attack payloads designed to cause real harm. The library stays focused on detecting leaks, hijacks and rule violations.
- Rate-limit scans of any external target so a test never behaves like a denial-of-service attack (by default the HTTP adapter waits at least 0.5 s between requests).
- These rules are stated here, and the dashboard shows a warning when an external target is added.
