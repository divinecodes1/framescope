"""FastAPI backend for the dashboard (and for TriageAgent).

  uvicorn framescope.api:app --reload
"""

from __future__ import annotations

import os

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from . import db, metrics, regression
from .cli import run_compare

app = FastAPI(title="FrameScope", version="0.1.0")
app.add_middleware(CORSMiddleware, allow_origins=os.getenv("FRAMESCOPE_CORS", "http://localhost:3000").split(","),
                   allow_methods=["*"], allow_headers=["*"])
_eng = None


def eng():
    global _eng
    if _eng is None:
        _eng = db.engine()
    return _eng


class CompareRequest(BaseModel):
    field: str = "driver"
    baseline: str
    candidate: str
    game: str | None = None
    n_boot: int = 2000


@app.get("/health")
def health():
    return {"ok": True}


@app.get("/captures")
def captures(game: str | None = None, driver: str | None = None, preset: str | None = None):
    return db.list_captures(eng(), game=game, driver=driver, preset=preset)


@app.get("/captures/{capture_id}/frames")
def capture_frames(capture_id: str, max_points: int = Query(4000, le=20000)):
    pts = db.frame_series(eng(), capture_id, max_points)
    if not pts:
        raise HTTPException(404, "capture not found")
    return pts


@app.get("/values")
def distinct_values():
    rows = db.list_captures(eng())
    keys = ("game", "driver", "patch", "preset", "resolution", "gpu")
    return {k: sorted({r[k] for r in rows}, key=regression.version_key if k == "driver" else str) for k in keys} | {
        "metrics": list(metrics.METRICS), "any_synthetic": any(r["synthetic"] for r in rows)}


@app.get("/trend")
def trend(field: str = "driver", metric: str = "low_1pct_fps", game: str | None = None):
    if metric not in metrics.METRICS:
        raise HTTPException(400, f"metric must be one of {list(metrics.METRICS)}")
    caps = db.load_captures(eng(), game=game) if game else db.load_captures(eng())
    return regression.trend(caps, field=field, metric=metric)


@app.post("/compare")
def compare(req: CompareRequest):
    aid, ev, summ = run_compare(eng(), req.field, req.baseline, req.candidate, req.game, req.n_boot)
    return {"analysis_id": aid, "evidence": ev, "summary": summ.model_dump()}


@app.get("/analyses")
def analyses(limit: int = 20):
    return db.list_analyses(eng(), limit)


@app.get("/regressions")
def regressions(limit: int = 20):
    """Flat list of gated regressions from recent analyses (used by TriageAgent)."""
    out = []
    for a in db.list_analyses(eng(), limit):
        for e in a["evidence"] or []:
            if e["verdict"] == "regression":
                out.append({"analysis_id": a["id"], "created_at": a["created_at"], **e})
    return out
