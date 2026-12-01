"""Tests for the DFMS filter rules: max(2.0 x W, 200 m) distance + 0.30 symmetric DA tolerance."""

import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline" / "3_build_dfms"))
from filters import (
    passes_width_distance_filter,
    passes_da_filter,
    assign_filter_path,
    FALLBACK_DIST_M,
    DIST_FLOOR_M,
    WIDTH_MULTIPLIER,
    DA_TOLERANCE,
)


# ── Width-distance filter: max(2.0 × W, 200 m) with 500 m fallback ──────────

class TestWidthDistanceFilter:
    def test_passes_when_within_2x_width(self):
        # width=200 → threshold = max(400, 200) = 400
        assert passes_width_distance_filter(dist_m=399, sword_width_m=200)

    def test_fails_when_beyond_2x_width(self):
        assert not passes_width_distance_filter(dist_m=401, sword_width_m=200)

    def test_exactly_at_2x_width_passes(self):
        assert passes_width_distance_filter(dist_m=400, sword_width_m=200)

    def test_narrow_river_uses_200m_floor(self):
        # width=50 → 2×W = 100 < 200, so threshold = 200
        assert passes_width_distance_filter(dist_m=199, sword_width_m=50)
        assert not passes_width_distance_filter(dist_m=201, sword_width_m=50)

    def test_floor_boundary_at_100m_width(self):
        # width=100 → 2×W = 200 = floor, so threshold = 200
        assert passes_width_distance_filter(dist_m=200, sword_width_m=100)
        assert not passes_width_distance_filter(dist_m=201, sword_width_m=100)

    def test_wide_river_uses_2x_width(self):
        # width=2000 → threshold = max(4000, 200) = 4000
        assert passes_width_distance_filter(dist_m=3999, sword_width_m=2000)
        assert not passes_width_distance_filter(dist_m=4001, sword_width_m=2000)

    def test_negative_width_uses_fallback(self):
        # invalid width → threshold = max(500, 200) = 500
        assert passes_width_distance_filter(dist_m=FALLBACK_DIST_M - 1, sword_width_m=-1)
        assert not passes_width_distance_filter(dist_m=FALLBACK_DIST_M + 1, sword_width_m=-1)

    def test_zero_width_uses_fallback(self):
        assert passes_width_distance_filter(dist_m=FALLBACK_DIST_M - 1, sword_width_m=0)
        assert not passes_width_distance_filter(dist_m=FALLBACK_DIST_M + 1, sword_width_m=0)


# ── DA filter: symmetric |a - b| / max(a, b) ≤ 0.30 ─────────────────────────

class TestDaFilter:
    def test_passes_within_30_pct_sword_larger(self):
        # |1000 − 1300| / 1300 = 0.231
        assert passes_da_filter(usgs_da_km2=1000, sword_facc_km2=1300)

    def test_fails_beyond_30_pct_sword_larger(self):
        # |1000 − 2000| / 2000 = 0.500
        assert not passes_da_filter(usgs_da_km2=1000, sword_facc_km2=2000)

    def test_passes_within_30_pct_sword_smaller(self):
        # |1000 − 700| / 1000 = 0.300 (boundary)
        assert passes_da_filter(usgs_da_km2=1000, sword_facc_km2=700)

    def test_fails_beyond_30_pct_sword_smaller(self):
        # |1000 − 600| / 1000 = 0.400
        assert not passes_da_filter(usgs_da_km2=1000, sword_facc_km2=600)

    def test_symmetric_in_arguments(self):
        # The symmetric form treats (USGS, SWORD) and (SWORD, USGS) identically
        for a, b in [(1000, 1300), (1000, 700), (500, 1500)]:
            assert (passes_da_filter(usgs_da_km2=a, sword_facc_km2=b)
                    == passes_da_filter(usgs_da_km2=b, sword_facc_km2=a))

    def test_none_usgs_returns_none(self):
        assert passes_da_filter(usgs_da_km2=None, sword_facc_km2=1000) is None

    def test_nan_usgs_returns_none(self):
        assert passes_da_filter(usgs_da_km2=math.nan, sword_facc_km2=1000) is None

    def test_none_sword_returns_none(self):
        assert passes_da_filter(usgs_da_km2=1000, sword_facc_km2=None) is None

    def test_zero_usgs_da_returns_none(self):
        # max(0, 1000) = 1000 — but USGS = 0 means we have no usable USGS DA
        # signal; we still treat denom > 0 as a usable filter input. With the
        # symmetric form, (0, 1000) gives ratio = 1.0 → fails. Document the
        # behaviour explicitly: a 0-USGS-DA station passes the DA filter only
        # if SWORD facc is also tiny — i.e. ratio = NaN/0/0 → None.
        assert passes_da_filter(usgs_da_km2=0.0, sword_facc_km2=1000) is False

    def test_negative_usgs_da_passes_if_within_tolerance_against_facc(self):
        # Negative DA is unphysical; max(neg, pos_facc) = pos_facc; ratio uses |diff|/facc.
        # We rely on upstream sanitisation, but the filter must not crash on a stray neg.
        # |(-5) − 1000| / 1000 = 1.005 → fails — preserving the "this gauge is suspect" outcome.
        assert passes_da_filter(usgs_da_km2=-5.0, sword_facc_km2=1000) is False


# ── Filter path assignment ──────────────────────────────────────────────────

class TestAssignFilterPath:
    def test_both_filters_pass(self):
        result = assign_filter_path(dist_passed=True, da_result=True)
        assert result["matched"] is True
        assert result["filter_path"] == "distance_and_da"

    def test_da_fails_excludes(self):
        result = assign_filter_path(dist_passed=True, da_result=False)
        assert result["matched"] is False
        assert result["filter_path"] == "distance_and_da"

    def test_distance_fails_excludes(self):
        result = assign_filter_path(dist_passed=False, da_result=True)
        assert result["matched"] is False
        assert result["filter_path"] == "distance_and_da"

    def test_no_da_distance_only_passes(self):
        result = assign_filter_path(dist_passed=True, da_result=None)
        assert result["matched"] is True
        assert result["filter_path"] == "distance_only"

    def test_no_da_distance_only_fails(self):
        result = assign_filter_path(dist_passed=False, da_result=None)
        assert result["matched"] is False
        assert result["filter_path"] == "distance_only"


# ── Constants are documented and consistent ────────────────────────────────

class TestConstants:
    def test_width_multiplier_is_2(self):
        assert WIDTH_MULTIPLIER == 2.0

    def test_distance_floor_is_200m(self):
        assert DIST_FLOOR_M == 200

    def test_da_tolerance_is_0p3(self):
        assert DA_TOLERANCE == 0.30
