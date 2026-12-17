import json
import os

import numpy as np
import pytest

os.environ["FRAMESCOPE_LLM"] = "offline"

from framescope import metrics as M  # noqa: E402
from framescope import regression as R  # noqa: E402
from framescope import stats as S  # noqa: E402
from framescope import summary as SM  # noqa: E402
from framescope import synth  # noqa: E402
from framescope.ingest import Capture, CaptureMeta, IngestError, read_capture  # noqa: E402


def cap(ft, driver="1.0", run=1, game="g"):
    ft = np.asarray(ft, float)
    return Capture(id=f"{driver}-{run}", path="", meta=CaptureMeta(game=game, driver=driver, run=run),
                   frametimes_ms=ft, t_s=np.cumsum(ft) / 1000)


# ---------- metrics ----------

def test_avg_fps_is_frames_over_time_not_mean_of_fps():
    ft = np.array([10.0] * 90 + [100.0] * 10)  # 1.9 s, 100 frames
    assert M.compute(ft)["avg_fps"] == pytest.approx(100 / 1.9)


def test_lows_and_p99():
    ft = np.full(1000, 10.0)
    ft[:10] = 50.0  # worst 1% = 10 frames of 50 ms
    m = M.compute(ft)
    assert m["low_1pct_fps"] == pytest.approx(20.0)
    assert m["low_01pct_fps"] == pytest.approx(20.0)
    assert m["p99_ft_ms"] <= 50.0


def test_stutter_detection_ignores_smooth_slowdowns():
    ft = np.concatenate([np.full(500, 8.0), np.full(500, 16.0)])  # scene change, not stutter
    assert M.compute(ft)["stutters"] == 0
    ft[700] = 60.0
    assert M.compute(ft)["stutters"] == 1


def test_fast_metric_matches_compute():
    rng = np.random.default_rng(1)
    ft = rng.lognormal(2.5, 0.2, 5000)
    ref = M.compute(ft)
    for name in ("avg_fps", "low_1pct_fps", "low_01pct_fps", "p99_ft_ms"):
        assert M.fast_metric(name)(ft[None, :])[0] == pytest.approx(ref[name])


# ---------- statistics ----------

def test_holm():
    assert S.holm([0.01, 0.04, 0.03]) == pytest.approx([0.03, 0.06, 0.06])


def test_pelt_finds_single_shift():
    y = np.r_[np.full(10, 100.0), np.full(10, 90.0)] + np.random.default_rng(0).normal(0, 1, 20)
    assert S.pelt(y) == [10]


def test_pelt_null_false_alarm_rate():
    fp = sum(bool(S.pelt(np.random.default_rng(s).normal(0, 1, 30))) for s in range(200))
    assert fp / 200 <= 0.08


def test_pelt_respects_boundaries():
    y = np.r_[np.full(10, 100.0), np.full(10, 90.0)] + np.random.default_rng(0).normal(0, 1, 20)
    assert S.pelt(y, boundaries=[5, 15]) in ([5], [15], [5, 15])
    assert S.pelt(np.full(12, 5.0) + np.random.default_rng(1).normal(0, 1, 12)) == []


def test_rate_diff_detects_tripled_stutters():
    est = S.rate_diff(10, 10.0, 30, 10.0)
    assert est.delta_pct == pytest.approx(200.0)
    assert est.p_value < 0.01 and est.ci_low > 0


def test_false_positive_rate_is_controlled():
    """Same generator for both sides -> the gate should almost never fire."""
    rng = np.random.default_rng(123)
    fired = 0
    trials = 20
    for t in range(trials):
        base = [cap(synth.frametimes(100, 20, rng), "a", r) for r in range(5)]
        cand = [cap(synth.frametimes(100, 20, rng), "b", r) for r in range(5)]
        ev = R.compare_groups(base, cand, baseline_label="a", candidate_label="b", scenario="s",
                              cfg=R.GateConfig(n_boot=500, seed=t))
        fired += any(e.verdict in ("regression", "improvement") for e in ev)
    assert fired <= 2


def test_detects_injected_regression_run_level():
    rng = np.random.default_rng(5)
    base = [cap(synth.frametimes(100, 30, rng), "a", r) for r in range(5)]
    cand = [cap(synth.frametimes(100, 30, rng, hitch_rate_per_min=20, throughput_scale=0.95), "b", r) for r in range(5)]
    ev = {e.metric: e for e in R.compare_groups(base, cand, baseline_label="a", candidate_label="b", scenario="s",
                                                cfg=R.GateConfig(n_boot=1000))}
    assert ev["avg_fps"].verdict == "regression"
    assert ev["stutters_per_min"].verdict == "regression"
    assert "run-level" in ev["avg_fps"].method


