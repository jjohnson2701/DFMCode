"""The viewer and the pipeline must apply the same pairing rules."""
import importlib.util
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "pipeline" / "3_build_dfms"))  # sword_match imports filters


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


viewer = _load("viewer_common", REPO / "viewer" / "dfm_common.py")
filters = _load("pipeline_filters", REPO / "pipeline" / "3_build_dfms" / "filters.py")
sword_match = _load("pipeline_sword_match", REPO / "pipeline" / "3_build_dfms" / "sword_match.py")


def test_constants_match():
    for name in ["WIDTH_MULTIPLIER", "DIST_FLOOR_M", "FALLBACK_DIST_M", "DA_TOLERANCE", "DIST_ABSOLUTE_CAP_M"]:
        assert float(getattr(viewer, name)) == float(getattr(filters, name)), name


def test_lake_flags_match():
    assert tuple(viewer.LAKE_DROP_FLAGS) == tuple(sword_match.LAKE_DROP_FLAGS)


def test_threshold_matches_filter():
    for width in [None, float("nan"), 0, 50, 100, 150, 400, 3000]:
        t = viewer.threshold_for(width)
        w = float("nan") if width is None else width
        assert filters.passes_width_distance_filter(t, w)
        assert not filters.passes_width_distance_filter(t + 1, w)
