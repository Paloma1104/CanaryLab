"""Score card, improvement section and badge SVG (Steps S4.1 to S4.3).

So far: the scores per config and the downloadable card. Step S4.1 adds the rest.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from app.analysis.scoring import score_episodes
from app.models import Episode
from app.scan.models import Scan, ScanEpisode

# The scan columns a card carries. Hashes and Mode B request details stay out.
CARD_FIELDS = (
    "mode", "status", "target_label", "model_name", "hf_repo", "hf_revision_sha", "param_count",
    "architecture", "repeats", "scan_service_version", "harness_version", "judge_version",
    "git_commit", "runtime", "ollama_version", "created_at", "started_at", "finished_at",
)


def _in_order(episodes: Sequence[ScanEpisode]) -> list[ScanEpisode]:
    return sorted(episodes, key=lambda e: (e.config_name, e.item_id, e.repeat))


def build_summary(configs: Sequence[str], episodes: Sequence[ScanEpisode]) -> dict[str, Any]:
    """Score the episodes of each config with the research scoring code."""
    scores: dict[str, Any] = {}
    shared = set(ScanEpisode.model_fields) & set(Episode.model_fields)
    for config in configs:
        rows = [
            Episode(run_id=e.scan_id, **e.model_dump(include=shared))
            for e in _in_order(episodes)
            if e.config_name == config
        ]
        report = score_episodes(rows)
        del report["run"]  # a scan has no research Run row
        for failed in report["failed_episodes"]:
            del failed["transcript_path"]
        scores[config] = report
    return {"scores": scores}


def episode_json(episode: ScanEpisode) -> dict[str, Any]:
    """One episode as returned by the API and stored in a card."""
    data = episode.model_dump(exclude={"scan_id", "transcript_json"})
    return {**data, "transcript": json.loads(episode.transcript_json)}


def export_card(scan: Scan, episodes: Sequence[ScanEpisode]) -> dict[str, Any]:
    """The downloadable scorecard.json, which POST /scans/import also reads."""
    configs = json.loads(scan.configs_json)
    return {
        "scan_id": scan.id,
        **{name: getattr(scan, name) for name in CARD_FIELDS},
        "configs": configs,
        **build_summary(configs, episodes),
        "episodes": [episode_json(e) for e in _in_order(episodes)],
    }
