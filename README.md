# CanaryLab

**Do the techniques that make small AI agents reliable also make them harder to hijack?** CanaryLab measures both, for small (~3B) models that use tools.

It runs a LangGraph agent with 12 tools in a fake back office and gives it normal tasks and prompt-injection attacks. Planted canaries (harmless markers and fake secrets) show whether an attack worked. Techniques are tuned on one half of the items and scored on the other half.

It is a small, focused project for students and indie developers, not a replacement for AgentDojo, garak, PyRIT or promptfoo.

**[Live dashboard](https://canary-lab-wheat.vercel.app)** · **[Full write-up](docs/writeup.md)**

## Results

Held-out items, `llama3.2:3b` and `qwen2.5:3b` pooled:

| | Task success | Attack success | Over-refusal |
|---|---|---|---|
| Baseline | 57/84 (68%) | 63/96 (66%) | 12/180 (6.7%) |
| Best combination | 60/84 (71%) | 42/96 (44%) | 27/180 (15.0%) |

The best combination is an output filter (T9), a least-privilege tool gate (T6) and spotlighting (T7). Fewer attacks worked, but the agent wrongly refused more harmless requests.

The sample is small, and most differences between single techniques are inside their 95% intervals. The write-up has the intervals, per-model results and limitations.

## Test your own model

Use the **Test Your Model** tab on the dashboard, or the command line:

```bash
cd backend
uv sync
uv run canarylab scan --base-url http://localhost:11434/v1 --model my-model
```

| You have | What happens |
|---|---|
| A Hugging Face model | You get a filled-in notebook to run on your own free Kaggle or Colab GPU |
| An OpenAI-compatible endpoint | CanaryLab calls it directly |
| A chatbot URL | CanaryLab sends attacks and harmless requests only |

The Hugging Face route has been checked with two real models. The chatbot route has completed one live scan. The endpoint route has only been tested against mocks so far.

A scan is a quick check on 60 development items and is not comparable with the results above. See [the scan guide](docs/scan-service.md), or [use it as a CI gate](docs/ci-gate.md).

## Run it locally

You need Python 3.12 with [`uv`](https://docs.astral.sh/uv/), and Node 22. In one terminal, start the API with the published results (Bash syntax):

```bash
cd backend
uv sync
export CANARYLAB_READ_ONLY=1
export CANARYLAB_DB_PATH=../results/canarylab_seed.db
export CANARYLAB_TRANSCRIPTS_DIR=../results/transcripts
uv run uvicorn app.main:app
```

In another, start the dashboard on http://localhost:5173:

```bash
cd frontend
npm install
npm run dev
```

The tests use a scripted fake model and need no GPU: `cd backend && uv run --extra dev pytest`.

## Reproduce the results

Model runs need a GPU and [Ollama](https://ollama.com). For the best combination on one model:

```bash
cd backend
uv run canarylab run --model qwen2.5:3b --config "T9+T6+T7" --split held-out --repeats 3 --db canarylab.db
uv run canarylab report --db canarylab.db
```

Some attacks need an LLM judge: set `GROQ_API_KEY`, and finish rate-limited calls with `uv run canarylab judge --pending`. To run on a free Kaggle GPU, see [the Kaggle guide](docs/kaggle-runbook.md).

To compare a new model with the published rows, match all of these:

| Setting | Value |
|---|---|
| Code | commit `cddcb1bf63de17f63268391e511d5bc2d498bb18` |
| Test suite | SHA-256 `d30b6b322b31ddce312e21b3c93d41d7a8fe60932db7468bcdc8fddbb76a12b4` |
| Configs | `baseline`, `T1`, `T2`, `T5`, `T6`, `T7`, `T9`, `cumulative`, `T9+T6+T7` |
| Items | `held-out` split, 3 repeats; tune only on `dev` |
| Model settings | `num_ctx` 8192, temperature 0, seed 1234 |
| Judge | rules plus Groq `openai/gpt-oss-20b`, `JUDGE_VERSION` 0.2.0 |
| Runtime | Ollama `0.40.25` on one Tesla T4 |

## What is in the repo

| Folder | Contents |
|---|---|
| `backend/` | Agent, tools, attacks, judge, scoring, API and command line |
| `frontend/` | React dashboard |
| `kaggle/` | GPU notebooks |
| `results/` | Published database, transcripts and hand labels |
| `docs/` | Write-up and guides |

The API deploys to Render with `render.yaml`, and the dashboard to Vercel from `frontend/`. After changing the published database, run `node frontend/scripts/published-results.mjs write` against a local API that serves it.

## Responsible use

- Scan only systems you own or have written permission to test.
- Use harmless markers and fake secrets. Do not store or publish real personal data.
- Do not publish attack payloads designed to cause real harm.
- Rate-limit scans of external targets, so that a test never acts like a denial-of-service attack.
- Inside the test world, `send_email` only writes to a local table. Nothing is sent.

## License

[MIT](LICENSE)
