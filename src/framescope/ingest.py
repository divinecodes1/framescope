"""Read PresentMon (1.x / 2.x) and NVIDIA FrameView CSV captures.

Capture metadata (game, driver, preset, ...) comes from, in order of preference:
  1. a sidecar JSON next to the CSV: ``<name>.json`` or ``<name>.csv.json``
  2. a ``manifest.csv`` in the same directory with a ``file`` column
  3. the file name, if it follows ``game__driver__preset__runN.csv``
"""

from __future__ import annotations

import csv
import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
from pydantic import BaseModel, Field

# Column names differ between tools and versions; first match wins.
FRAMETIME_COLUMNS = (
    "MsBetweenPresents",       # PresentMon 1.x, FrameView, PresentMon 2.x with --v1_metrics
    "msBetweenPresents",       # older PresentMon / OCAT
    "FrameTime",               # PresentMon 2.x default metrics
    "MsBetweenDisplayChange",  # displayed-frame interval, last resort
)
TIME_COLUMNS = ("TimeInSeconds", "TimeInSecs")
APP_COLUMNS = ("Application", "ProcessName")


class CaptureMeta(BaseModel):
    game: str
    driver: str
    patch: str = "unknown"
    preset: str = "unknown"
    resolution: str = "unknown"
    gpu: str = "unknown"
    cpu: str = "unknown"
    run: int = 1
    source: str = "presentmon"
    synthetic: bool = False
    captured_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    notes: str = ""

    @property
    def scenario(self) -> str:
        """Everything except the variable under test (driver/patch) and the run number."""
        return f"{self.game} | {self.preset} | {self.resolution} | {self.gpu}"


@dataclass
class Capture:
    id: str
    path: str
    meta: CaptureMeta
    frametimes_ms: np.ndarray
    t_s: np.ndarray
    application: str = ""
    warnings: list[str] = field(default_factory=list)

    @property
    def n_frames(self) -> int:
        return int(self.frametimes_ms.size)

    @property
    def duration_s(self) -> float:
        return float(self.frametimes_ms.sum() / 1000.0)


class IngestError(ValueError):
    pass


def _first(columns, candidates) -> str | None:
    lower = {c.strip().lower(): c for c in columns}
    for cand in candidates:
        if cand.lower() in lower:
            return lower[cand.lower()]
    return None


def _capture_id(path: Path, meta: CaptureMeta) -> str:
    h = hashlib.sha1()
    h.update(path.name.encode())
    h.update(meta.model_dump_json(exclude={"captured_at"}).encode())
    h.update(str(path.stat().st_size).encode())
    return h.hexdigest()[:12]


def load_meta(path: Path) -> CaptureMeta:
    for side in (path.with_suffix(".json"), path.with_name(path.name + ".json")):
        if side.exists():
            return CaptureMeta.model_validate(json.loads(side.read_text(encoding="utf-8")))

    manifest = path.parent / "manifest.csv"
    if manifest.exists():
        with manifest.open(newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                if row.get("file", "").strip() == path.name:
                    data = {k: v for k, v in row.items() if k != "file" and v not in (None, "")}
                    return CaptureMeta.model_validate(data)

    parts = path.stem.split("__")
    if len(parts) >= 2:
        data: dict = {"game": parts[0], "driver": parts[1]}
        if len(parts) >= 3:
            data["preset"] = parts[2]
        if len(parts) >= 4 and parts[3].lower().startswith("run"):
            data["run"] = int(parts[3][3:] or 1)
        return CaptureMeta.model_validate(data)

    raise IngestError(
        f"{path.name}: no metadata. Add {path.stem}.json, a manifest.csv row, "
        "or name the file game__driver__preset__run1.csv"
    )


def read_capture(path: str | Path, meta: CaptureMeta | None = None, *,
                 application: str | None = None, trim_start_s: float = 0.0,
                 trim_end_s: float = 0.0) -> Capture:
    """Parse one capture CSV into frametimes (ms) and frame timestamps (s)."""
    path = Path(path)
    meta = meta or load_meta(path)
    warnings: list[str] = []

    df = pd.read_csv(path, comment="/", low_memory=False)  # FrameView sometimes appends '//' footer lines
    df.columns = [c.strip() for c in df.columns]

    ft_col = _first(df.columns, FRAMETIME_COLUMNS)
    if ft_col is None:
        raise IngestError(f"{path.name}: none of {FRAMETIME_COLUMNS} found")
    if ft_col == "MsBetweenDisplayChange":
        warnings.append("using MsBetweenDisplayChange (no present interval column)")

    app_col = _first(df.columns, APP_COLUMNS)
    chosen_app = ""
    if app_col is not None:
        # PresentMon records every process that presents unless filtered; keep the game.
        counts = df[app_col].value_counts()
        chosen_app = application or str(counts.index[0])
        if len(counts) > 1 and application is None:
            warnings.append(f"multiple applications in capture; kept {chosen_app!r} ({counts.iloc[0]} frames)")
        df = df[df[app_col] == chosen_app]

    ft = pd.to_numeric(df[ft_col], errors="coerce").to_numpy(dtype=float)
    valid = np.isfinite(ft) & (ft > 0)
    if (~valid).sum():
        warnings.append(f"dropped {(~valid).sum()} rows with missing/non-positive frametime")

    t_col = _first(df.columns, TIME_COLUMNS)
    if t_col is not None:
        t = pd.to_numeric(df[t_col], errors="coerce").to_numpy(dtype=float)
        valid &= np.isfinite(t)
        ft, t = ft[valid], t[valid]
        t = t - t[0] if t.size else t
    else:
        ft = ft[valid]
        t = np.cumsum(ft) / 1000.0

    if trim_start_s or trim_end_s:
        end = t[-1] - trim_end_s if t.size else 0
        keep = (t >= trim_start_s) & (t <= end)
        ft, t = ft[keep], t[keep] - trim_start_s

    if ft.size < 100:
        raise IngestError(f"{path.name}: only {ft.size} frames after cleaning")

    return Capture(id=_capture_id(path, meta), path=str(path), meta=meta,
                   frametimes_ms=ft, t_s=t, application=chosen_app, warnings=warnings)


def discover(root: str | Path) -> list[Path]:
    root = Path(root)
    return sorted(p for p in root.rglob("*.csv") if p.name != "manifest.csv")


def read_directory(root: str | Path, **kwargs) -> tuple[list[Capture], list[str]]:
    captures, errors = [], []
    for p in discover(root):
        try:
            captures.append(read_capture(p, **kwargs))
        except (IngestError, ValueError, KeyError) as exc:
            errors.append(f"{p}: {exc}")
    return captures, errors
