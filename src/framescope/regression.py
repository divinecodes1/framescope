"""Compare a baseline and a candidate configuration and gate regression alerts.

A metric is flagged as a REGRESSION only if all three hold:
  1. the bootstrap CI of the relative change lies entirely on the "worse" side of zero,
  2. the Holm-adjusted p-value is below alpha, and
  3. the point estimate is at least ``min_effect_pct`` (practical significance; run-to-run
     noise on a quiet PC is typically 1-2%).
A change that is large but fails 1 or 2 is INCONCLUSIVE (collect more runs).
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict, dataclass
from typing import Callable, Iterable, Literal

import numpy as np

from . import metrics as M
from . import stats as S
from .ingest import Capture

Verdict = Literal["regression", "improvement", "no_change", "inconclusive"]


@dataclass
class Evidence:
    id: str
    scenario: str
    metric: str
    baseline: str
    candidate: str
    baseline_value: float
    candidate_value: float
    delta_pct: float
    ci_low: float
    ci_high: float
    p_value: float
    p_adj: float
    method: str
    n_baseline_runs: int
    n_candidate_runs: int
    verdict: Verdict
    baseline_capture_ids: list[str]
    candidate_capture_ids: list[str]

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class GateConfig:
    alpha: float = 0.05
    min_effect_pct: float = 2.0
    n_boot: int = S.DEFAULT_BOOT
    block: int = S.DEFAULT_BLOCK
    seed: int = 0


def _verdict(metric: str, est: S.DiffEstimate, p_adj: float, cfg: GateConfig) -> Verdict:
    higher_better = M.METRICS[metric]
    worse_sign = -1 if higher_better else 1
    point, lo, hi = est.delta_pct, est.ci_low, est.ci_high
    worse = point * worse_sign > 0
    ci_excludes_zero = (lo > 0) or (hi < 0)
    big = abs(point) >= cfg.min_effect_pct
    if ci_excludes_zero and p_adj < cfg.alpha and big:
        return "regression" if worse else "improvement"
    if big:
        return "inconclusive"
    return "no_change"


def compare_groups(base: list[Capture], cand: list[Capture], *, baseline_label: str,
                   candidate_label: str, scenario: str, cfg: GateConfig | None = None,
                   id_prefix: str = "E") -> list[Evidence]:
    cfg = cfg or GateConfig()
    if not base or not cand:
        return []
    base_m = [M.compute(c.frametimes_ms) for c in base]
    cand_m = [M.compute(c.frametimes_ms) for c in cand]
    run_level = min(len(base), len(cand)) >= S.MIN_RUNS
    base_ft = np.concatenate([c.frametimes_ms for c in base])
    cand_ft = np.concatenate([c.frametimes_ms for c in cand])

    estimates: dict[str, S.DiffEstimate] = {}
    def stutter_rate():
        return S.rate_diff(int(sum(m["stutters"] for m in base_m)), sum(m["duration_s"] for m in base_m) / 60,
                           int(sum(m["stutters"] for m in cand_m)), sum(m["duration_s"] for m in cand_m) / 60,
                           alpha=cfg.alpha)

    for metric in M.METRICS:
        if metric == "stutters_per_min" and not run_level:
            est = stutter_rate()
        elif run_level:
            try:
                est = S.run_level_diff(np.array([m[metric] for m in base_m]), np.array([m[metric] for m in cand_m]),
                                       n_boot=cfg.n_boot, alpha=cfg.alpha, seed=cfg.seed)
            except ValueError:
                if metric != "stutters_per_min":
                    raise
                est = stutter_rate()  # baseline runs have ~0 stutters: ratio of means is undefined
        else:
            est = S.frame_level_diff(base_ft, cand_ft, M.fast_metric(metric), block=cfg.block,
                                     n_boot=cfg.n_boot, alpha=cfg.alpha, seed=cfg.seed)
        estimates[metric] = est

    p_adj = S.holm([e.p_value for e in estimates.values()])
    out = []
    for (metric, est), padj in zip(estimates.items(), p_adj):
        bv = float(np.mean([m[metric] for m in base_m])) if run_level else M.compute(base_ft)[metric]
        cv = float(np.mean([m[metric] for m in cand_m])) if run_level else M.compute(cand_ft)[metric]
        out.append(Evidence(
            id=f"{id_prefix}-{metric}", scenario=scenario, metric=metric,
            baseline=baseline_label, candidate=candidate_label,
            baseline_value=round(bv, 3), candidate_value=round(cv, 3),
            delta_pct=round(est.delta_pct, 2), ci_low=round(est.ci_low, 2), ci_high=round(est.ci_high, 2),
            p_value=est.p_value, p_adj=padj, method=est.method,
            n_baseline_runs=len(base), n_candidate_runs=len(cand),
            verdict=_verdict(metric, est, padj, cfg),
            baseline_capture_ids=[c.id for c in base], candidate_capture_ids=[c.id for c in cand],
        ))
    return out


def compare(captures: Iterable[Capture], *, field: str, baseline: str, candidate: str,
            cfg: GateConfig | None = None, where: Callable[[Capture], bool] | None = None) -> list[Evidence]:
    """Compare ``field`` (driver / patch / preset ...) = baseline vs candidate within each scenario."""
    groups: dict[str, dict[str, list[Capture]]] = defaultdict(lambda: defaultdict(list))
    for c in captures:
        if where and not where(c):
            continue
        val = str(getattr(c.meta, field))
        if val in (baseline, candidate):
            scenario = _scenario_excluding(c, field)
            groups[scenario][val].append(c)
    evidence: list[Evidence] = []
    for i, (scenario, by_val) in enumerate(sorted(groups.items())):
        evidence += compare_groups(by_val.get(baseline, []), by_val.get(candidate, []),
                                   baseline_label=f"{field}={baseline}", candidate_label=f"{field}={candidate}",
                                   scenario=scenario, cfg=cfg, id_prefix=f"S{i + 1}")
    return evidence


def _scenario_excluding(c: Capture, field: str) -> str:
    keys = ["game", "driver", "patch", "preset", "resolution", "gpu"]
    return " | ".join(f"{k}={getattr(c.meta, k)}" for k in keys if k != field)


def version_key(v: str):
    """Sort '565.90' < '566.14' < '572.16' numerically, fall back to string."""
    parts = []
    for p in str(v).replace("-", ".").split("."):
        parts.append((0, int(p), "") if p.isdigit() else (1, 0, p))
    return parts


def trend(captures: Iterable[Capture], *, field: str = "driver", metric: str = "low_1pct_fps") -> dict[str, dict]:
    """Per-scenario metric series ordered by ``field`` with PELT change points."""
    series: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    for c in captures:
        series[_scenario_excluding(c, field)][str(getattr(c.meta, field))].append(M.compute(c.frametimes_ms)[metric])
    out = {}
    for scenario, by_val in series.items():
        order = sorted(by_val, key=version_key)
        flat = [(v, x) for v in order for x in by_val[v]]
        bounds = list(np.cumsum([len(by_val[v]) for v in order])[:-1])
        within = [np.var(by_val[v], ddof=1) for v in order if len(by_val[v]) > 1]
        sigma = float(np.sqrt(np.mean(within))) if within else None
        cps = S.pelt(np.array([x for _, x in flat]), min_size=2, boundaries=bounds, sigma=sigma)             if len(flat) >= 4 else []
        out[scenario] = {
            "points": [{field: v, "mean": float(np.mean(by_val[v])), "runs": by_val[v]} for v in order],
            "change_points": sorted({flat[i][0] for i in cps}),
        }
    return out
