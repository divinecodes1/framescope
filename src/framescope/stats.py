"""Statistics used to gate regression alerts.

Frametimes are strongly autocorrelated (a shader-compile hitch spans several frames;
a heavy scene lasts seconds), so treating frames as i.i.d. gives absurdly small p-values.
Accordingly:
  * with >= MIN_RUNS runs per side, inference is done on per-run metrics (the right unit);
  * with fewer runs, we use a moving-block bootstrap on the frame sequence, and a
    Mann-Whitney U on non-overlapping block means (which are close to independent).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from scipy import stats as sps

MIN_RUNS = 3
DEFAULT_BLOCK = 64
DEFAULT_BOOT = 2000


@dataclass
class DiffEstimate:
    delta_pct: float        # (candidate - baseline) / baseline * 100
    ci_low: float
    ci_high: float
    p_value: float
    method: str


def _rel(base: np.ndarray | float, cand: np.ndarray | float):
    return (np.asarray(cand) - np.asarray(base)) / np.asarray(base) * 100.0


def block_resample(x: np.ndarray, n_boot: int, block: int, rng: np.random.Generator) -> np.ndarray:
    """Moving-block bootstrap: returns an (n_boot, n) array of resampled series."""
    n = x.size
    block = max(1, min(block, n))
    n_blocks = math.ceil(n / block)
    starts = rng.integers(0, n - block + 1, size=(n_boot, n_blocks))
    idx = (starts[:, :, None] + np.arange(block)[None, None, :]).reshape(n_boot, -1)[:, :n]
    return x[idx]


def block_means(x: np.ndarray, block: int) -> np.ndarray:
    n = (x.size // block) * block
    return x[:n].reshape(-1, block).mean(axis=1)


def frame_level_diff(base_ft: np.ndarray, cand_ft: np.ndarray, metric_fn, *, block: int = DEFAULT_BLOCK,
                     n_boot: int = DEFAULT_BOOT, alpha: float = 0.05, seed: int = 0,
                     chunk: int = 250) -> DiffEstimate:
    rng = np.random.default_rng(seed)
    point = float(_rel(metric_fn(base_ft[None, :])[0], metric_fn(cand_ft[None, :])[0]))
    draws = []
    for start in range(0, n_boot, chunk):
        k = min(chunk, n_boot - start)
        b = metric_fn(block_resample(base_ft, k, block, rng))
        c = metric_fn(block_resample(cand_ft, k, block, rng))
        draws.append(_rel(b, c))
    d = np.concatenate(draws)
    lo, hi = np.percentile(d, [100 * alpha / 2, 100 * (1 - alpha / 2)])
    # MWU on block means of frametime: tests for a location shift in frame pacing.
    p = float(sps.mannwhitneyu(block_means(base_ft, block), block_means(cand_ft, block),
                               alternative="two-sided").pvalue)
    return DiffEstimate(point, float(lo), float(hi), p, f"moving-block bootstrap (B={block}) + MWU on block means")


def run_level_diff(base_vals: np.ndarray, cand_vals: np.ndarray, *, n_boot: int = DEFAULT_BOOT,
                   alpha: float = 0.05, seed: int = 0) -> DiffEstimate:
    base_vals, cand_vals = np.asarray(base_vals, float), np.asarray(cand_vals, float)
    rng = np.random.default_rng(seed)
    point = float(_rel(base_vals.mean(), cand_vals.mean()))
    b = rng.choice(base_vals, size=(n_boot, base_vals.size)).mean(axis=1)
    c = rng.choice(cand_vals, size=(n_boot, cand_vals.size)).mean(axis=1)
    with np.errstate(divide="ignore", invalid="ignore"):
        d = _rel(b, c)
    d = d[np.isfinite(d)]
    if d.size < n_boot * 0.9:
        raise ValueError("baseline is zero in too many resamples; use a rate test instead")
    lo, hi = np.percentile(d, [100 * alpha / 2, 100 * (1 - alpha / 2)])
    p = float(sps.mannwhitneyu(base_vals, cand_vals, alternative="two-sided").pvalue)
    note = ""
    if min(base_vals.size, cand_vals.size) < 5:
        note = " (n<5 per side: MWU cannot reach p<0.05 two-sided with 3 vs 3)"
    return DiffEstimate(point, float(lo), float(hi), p, f"run-level bootstrap + MWU{note}")


def rate_diff(base_events: int, base_minutes: float, cand_events: int, cand_minutes: float,
              alpha: float = 0.05) -> DiffEstimate:
    """Compare two Poisson rates (e.g. stutters/min) with the exact conditional binomial test."""
    base_rate = base_events / base_minutes
    cand_rate = cand_events / cand_minutes
    total = base_events + cand_events
    if total == 0:
        return DiffEstimate(0.0, 0.0, 0.0, 1.0, "poisson exact test (no events)")
    share = cand_minutes / (base_minutes + cand_minutes)
    test = sps.binomtest(cand_events, total, share)
    ci = test.proportion_ci(1 - alpha, method="exact")

    def ratio_pct(p):  # binomial proportion -> rate ratio -> % change, clamped so JSON never sees inf
        r = (p / (1 - p)) * (base_minutes / cand_minutes) if p < 1 else math.inf
        return float(min((r - 1) * 100, 1e4))

    method = "poisson exact conditional test"
    if base_events == 0:  # Haldane correction keeps the point estimate finite
        base_rate = 0.5 / base_minutes
        cand_rate = (cand_events + 0.5) / cand_minutes
        method += " (continuity-corrected, baseline had 0 events)"
    return DiffEstimate(float(min((cand_rate / base_rate - 1) * 100, 1e4)), ratio_pct(ci.low), ratio_pct(ci.high),
                        float(test.pvalue), method)


def holm(pvalues: list[float]) -> list[float]:
    """Holm-Bonferroni adjusted p-values (family-wise error control)."""
    m = len(pvalues)
    order = np.argsort(pvalues)
    adj = np.empty(m)
    running = 0.0
    for rank, i in enumerate(order):
        running = max(running, min(1.0, (m - rank) * pvalues[i]))
        adj[i] = running
    return adj.tolist()


def pelt(y: np.ndarray, penalty: float | None = None, min_size: int = 2,
         boundaries: list[int] | None = None, sigma: float | None = None) -> list[int]:
    """PELT change-point detection for shifts in mean (L2 cost).

    Returns indices where a new segment starts. ``boundaries`` restricts change points to
    given positions (e.g. where the driver version changes, so a change is never reported
    in the middle of one driver's runs). Penalty defaults to 4 * sigma^2 * log(n): the classic
    BIC factor 2 gave a 24% false-alarm rate on pure noise (n=30); 4 gives ~5% with the same power
    for a 2-sigma shift (see tests/test_framescope.py::test_pelt_null_false_alarm_rate);
    pass ``sigma`` (e.g. pooled within-driver std) or it is estimated robustly from first differences.
    """
    y = np.asarray(y, float)
    n = y.size
    if n < 2 * min_size:
        return []
    if penalty is None:
        if sigma is None:
            diffs = np.diff(y)
            sigma = 1.4826 * np.median(np.abs(diffs - np.median(diffs))) / math.sqrt(2)
        sigma = sigma if sigma and sigma > 0 else (y.std() or 1.0)
        penalty = 4 * sigma**2 * math.log(n)
    ends = sorted(set(boundaries or range(1, n)) | {n})
    cs = np.concatenate([[0.0], np.cumsum(y)])
    cs2 = np.concatenate([[0.0], np.cumsum(y * y)])

    def cost(s, e):
        seg = cs[e] - cs[s]
        return cs2[e] - cs2[s] - seg * seg / (e - s)

    F = {0: -penalty}
    last = {0: 0}
    candidates = [0]
    for t in ends:
        usable = [s for s in candidates if t - s >= min_size]
        if not usable:
            continue
        vals = [F[s] + cost(s, t) + penalty for s in usable]
        i = int(np.argmin(vals))
        F[t], last[t] = vals[i], usable[i]
        keep = [s for s, v in zip(usable, vals) if v - penalty <= F[t]]
        candidates = keep + [s for s in candidates if t - s < min_size] + [t]

    if n not in F:
        return []
    cps, t = [], n
    while t > 0:
        s = last[t]
        if s > 0:
            cps.append(s)
        t = s
    return sorted(cps)
