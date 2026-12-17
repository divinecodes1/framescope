"""LLM-written regression summary as structured JSON, with every claim tied to evidence.

The model only sees the evidence table (never raw frames) and must cite evidence ids.
After generation we *verify* the output instead of trusting it:
  * every cited id must exist,
  * every percentage quoted in a claim must match a cited evidence row's delta (±0.15 pp),
  * a claim may not call something a regression unless a cited row's verdict is "regression".
Claims failing a check are kept but marked ``grounded=False`` so the dashboard can show it.

Without credentials (or with FRAMESCOPE_LLM=offline) a deterministic template summary is produced.
"""

from __future__ import annotations

import json
import logging
import os
import re
from typing import Literal

from pydantic import BaseModel, Field

from .regression import Evidence

log = logging.getLogger(__name__)

MODEL = os.getenv("FRAMESCOPE_MODEL", "claude-opus-5-5")


class Claim(BaseModel):
    statement: str = Field(description="One sentence. Quote numbers exactly as in the evidence rows.")
    evidence_ids: list[str] = Field(description="Ids of the evidence rows that support this statement.")
    severity: Literal["high", "medium", "low", "info"]


class LLMSummary(BaseModel):
    headline: str
    claims: list[Claim]
    recommended_actions: list[str]
    caveats: list[str]


class CheckedClaim(Claim):
    grounded: bool = True
    problems: list[str] = Field(default_factory=list)


class RegressionSummary(BaseModel):
    headline: str
    claims: list[CheckedClaim]
    recommended_actions: list[str]
    caveats: list[str]
    generated_by: str
    grounding_rate: float


SYSTEM = """You are a performance analyst in a GPU driver test lab. You receive a table of
statistically tested comparisons between a baseline and a candidate configuration.
Write a short summary for engineers.

Rules:
- Only state what the evidence rows say. Every claim must cite the ids of the rows it uses.
- Quote percentages exactly as given in delta_pct (e.g. -7.41%), with the sign.
- Call something a regression only if a cited row has verdict "regression".
  Rows with verdict "inconclusive" mean "large but not statistically established": say more runs are needed.
- Prefer frame-pacing metrics (1%/0.1% lows, p99 frametime, stutters) over average FPS when they disagree.
- 3-6 claims. Severity: high = regression >= 10% on a low/p99/stutter metric, medium = other regressions,
  low = inconclusive, info = improvements / no change.
- Caveats: mention method limits shown in the rows (e.g. few runs, frame-level bootstrap)."""


def _evidence_table(evidence: list[Evidence]) -> str:
    keep = ("id", "scenario", "metric", "baseline", "candidate", "baseline_value", "candidate_value",
            "delta_pct", "ci_low", "ci_high", "p_adj", "verdict", "n_baseline_runs", "n_candidate_runs", "method")
    rows = [{k: e.to_dict()[k] for k in keep} for e in evidence]
    for r in rows:
        r["p_adj"] = float(f"{r['p_adj']:.3g}")
    return json.dumps(rows, indent=1)


_PCT = re.compile(r"([+-]?\d+(?:\.\d+)?)\s*%(?!\s*low)")  # "1% low"/"0.1% low" are metric names


def verify(summary: LLMSummary, evidence: list[Evidence], generated_by: str) -> RegressionSummary:
    by_id = {e.id: e for e in evidence}
    checked = []
    for c in summary.claims:
        problems = []
        cited = [by_id[i] for i in c.evidence_ids if i in by_id]
        unknown = [i for i in c.evidence_ids if i not in by_id]
        if unknown:
            problems.append(f"unknown evidence ids: {unknown}")
        if not c.evidence_ids:
            problems.append("no evidence cited")
        allowed = {abs(e.delta_pct) for e in cited} | {abs(e.ci_low) for e in cited} | {abs(e.ci_high) for e in cited}
        for num in _PCT.findall(c.statement):
            if not any(abs(abs(float(num)) - a) <= 0.15 for a in allowed):
                problems.append(f"{num}% not found in cited evidence")
        if re.search(r"\bregress", c.statement, re.I) and not re.search(r"\bno regression", c.statement, re.I) \
                and cited and not any(e.verdict == "regression" for e in cited):
            problems.append("says regression but no cited row has verdict=regression")
        checked.append(CheckedClaim(**c.model_dump(), grounded=not problems, problems=problems))
    rate = sum(c.grounded for c in checked) / len(checked) if checked else 1.0
    return RegressionSummary(headline=summary.headline, claims=checked,
                             recommended_actions=summary.recommended_actions, caveats=summary.caveats,
                             generated_by=generated_by, grounding_rate=round(rate, 3))


