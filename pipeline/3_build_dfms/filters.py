"""Station-to-SWORD filter rules for DFMS.v1 (constants and pure functions).

Source of truth for every build from 04302026 onward; unchanged since
2026-04-30. Trimmed from `build_dfm_lists_us.py` (the original also carried the
superseded degree-space matching pipeline and a copy step for `dfm_v1_us.parquet`).
Unit tests: ``tests/test_filters.py``.
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

FALLBACK_DIST_M = 500       # threshold when SWORD width is missing or <= 0
WIDTH_MULTIPLIER = 2.0      # threshold = max(WIDTH_MULTIPLIER * width, DIST_FLOOR_M)
DIST_FLOOR_M = 200
DA_TOLERANCE = 0.30         # symmetric |DA - facc| / max(DA, facc)
DIST_ABSOLUTE_CAP_M = 5_000 # any match farther than this is dropped regardless of width
SWOT_CUTOFF = pd.Timestamp("2023-04-01", tz="UTC")


def passes_width_distance_filter(dist_m: float, sword_width_m: float) -> bool:
    """dist_m <= max(WIDTH_MULTIPLIER * width, DIST_FLOOR_M); NaN width uses the fallback."""
    if pd.isna(sword_width_m) or sword_width_m <= 0:
        base = FALLBACK_DIST_M
    else:
        base = WIDTH_MULTIPLIER * sword_width_m
    return bool(dist_m <= max(base, DIST_FLOOR_M))


def passes_da_filter(usgs_da_km2: float | None, sword_facc_km2: float | None) -> bool | None:
    """True/False when both areas are available, None when either is missing."""
    if usgs_da_km2 is None or sword_facc_km2 is None:
        return None
    try:
        if math.isnan(usgs_da_km2) or math.isnan(sword_facc_km2):
            return None
    except TypeError:
        return None
    denom = max(usgs_da_km2, sword_facc_km2)
    if denom <= 0:
        return None
    return abs(usgs_da_km2 - sword_facc_km2) / denom <= DA_TOLERANCE


def assign_filter_path(dist_passed: bool, da_result: bool | None) -> dict:
    """da_result=None means no station DA was available: distance alone decides."""
    if da_result is None:
        return {"matched": dist_passed, "filter_path": "distance_only"}
    return {"matched": dist_passed and da_result, "filter_path": "distance_and_da"}


def haversine_distance_m(lat1, lon1, lat2, lon2) -> np.ndarray:
    R = 6_371_000
    lat1, lon1, lat2, lon2 = map(np.radians, [lat1, lon1, lat2, lon2])
    dlat = lat2 - lat1
    dlon = lon2 - lon1
    a = np.sin(dlat / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin(dlon / 2) ** 2
    return R * 2 * np.arcsin(np.sqrt(a))
