# FrameScope

Performance-regression detection for PC game frametime captures (PresentMon / NVIDIA FrameView)
across driver versions, game patches and graphics settings. Alerts are **statistically gated**,
and the LLM summary is structured JSON in which every claim cites the evidence row it comes from.
The code then checks each claim against that evidence.

```
 PresentMon / FrameView CSVs ─► ingest ─► metrics ─► compare (bootstrap CI + MWU + Holm) ─► evidence rows
                                   │                   trend (PELT change points)               │
                                   ▼                                                            ▼
                          Postgres/TimescaleDB ◄──────────── FastAPI ◄──── Claude summary (Pydantic schema)
                                                               │              + grounding verifier
                                                               ▼
                                                 Next.js + Recharts dashboard
```

## Metrics

| metric | definition |
|---|---|
| `avg_fps` | frames ÷ wall-clock time. This is not the mean of per-frame FPS, which overweights fast frames. |
| `low_1pct_fps` / `low_01pct_fps` | 1000 ÷ mean of the slowest 1% / 0.1% of frametimes |
| `p99_ft_ms` | 99th percentile frametime |
| `stutters_per_min` | frames that are both > 2× the local 31-frame rolling median and ≥ 8 ms above it, per minute. A smooth scene change does not count. |

## How a regression is decided

Frametimes are strongly autocorrelated, so testing frames as if they were independent gives
far-too-small p-values. FrameScope uses the right unit for each case:

| situation | effect size + CI | p-value |
|---|---|---|
| ≥ 3 runs per side | run-level bootstrap of per-run metrics | Mann-Whitney U on per-run metrics |
| < 3 runs per side | moving-block bootstrap of the frame sequence (block = 64 frames) | Mann-Whitney U on non-overlapping block means |
| stutter counts, few runs (or baseline ≈ 0) | exact conditional Poisson rate test | same |

A metric is a **regression** only if all three conditions hold:
1. the 95% CI of the % change lies entirely on the worse side of zero,
2. the Holm-adjusted p-value (across the 5 metrics) is < 0.05, and
3. |change| ≥ 2%, which is about the run-to-run noise on a quiet PC.

A large change that fails conditions 1 or 2 is **inconclusive**, and the summary asks for more runs.
Note: with 3 vs 3 runs, a two-sided Mann-Whitney test cannot go below p = 0.1, so **record ≥ 5 runs per configuration**.

**Change points** across driver versions use PELT (implemented in `stats.py`). Breaks are only allowed
between driver versions, and the penalty uses the pooled within-driver variance. The default penalty
(4σ²·log n) was calibrated against data with no real change: the textbook BIC factor of 2 gave a 24%
false-alarm rate on noise, while 4 gives about 5% (`test_pelt_null_false_alarm_rate`).

## LLM summary with verified claims

`summary.py` sends only the evidence table to Claude (`claude-opus-5-5` by default; set `FRAMESCOPE_MODEL`
to change it). It uses `messages.parse` with a Pydantic `output_format`, so the response is schema-valid
JSON. The output is then **verified, not trusted**:

- cited evidence ids must exist;
- every percentage in a claim must match a cited row's Δ or CI bound (±0.15 pp);
- "regression" wording requires a cited row whose verdict is `regression`.

Claims that fail are kept but marked `grounded: false` and shown in red on the dashboard.
`grounding_rate` is stored with each analysis. Server-side refusal fallbacks are enabled
(`fallbacks="default"`). With no API credentials, or with `FRAMESCOPE_LLM=offline`, a deterministic
template summary is used.

## Quick start (local, SQLite)

```bash
pip install -e ".[dev]"
framescope synth data/synthetic --runs 5          # demo data, every file flagged "synthetic": true
framescope ingest data/synthetic
framescope compare --baseline 566.14 --candidate 572.16
framescope trend --metric low_1pct_fps
uvicorn framescope.api:app --reload               # http://localhost:8000/docs
cd dashboard && npm install && npm run dev        # http://localhost:3000
pytest
```

With Docker (TimescaleDB, API and dashboard): `docker compose up -d`.

> **Windows with Smart App Control / WDAC:** if `import sqlalchemy` fails with *"An Application Control
> policy has blocked this file"*, reinstall it without the compiled extension:
> `DISABLE_SQLALCHEMY_CEXT=1 pip install --force-reinstall --no-deps --no-binary sqlalchemy sqlalchemy`.

## Recording real captures

1. Install [PresentMon](https://github.com/GameTechDev/PresentMon) (or FrameView).
2. For each driver × game × preset, run the same benchmark path ≥ 5 times for 60 s each:
   `PresentMon --process_name Game.exe --timed 60 --terminate_after_timed --output_file game__566.14__high__run1.csv`
   (PresentMon 2.x writes a `FrameTime` column; 1.x and FrameView write `MsBetweenPresents`. Both are supported.)
3. Add metadata, either with the file name `game__driver__preset__runN.csv`, a sidecar `name.json`
   (`{"game":..., "driver":..., "gpu":..., "resolution":..., "patch":...}`), or a `manifest.csv`.
4. Keep conditions fixed: same save/route, background apps closed, warm shader cache (or explicitly cold),
   and fixed power and thermal state. Use `--trim-start` to drop loading frames.

## Results

**Status: not yet measured on real captures.** The full pipeline (synth → ingest → compare → trend → API)
is covered by 20 passing tests on synthetic captures, but synthetic numbers are deliberately not reported
as results: the generator decides what a regression looks like, so detecting it proves little.

| measurement on real PresentMon / FrameView captures | status |
|---|---|
| captures ingested (≥ 5 runs per driver × game × preset) | pending |
| gated regressions found | pending |
| LLM grounding rate (`analyses.summary.grounding_rate`) | pending |

## Layout

```
src/framescope/
  ingest.py      PresentMon/FrameView parsing, metadata resolution
  metrics.py     metric definitions (+ vectorised versions for the bootstrap)
  stats.py       block/run bootstrap, MWU, Poisson rate test, Holm, PELT
  regression.py  gating, compare(), trend()
  summary.py     Claude structured summary + grounding verifier + template fallback
  db.py          SQLAlchemy Core schema (Timescale hypertable on Postgres)
  api.py         FastAPI: /captures /values /compare /trend /analyses /regressions
  synth.py       synthetic captures for demos/tests
dashboard/       Next.js + Recharts (compare view with evidence links, trend small multiples, frametime plot)
```

## Design decisions

The key design decisions, with their context and trade-offs, are recorded as [architecture decision records](docs/adr/).