def template_summary(evidence: list[Evidence]) -> LLMSummary:
    regs = sorted([e for e in evidence if e.verdict == "regression"], key=lambda e: e.delta_pct)
    inc = [e for e in evidence if e.verdict == "inconclusive"]
    imps = [e for e in evidence if e.verdict == "improvement"]
    claims = []
    for e in regs[:4]:
        sev = "high" if abs(e.delta_pct) >= 10 and e.metric != "avg_fps" else "medium"
        claims.append(Claim(statement=f"{e.metric} regressed {e.delta_pct:+.2f}% ({e.baseline} -> {e.candidate}, "
                                      f"{e.scenario}).", evidence_ids=[e.id], severity=sev))
    for e in inc[:2]:
        claims.append(Claim(statement=f"{e.metric} changed {e.delta_pct:+.2f}% but is not statistically established "
                                      f"({e.scenario}); more runs needed.", evidence_ids=[e.id], severity="low"))
    for e in imps[:2]:
        claims.append(Claim(statement=f"{e.metric} improved {e.delta_pct:+.2f}% ({e.scenario}).",
                            evidence_ids=[e.id], severity="info"))
    headline = (f"{len(regs)} statistically gated regression(s) across "
                f"{len({e.scenario for e in regs})} scenario(s)" if regs else "No statistically gated regressions")
    caveats = sorted({e.method for e in evidence if "frame-level" in e.method or "block" in e.method or "n<5" in e.method})
    return LLMSummary(headline=headline, claims=claims,
                      recommended_actions=(["Bisect between the baseline and candidate builds for the flagged scenarios"]
                                           if regs else []) + (["Re-run inconclusive scenarios with >=5 runs per side"] if inc else []),
                      caveats=caveats)


def _llm_mode() -> str:
    return os.getenv("FRAMESCOPE_LLM", "auto").lower()


def summarize(evidence: list[Evidence]) -> RegressionSummary:
    if not evidence:
        return verify(LLMSummary(headline="No comparable captures", claims=[], recommended_actions=[], caveats=[]),
                      evidence, "template")
    if _llm_mode() != "offline":
        try:
            return verify(_claude_summary(evidence), evidence, MODEL)
        except Exception as exc:  # noqa: BLE001 - degrade to template, never lose the analysis
            if _llm_mode() == "claude":
                raise
            log.warning("LLM summary unavailable (%s: %s); using template", type(exc).__name__, exc)
    return verify(template_summary(evidence), evidence, "template")


def _claude_summary(evidence: list[Evidence]) -> LLMSummary:
    import anthropic

    client = anthropic.Anthropic()
    resp = client.beta.messages.parse(
        model=MODEL,
        max_tokens=16000,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",  # re-run on a fallback model if the request is declined
        output_config={"effort": "medium"},
        system=SYSTEM,
        messages=[{"role": "user", "content": "Evidence rows:\n" + _evidence_table(evidence)}],
        output_format=LLMSummary,
    )
    if resp.stop_reason == "refusal":
        raise RuntimeError("model declined the request")
    if resp.parsed_output is None:
        raise RuntimeError(f"no parsed output (stop_reason={resp.stop_reason})")
    return resp.parsed_output
