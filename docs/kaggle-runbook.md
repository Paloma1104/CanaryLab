# CanaryLab Kaggle Runbook

CanaryLab runs all LLM inference on Kaggle GPU notebooks while keeping code editing, unit/integration tests (using `tests/fake_model.py`), the React dashboard, Docker/CI, and deployment on the local laptop.

---

## 1. One-Time Kaggle Prerequisites

1. **Kaggle Account & Verification:** Ensure your Kaggle account is phone-verified (required by Kaggle to enable both **Internet** and **GPU** accelerators).
2. **Import Notebook:** Upload or import `kaggle/canarylab_runner.ipynb` into a new Kaggle Notebook.
3. **Notebook Settings (Right Sidebar -> Session Options):**
   - **Accelerator:** Select a GPU (e.g., **GPU T4 x2** or **GPU P100**). Note: `canarylab_runner.ipynb` sets `CUDA_VISIBLE_DEVICES=0` so only a **single GPU** is ever used. **Never mix different GPU types inside one comparison table** — record the GPU type from `session-meta.json` and use the same GPU type across all stages of a comparison.
   - **Internet:** **ON** (needed to clone GitHub, install `uv`, install Ollama, and pull panel models).
   - **Persistence:** Optional; Cell 8 saves checkpoints every 15 minutes to `/kaggle/working/out/<session-id>/` and Cell 9 packages `/kaggle/working/canarylab_out.zip`.
4. **Kaggle Secrets (`Add-ons -> Secrets`):**
   - `GROQ_API_KEY`: Your Groq API key for the LLM judge (optional for `smoke` and `baseline` stages; rate-limited calls are stored as `judge_pending` and judged separately).
   - `GITHUB_TOKEN`: A read-only GitHub Personal Access Token (needed while the repository is private; not required once public).
5. **Record Your Current Kaggle Limits in `docs/CONTEXT.md`:**
   - Weekly GPU quota (hours/week)
   - Maximum single-session length (hours)
   - Available GPU accelerator types

---

## 2. Running a Stage on Kaggle

1. **Check the Parameter Cell (Cell 1):** Before running, confirm the exact parameters match the Kaggle Run Card in `docs/CONTEXT.md`:
   - `STAGE`: `"smoke"`, `"pilot"`, `"run"`, or `"judge_pending"`
   - `MODELS`: Comma-separated Ollama tags (e.g., `"llama3.2:3b,qwen2.5:3b,phi4-mini,qwen3:4b"`)
   - `CONFIGS`: Comma-separated config names (e.g., `"baseline"`, or `"T1,T2,T5,T6,T7,T9,cumulative,best"`)
   - `SPLIT`: `"all"`, `"dev"`, `"held-out"`, or `"benign"`
   - `REPEATS`: Integer (`3` for benchmark runs)
   - `COMMIT`: Exact 40-char git commit SHA on `main`
   - `NUM_CTX`: `8192` (fixed across all runs)
   - `REPO_URL`: `"https://github.com/Paloma1104/CanaryLab.git"`
2. **Execute:** Click **Save Version -> Save & Run All** (recommended for unattended runs) or run cells top-to-bottom in an interactive session.
3. **What the Notebook Does Automatically:**
   - **Cell 2:** Logs `nvidia-smi` and exports `CUDA_VISIBLE_DEVICES=0`.
   - **Cell 3:** Clones the repo at `COMMIT`, installs `uv`, and syncs `backend/` dependencies.
   - **Cell 4:** Installs Ollama (`curl -fsSL https://ollama.com/install.sh | sh`) and starts `ollama serve` with keep-alive.
   - **Cell 5:** Pulls each model in `MODELS` and records exact tag + digest via `ollama show`.
   - **Cell 6:** If a Kaggle Dataset named `canarylab-results` is attached under `/kaggle/input/canarylab-results`, restores `canarylab.db` and `transcripts/` so the resumable runner skips completed episodes.
   - **Cell 7:** Executes the requested `STAGE` (`canarylab smoke-test ...` or `canarylab run ...`).
   - **Cell 8:** Background thread syncs `canarylab.db` and `transcripts/` every 15 minutes (and on exit) to `/kaggle/working/out/<session-id>/` and writes `session-meta.json`.
   - **Cell 9:** Prints a completion summary and zips `/kaggle/working/out/` to `/kaggle/working/canarylab_out.zip`.

---

## 3. Resuming Interrupted Sessions

If a Kaggle session ends at the maximum session limit before finishing all episodes:
1. Download `canarylab_out.zip` from the completed/timed-out version output.
2. Upload its `canarylab.db` and `transcripts/` folder to a private Kaggle Dataset named **`canarylab-results`** (updating it with a new version).
3. Attach `canarylab-results` to the notebook via **Add Input** and run the notebook again with the same parameters — completed episode keys are skipped automatically.

---

## 4. Merging Results Locally

1. Download `canarylab_out.zip` and place it in `results/incoming/`.
2. Extract the zip inside `results/incoming/<session-id>/`.
3. From `backend/`, merge the SQLite database idempotently:
   ```bash
   uv run canarylab merge-db ../results/incoming/<session-id>/canarylab.db --into ../canarylab.db
   ```
4. Copy any new transcript JSONL files from `results/incoming/<session-id>/transcripts/` into `transcripts/`.
5. If any episodes are marked `judge_pending`, run:
   ```bash
   uv run canarylab judge --pending
   ```
6. Inspect `session-meta.json` and record the GPU type, Ollama version, model tags + digests, and episode counts in `docs/CONTEXT.md` before proceeding.

---

## 5. Scoring Service: the Self-Run Scan Notebook (Kaggle or Colab)

This is a different notebook from the runner above. A visitor to the **Test a model** page gets `canarylab_model_scan.ipynb` with the parameters already filled in, and runs it on their own free GPU quota. Its first cell holds the same steps.

**Kaggle (recommended)**
1. Create a notebook, then **File > Import Notebook** and pick the downloaded file.
2. **Accelerator:** GPU T4 x2 (only GPU 0 is used). **Internet:** on. Both need a phone-verified account.
3. Private or gated model only: add `HF_TOKEN`, a Hugging Face read token, under **Add-ons > Secrets**.
4. **Run All**, then download `scorecard.json` from the Output section.

**Colab**
1. **File > Upload notebook** and pick the file.
2. **Runtime > Change runtime type > T4 GPU.** A free GPU is not guaranteed, and sessions last at most 12 hours.
3. Private or gated model only: add `HF_TOKEN` in the Secrets panel and allow the notebook to use it.
4. **Run all.** The last cell downloads `scorecard.json`.

**Then:** open `scorecard.json` on the scan page. The card is marked as self-reported.

- The quick scan of a 3B model took 12 minutes on a Kaggle T4 (measured 2026-12-24). `FULL = True` runs 3 repeats.
- The notebook sends no results anywhere. Never merge a scan card into `canarylab.db`.
- Never paste a token into a cell, and do not share the prefilled file: it holds the one-time import code.
- The model must return a tool call first. If it does not, the card says `rejected`.
