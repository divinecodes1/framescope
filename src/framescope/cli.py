"""framescope CLI.

  framescope synth   data/synthetic              # demo captures (flagged synthetic)
  framescope ingest  data/captures               # parse + store
  framescope compare --field driver --baseline 566.14 --candidate 572.16 [--json out.json]
  framescope trend   --metric low_01pct_fps
"""

from __future__ import annotations

import argparse
import json
import sys

from . import db, regression, summary, synth
from .ingest import read_directory


def _cmd_synth(a):
    paths = synth.generate(a.out, runs=a.runs, seconds=a.seconds)
    print(f"wrote {len(paths)} SYNTHETIC captures to {a.out}")


def _cmd_ingest(a):
    eng = db.engine(a.db)
    caps, errors = read_directory(a.path, trim_start_s=a.trim_start)
    new = sum(db.save_capture(eng, c) for c in caps)
    for c in caps:
        for w in c.warnings:
            print(f"warn {c.path}: {w}")
    for e in errors:
        print(f"error {e}", file=sys.stderr)
    print(f"parsed {len(caps)} captures, stored {new} new, {len(errors)} errors")


def run_compare(eng, field: str, baseline: str, candidate: str, game: str | None = None, n_boot: int = 2000):
    caps = db.load_captures(eng, game=game) if game else db.load_captures(eng)
    ev = regression.compare(caps, field=field, baseline=baseline, candidate=candidate,
                            cfg=regression.GateConfig(n_boot=n_boot))
    summ = summary.summarize(ev)
    ev_dicts = [e.to_dict() for e in ev]
    aid = db.save_analysis(eng, field, baseline, candidate, ev_dicts, summ.model_dump())
    return aid, ev_dicts, summ


def _cmd_compare(a):
    eng = db.engine(a.db)
    aid, ev, summ = run_compare(eng, a.field, a.baseline, a.candidate, a.game, a.n_boot)
    print(f"analysis #{aid}: {summ.headline}  [{summ.generated_by}, grounding {summ.grounding_rate:.0%}]")
    for e in ev:
        if e["verdict"] != "no_change":
            print(f"  {e['id']:<22} {e['verdict']:<12} {e['metric']:<16} {e['delta_pct']:+7.2f}% "
                  f"CI[{e['ci_low']:+.2f}, {e['ci_high']:+.2f}] p_adj={e['p_adj']:.3g}  {e['scenario']}")
    for c in summ.claims:
        flag = "" if c.grounded else f"  !! UNGROUNDED: {c.problems}"
        print(f"  - [{c.severity}] {c.statement} {c.evidence_ids}{flag}")
    if a.json:
        with open(a.json, "w", encoding="utf-8") as fh:
            json.dump({"analysis_id": aid, "evidence": ev, "summary": summ.model_dump()}, fh, indent=2, default=float)


def _cmd_trend(a):
    eng = db.engine(a.db)
    t = regression.trend(db.load_captures(eng), field=a.field, metric=a.metric)
    for scen, d in t.items():
        pts = "  ".join(f"{p[a.field]}={p['mean']:.1f}" for p in d["points"])
        cp = f"  change at {d['change_points']}" if d["change_points"] else ""
        print(f"{scen}\n    {pts}{cp}")


def main(argv=None):
    p = argparse.ArgumentParser(prog="framescope")
    p.add_argument("--db", default=None, help="SQLAlchemy URL (default $FRAMESCOPE_DB or sqlite:///framescope.db)")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("synth"); s.add_argument("out"); s.add_argument("--runs", type=int, default=5)
    s.add_argument("--seconds", type=float, default=60.0); s.set_defaults(fn=_cmd_synth)

    s = sub.add_parser("ingest"); s.add_argument("path"); s.add_argument("--trim-start", type=float, default=0.0)
    s.set_defaults(fn=_cmd_ingest)

    s = sub.add_parser("compare"); s.add_argument("--field", default="driver")
    s.add_argument("--baseline", required=True); s.add_argument("--candidate", required=True)
    s.add_argument("--game"); s.add_argument("--n-boot", type=int, default=2000); s.add_argument("--json")
    s.set_defaults(fn=_cmd_compare)

    s = sub.add_parser("trend"); s.add_argument("--field", default="driver")
    s.add_argument("--metric", default="low_1pct_fps"); s.set_defaults(fn=_cmd_trend)

    a = p.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    main()
