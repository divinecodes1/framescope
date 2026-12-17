"""Frame-pacing metrics.

Definitions (documented because labs disagree):
  avg_fps         frames / wall time  (NOT the mean of per-frame fps, which overweights fast frames)
  low_1pct_fps    1000 / mean of the slowest 1% of frametimes   ("1% low", CapFrameX/GN style)
  low_01pct_fps   1000 / mean of the slowest 0.1% of frametimes
  p99_ft_ms       99th percentile frametime
  stutters        frames > STUTTER_FACTOR x local rolling median AND at least STUTTER_MIN_MS above it
  stutters_per_min  stutters normalised by capture length
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

STUTTER_FACTOR = 2.0
STUTTER_MIN_MS = 8.0
STUTTER_WINDOW = 31

# metric -> True if higher is better
METRICS: dict[str, bool] = {
    "avg_fps": True,
    "low_1pct_fps": True,
    "low_01pct_fps": True,
    "p99_ft_ms": False,
    "stutters_per_min": False,
}


def worst_mean_fps(ft_ms: np.ndarray, fraction: float) -> float:
    n = max(1, math.ceil(ft_ms.size * fraction))
    worst = np.partition(ft_ms, ft_ms.size - n)[-n:]
    return float(1000.0 / worst.mean())


def stutter_mask(ft_ms: np.ndarray, factor: float = STUTTER_FACTOR,
                 min_ms: float = STUTTER_MIN_MS, window: int = STUTTER_WINDOW) -> np.ndarray:
    med = pd.Series(ft_ms).rolling(window, center=True, min_periods=1).median().to_numpy()
    return (ft_ms > factor * med) & (ft_ms - med > min_ms)


def compute(ft_ms: np.ndarray) -> dict[str, float]:
    ft_ms = np.asarray(ft_ms, dtype=float)
    total_s = ft_ms.sum() / 1000.0
    stutters = int(stutter_mask(ft_ms).sum())
    return {
        "avg_fps": float(ft_ms.size / total_s),
        "low_1pct_fps": worst_mean_fps(ft_ms, 0.01),
        "low_01pct_fps": worst_mean_fps(ft_ms, 0.001),
        "p99_ft_ms": float(np.percentile(ft_ms, 99)),
        "median_ft_ms": float(np.median(ft_ms)),
        "ft_std_ms": float(ft_ms.std(ddof=1)),
        "stutters": float(stutters),
        "stutters_per_min": float(stutters / (total_s / 60.0)),
        "frames": float(ft_ms.size),
        "duration_s": float(total_s),
    }


def fast_metric(name: str):
    """Vectorised metric over a 2-D array of resampled frametimes (rows = bootstrap draws)."""
    if name == "avg_fps":
        return lambda m: m.shape[1] / (m.sum(axis=1) / 1000.0)
    if name in ("low_1pct_fps", "low_01pct_fps"):
        frac = 0.01 if name == "low_1pct_fps" else 0.001

        def low(m):
            n = max(1, math.ceil(m.shape[1] * frac))
            worst = np.partition(m, m.shape[1] - n, axis=1)[:, -n:]
            return 1000.0 / worst.mean(axis=1)
        return low
    if name == "p99_ft_ms":
        return lambda m: np.percentile(m, 99, axis=1)
    raise KeyError(f"no frame-level bootstrap for {name}")