def test_single_run_uses_block_bootstrap():
    rng = np.random.default_rng(9)
    base = [cap(synth.frametimes(100, 60, rng), "a")]
    cand = [cap(synth.frametimes(100, 60, rng, throughput_scale=0.85), "b")]
    ev = {e.metric: e for e in R.compare_groups(base, cand, baseline_label="a", candidate_label="b", scenario="s",
                                                cfg=R.GateConfig(n_boot=500))}
    assert "block bootstrap" in ev["avg_fps"].method
    assert ev["avg_fps"].verdict == "regression"
    assert "poisson" in ev["stutters_per_min"].method


def test_version_sort():
    assert sorted(["572.16", "566.14", "565.90", "1000.1"], key=R.version_key) == \
        ["565.90", "566.14", "572.16", "1000.1"]


# ---------- ingest ----------

def test_presentmon_v2_framtime_column_and_multi_app(tmp_path):
    p = tmp_path / "game__2.0__high__run3.csv"
    rows = ["Application,ProcessID,FrameTime,CPUStartTime"]
    rows += [f"game.exe,1,{10 + (i % 3)},{i}" for i in range(500)]
    rows += [f"dwm.exe,2,16.6,{i}" for i in range(50)]
    p.write_text("\n".join(rows))
    c = read_capture(p)
    assert c.meta.driver == "2.0" and c.meta.run == 3 and c.meta.preset == "high"
    assert c.n_frames == 500 and c.application == "game.exe"
    assert any("multiple applications" in w for w in c.warnings)


def test_sidecar_meta_wins(tmp_path):
    p = tmp_path / "x.csv"
    p.write_text("MsBetweenPresents,TimeInSeconds\n" + "\n".join(f"10,{i / 100}" for i in range(300)))
    (tmp_path / "x.json").write_text(json.dumps({"game": "G", "driver": "D", "synthetic": True}))
    c = read_capture(p)
    assert (c.meta.game, c.meta.driver, c.meta.synthetic) == ("G", "D", True)


def test_missing_meta_raises(tmp_path):
    p = tmp_path / "nometa.csv"
    p.write_text("MsBetweenPresents\n" + "\n".join("10" for _ in range(300)))
    with pytest.raises(IngestError):
        read_capture(p)


# ---------- summary grounding ----------

def _ev(**kw):
    base = dict(id="S1-low_1pct_fps", scenario="s", metric="low_1pct_fps", baseline="a", candidate="b",
                baseline_value=50, candidate_value=40, delta_pct=-20.0, ci_low=-25.0, ci_high=-15.0, p_value=0.001,
                p_adj=0.004, method="m", n_baseline_runs=5, n_candidate_runs=5, verdict="regression",
                baseline_capture_ids=[], candidate_capture_ids=[])
    base.update(kw)
    return R.Evidence(**base)


def test_verify_flags_hallucinated_numbers_and_ids():
    ev = [_ev(), _ev(id="S1-avg_fps", metric="avg_fps", delta_pct=-1.0, verdict="no_change")]
    llm = SM.LLMSummary(headline="h", recommended_actions=[], caveats=[], claims=[
        SM.Claim(statement="1% lows regressed -20.00%.", evidence_ids=["S1-low_1pct_fps"], severity="high"),
        SM.Claim(statement="Average FPS dropped 7.5%.", evidence_ids=["S1-avg_fps"], severity="medium"),
        SM.Claim(statement="avg fps regressed", evidence_ids=["S1-avg_fps"], severity="medium"),
        SM.Claim(statement="Something", evidence_ids=["S9-nope"], severity="low"),
    ])
    out = SM.verify(llm, ev, "test")
    assert [c.grounded for c in out.claims] == [True, False, False, False]
    assert out.grounding_rate == 0.25


def test_template_summary_is_fully_grounded():
    ev = [_ev(), _ev(id="S1-avg_fps", metric="avg_fps", delta_pct=5.0, ci_low=-1, ci_high=9, verdict="inconclusive")]
    out = SM.summarize(ev)
    assert out.generated_by == "template" and out.grounding_rate == 1.0
    assert out.claims[0].severity == "high"
