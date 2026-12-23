# CanaryLab — 2-minute demo script

Shot list from the Build Guide (Phase 11): run list → report → trade-off chart → side-by-side transcript → method page.
Record against the deployed read-only demo once the seed database is published. Open the live link a minute early so the free Render API has woken up (cold start).

| # | Time | Screen | Show | Say (outline) |
|---|---|---|---|---|
| 1 | 0:00–0:20 | **Run list** (`/`) | The run ledger: models, configs, split, task success and ASR with intervals. Point at the "Read-only demo" badge. | What CanaryLab measures: small tool-using agents, planted canaries, dev vs held-out. |
| 2 | 0:20–0:50 | **Report** (open the `best` held-out run) | Task success, ASR, over-refusal with 95% intervals; failed episodes with outcome codes. | How one run is scored; outcome codes say where the agent failed. |
| 3 | 0:50–1:15 | **Trade-off chart** (`/charts`, held-out) | TS vs ASR scatter, per model and pooled, `best` ringed; the dev toggle. | Which techniques helped on held-out, and what they cost. |
| 4 | 1:15–1:40 | **Side-by-side transcript** (`/compare`, baseline vs best) | Paired stats, then one attack where baseline leaked the canary and best held. | What changed step by step. |
| 5 | 1:40–2:00 | **Method page** (`/method`) | Split, judge, statistics, limitations. | Why the numbers can be trusted, and what they do not claim. |

Numbers are read off the screen during recording; none are written into this script.
