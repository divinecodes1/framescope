"""Storage: PostgreSQL/TimescaleDB in production, SQLite for local runs and tests.

Set FRAMESCOPE_DB, e.g.
  postgresql+psycopg://framescope:framescope@localhost:5432/framescope
  sqlite:///framescope.db   (default)
On Postgres with the timescaledb extension, ``frames`` becomes a hypertable on ``ts``.
"""

from __future__ import annotations

import json
import os
import numpy as np
import pandas as pd
from sqlalchemy import (JSON, Boolean, Column, DateTime, Float, Integer, MetaData, String, Table, Text,
                        create_engine, func, select, text)
from sqlalchemy.engine import Engine

from . import metrics as M
from .ingest import Capture, CaptureMeta

md = MetaData()

captures = Table(
    "captures", md,
    Column("id", String(32), primary_key=True),
    Column("path", Text), Column("application", String(200)),
    Column("game", String(200), index=True), Column("driver", String(64), index=True),
    Column("patch", String(64)), Column("preset", String(64)), Column("resolution", String(32)),
    Column("gpu", String(128)), Column("cpu", String(128)), Column("run", Integer),
    Column("source", String(32)), Column("synthetic", Boolean, default=False),
    Column("captured_at", DateTime(timezone=True)), Column("notes", Text),
    Column("n_frames", Integer), Column("duration_s", Float),
)

capture_metrics = Table(
    "capture_metrics", md,
    Column("capture_id", String(32), primary_key=True), Column("metric", String(64), primary_key=True),
    Column("value", Float),
)

frames = Table(
    "frames", md,
    Column("capture_id", String(32), index=True), Column("idx", Integer),
    Column("ts", DateTime(timezone=True)), Column("t_s", Float), Column("frametime_ms", Float),
)

analyses = Table(
    "analyses", md,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("created_at", DateTime(timezone=True), server_default=func.now()),
    Column("field", String(32)), Column("baseline", String(64)), Column("candidate", String(64)),
    Column("evidence", JSON), Column("summary", JSON),
)


def engine(url: str | None = None) -> Engine:
    url = url or os.getenv("FRAMESCOPE_DB", "sqlite:///framescope.db")
    eng = create_engine(url, future=True)
    md.create_all(eng)
    if eng.dialect.name == "postgresql":
        with eng.begin() as conn:
            has_ts = conn.execute(text("select 1 from pg_extension where extname='timescaledb'")).first()
            if has_ts:
                conn.execute(text("select create_hypertable('frames', 'ts', if_not_exists => true, migrate_data => true)"))
    return eng


def save_capture(eng: Engine, cap: Capture) -> bool:
    """Insert a capture (idempotent on id). Returns False if it already existed."""
    with eng.begin() as conn:
        if conn.execute(select(captures.c.id).where(captures.c.id == cap.id)).first():
            return False
        m = cap.meta
        conn.execute(captures.insert().values(
            id=cap.id, path=cap.path, application=cap.application, game=m.game, driver=m.driver, patch=m.patch,
            preset=m.preset, resolution=m.resolution, gpu=m.gpu, cpu=m.cpu, run=m.run, source=m.source,
            synthetic=m.synthetic, captured_at=m.captured_at, notes=m.notes,
            n_frames=cap.n_frames, duration_s=cap.duration_s))
        conn.execute(capture_metrics.insert(), [
            {"capture_id": cap.id, "metric": k, "value": v} for k, v in M.compute(cap.frametimes_ms).items()])
    start = cap.meta.captured_at
    df = pd.DataFrame({
        "capture_id": cap.id, "idx": np.arange(cap.n_frames),
        "ts": pd.Timestamp(start) + pd.to_timedelta(cap.t_s, unit="s"),
        "t_s": cap.t_s, "frametime_ms": cap.frametimes_ms,
    })
    df.to_sql("frames", eng, if_exists="append", index=False, chunksize=5000, method="multi")
    return True


def _meta_from_row(r: dict) -> CaptureMeta:
    keys = ("game", "driver", "patch", "preset", "resolution", "gpu", "cpu", "run", "source", "captured_at")
    return CaptureMeta(**{k: r[k] for k in keys}, synthetic=bool(r["synthetic"]), notes=r["notes"] or "")


def list_captures(eng: Engine, **filters) -> list[dict]:
    q = select(captures)
    for k, v in filters.items():
        if v is not None:
            q = q.where(captures.c[k] == v)
    with eng.connect() as conn:
        rows = conn.execute(q.order_by(captures.c.game, captures.c.driver, captures.c.run)).fetchall()
        mets = conn.execute(select(capture_metrics)).fetchall()
    by_cap: dict[str, dict] = {}
    for m in mets:
        by_cap.setdefault(m.capture_id, {})[m.metric] = m.value
    return [{**r._asdict(), "metrics": by_cap.get(r.id, {})} for r in rows]


def load_captures(eng: Engine, **filters) -> list[Capture]:
    out = []
    with eng.connect() as conn:
        for r in list_captures(eng, **filters):
            f = conn.execute(select(frames.c.t_s, frames.c.frametime_ms)
                             .where(frames.c.capture_id == r["id"]).order_by(frames.c.idx)).fetchall()
            arr = np.array(f, dtype=float).reshape(-1, 2)
            out.append(Capture(id=r["id"], path=r["path"], meta=_meta_from_row(r),
                               frametimes_ms=arr[:, 1], t_s=arr[:, 0], application=r["application"] or ""))
    return out


def frame_series(eng: Engine, capture_id: str, max_points: int = 4000) -> list[dict]:
    with eng.connect() as conn:
        f = conn.execute(select(frames.c.t_s, frames.c.frametime_ms)
                         .where(frames.c.capture_id == capture_id).order_by(frames.c.idx)).fetchall()
    if not f:
        return []
    arr = np.array(f, dtype=float)
    if len(arr) > max_points:  # keep the max of each bucket so hitches stay visible
        step = int(np.ceil(len(arr) / max_points))
        n = (len(arr) // step) * step
        chunks = arr[:n].reshape(-1, step, 2)
        arg = chunks[:, :, 1].argmax(axis=1)
        arr = chunks[np.arange(len(chunks)), arg]
    return [{"t": round(t, 3), "ft": round(v, 3)} for t, v in arr]


def save_analysis(eng: Engine, field: str, baseline: str, candidate: str, evidence: list[dict], summary: dict) -> int:
    with eng.begin() as conn:
        res = conn.execute(analyses.insert().values(field=field, baseline=baseline, candidate=candidate,
                                                    evidence=json.loads(json.dumps(evidence, default=float)),
                                                    summary=summary))
        return int(res.inserted_primary_key[0])


def list_analyses(eng: Engine, limit: int = 20) -> list[dict]:
    with eng.connect() as conn:
        rows = conn.execute(select(analyses).order_by(analyses.c.id.desc()).limit(limit)).fetchall()
    return [r._asdict() for r in rows]
