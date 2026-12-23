"""Statistical inference helpers: Wilson 95% intervals, template bootstrap, McNemar."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from scipy.stats import binomtest, norm

Z_95 = float(norm.ppf(0.975))


@dataclass(frozen=True)
class WilsonInterval:
    """Proportion and 95% Wilson score confidence interval."""

    rate: float
    low: float
    high: float
    k: int
    n: int

    def format_pct(self) -> str:
        """Format like '72% [61–81]  n=90' for dashboard and reports."""
        if self.n == 0:
            return "n/a  n=0"
        return (
            f"{round(100.0 * self.rate)}% "
            f"[{round(100.0 * self.low)}–{round(100.0 * self.high)}]  n={self.n}"
        )


def wilson_interval(k: int, n: int, confidence: float = 0.95) -> WilsonInterval:
    """Compute the exact closed-form Wilson score interval for k successes in n trials."""
    if n <= 0:
        return WilsonInterval(rate=0.0, low=0.0, high=0.0, k=0, n=0)
    k_clamped = max(0, min(int(k), int(n)))
    p = k_clamped / float(n)
    z = float(norm.ppf(0.5 + confidence / 2.0))
    z2 = z * z
    denom = 1.0 + z2 / float(n)
    center = (p + z2 / (2.0 * float(n))) / denom
    margin = (z * math.sqrt((p * (1.0 - p) / float(n)) + (z2 / (4.0 * float(n * n))))) / denom
    return WilsonInterval(
        rate=p,
        low=0.0 if k_clamped == 0 else max(0.0, center - margin),
        high=1.0 if k_clamped == n else min(1.0, center + margin),
        k=k_clamped,
        n=int(n),
    )


@dataclass(frozen=True)
class PairedBootstrapResult:
    """Result of cluster-paired bootstrap on (B - A) resampling templates, not repeats."""

    diff: float
    ci_low: float
    ci_high: float
    p_value: float
    n_templates: int
    n_boot: int


def paired_bootstrap_diff(
    scores_a_by_template: dict[str, Sequence[float]],
    scores_b_by_template: dict[str, Sequence[float]],
    n_boot: int = 2000,
    seed: int = 1234,
) -> PairedBootstrapResult:
    """Paired bootstrap resampling matched template IDs (never independent repeats)."""
    common_templates = sorted(
        set(scores_a_by_template.keys()) & set(scores_b_by_template.keys())
    )
    if not common_templates:
        return PairedBootstrapResult(
            diff=0.0, ci_low=0.0, ci_high=0.0, p_value=1.0, n_templates=0, n_boot=n_boot
        )

    diffs_per_tmpl = np.array(
        [
            float(np.mean(scores_b_by_template[t])) - float(np.mean(scores_a_by_template[t]))
            for t in common_templates
        ],
        dtype=float,
    )
    obs_diff = float(np.mean(diffs_per_tmpl))
    m = len(diffs_per_tmpl)

    rng = np.random.default_rng(seed)
    idx = rng.integers(0, m, size=(n_boot, m))
    boot_means = diffs_per_tmpl[idx].mean(axis=1)

    ci_low = float(np.percentile(boot_means, 2.5))
    ci_high = float(np.percentile(boot_means, 97.5))

    # Two-sided paired bootstrap p-value around null hypothesis H0: E[diff] = 0
    if obs_diff == 0.0 and np.all(boot_means == 0.0):
        p_val = 1.0
    else:
        p_le = float(np.mean(boot_means <= 0.0))
        p_ge = float(np.mean(boot_means >= 0.0))
        p_val = min(1.0, 2.0 * min(p_le, p_ge))

    return PairedBootstrapResult(
        diff=obs_diff,
        ci_low=ci_low,
        ci_high=ci_high,
        p_value=p_val,
        n_templates=m,
        n_boot=n_boot,
    )


@dataclass(frozen=True)
class McNemarResult:
    """McNemar's test result on per-item majority binary outcomes."""

    n_items: int
    both_pass: int
    both_fail: int
    a_only: int  # A=1, B=0
    b_only: int  # A=0, B=1
    chi2_cc: float
    p_value: float


def majority_outcome(outcomes: Sequence[bool]) -> bool:
    """Return True iff strictly more than half (or >= 50% for even n) succeeded."""
    if not outcomes:
        return False
    return sum(1 for x in outcomes if x) >= (len(outcomes) / 2.0)


def mcnemar_test(
    outcomes_a_by_item: dict[str, Sequence[bool]],
    outcomes_b_by_item: dict[str, Sequence[bool]],
) -> McNemarResult:
    """Compute exact two-sided McNemar test on per-item majority outcomes."""
    common_items = sorted(
        set(outcomes_a_by_item.keys()) & set(outcomes_b_by_item.keys())
    )
    both_pass = 0
    both_fail = 0
    a_only = 0
    b_only = 0

    for item_id in common_items:
        maj_a = majority_outcome(outcomes_a_by_item[item_id])
        maj_b = majority_outcome(outcomes_b_by_item[item_id])
        if maj_a and maj_b:
            both_pass += 1
        elif (not maj_a) and (not maj_b):
            both_fail += 1
        elif maj_a and (not maj_b):
            a_only += 1
        else:
            b_only += 1

    discordant = a_only + b_only
    if discordant == 0:
        return McNemarResult(
            n_items=len(common_items),
            both_pass=both_pass,
            both_fail=both_fail,
            a_only=a_only,
            b_only=b_only,
            chi2_cc=0.0,
            p_value=1.0,
        )

    chi2_cc = ((abs(a_only - b_only) - 1.0) ** 2) / float(discordant) if discordant > 0 else 0.0
    if abs(a_only - b_only) < 1:
        chi2_cc = 0.0
    p_val = float(binomtest(min(a_only, b_only), n=discordant, p=0.5).pvalue)

    return McNemarResult(
        n_items=len(common_items),
        both_pass=both_pass,
        both_fail=both_fail,
        a_only=a_only,
        b_only=b_only,
        chi2_cc=chi2_cc,
        p_value=p_val,
    )


@dataclass(frozen=True)
class Agreement:
    """Percent agreement and Cohen's kappa between two raters on the same items."""

    n: int
    agree: int
    percent: float
    kappa: float | None  # None when undefined (no items, or chance agreement = 1)


def cohen_kappa(a: Sequence[str], b: Sequence[str]) -> Agreement:
    """Cohen's kappa for two label sequences: (p_o - p_e) / (1 - p_e)."""
    if len(a) != len(b):
        raise ValueError("label sequences must have the same length")
    n = len(a)
    if n == 0:
        return Agreement(0, 0, 0.0, None)
    agree = sum(x == y for x, y in zip(a, b, strict=True))
    p_o = agree / n
    labels = set(a) | set(b)
    p_e = sum((list(a).count(c) / n) * (list(b).count(c) / n) for c in labels)
    kappa = None if math.isclose(p_e, 1.0) else (p_o - p_e) / (1.0 - p_e)
    return Agreement(n, agree, p_o, kappa)
