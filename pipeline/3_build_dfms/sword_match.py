"""SWORD v17b matching, production filters, and DFMS table builders.

Library used by `2_build_dfm/build_dfm.py` and `build_dfms.py`.
Functions come unchanged from `rebuild_dfm_dfms_06102026.py` (matching, review
flags, table builders, vocabulary normalisation, IO) and
`rebuild_dfm_dfms_06152026.py` (production filters with the lake-flag rule).
"""
from __future__ import annotations

import csv
import logging
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
from scipy.spatial import cKDTree

from filters import (
    DA_TOLERANCE, DIST_ABSOLUTE_CAP_M, DIST_FLOOR_M, SWOT_CUTOFF, WIDTH_MULTIPLIER,
    assign_filter_path, haversine_distance_m, passes_da_filter, passes_width_distance_filter,
)

log = logging.getLogger()

KEY = ["country", "site_no"]          # site_no alone is not unique across USA / BRA
NEAR_MISS_DIST_M = 2_000
LAKE_DROP_FLAGS = (1, 2)              # reservoir, canal dropped on all paths; 3 (tidal river) kept

CODE_COLS = ["measured_rating_diff", "control_type_cd", "meas_type", "streamflow_method",
             "q_meas_used_fg", "velocity_method", "chan_stability", "chan_material",
             "meas_location_cd", "data_quality_flag"]
VOCAB_FIXES = {
    "control_type_cd": {"Unspecifed": "Unspecified"},
    "streamflow_method": {"QSCM": "QSCMM"},
}


def normalize_vocab(dfm: pd.DataFrame) -> pd.DataFrame:
    """Trim whitespace, empty strings -> NaN, and map two unambiguous NWIS artefacts."""
    log.info("Normalizing source vocabularies on DFM measurement table")
    for col in CODE_COLS:
        if col not in dfm.columns:
            continue
        s = dfm[col].str.strip()
        n_empty = int((s == "").sum())
        if n_empty:
            s = s.replace("", pd.NA)
            log.info(f"  {col}: {n_empty:,} empty-string values -> NaN")
        for old, new in VOCAB_FIXES.get(col, {}).items():
            n = int((s == old).sum())
            if n:
                s = s.replace(old, new)
                log.info(f"  {col}: {n:,} '{old}' -> '{new}'")
        dfm[col] = s
    return dfm


def load_unique_stations(dfm: pd.DataFrame) -> pd.DataFrame:
    df = dfm[["country", "site_no", "station_lat", "station_long", "drainage_area_km2"]].copy()
    df = df.dropna(subset=["station_lat", "station_long"]).drop_duplicates(KEY)
    df = df.rename(columns={"drainage_area_km2": "drain_area_km2"})
    n_shared = int(df.groupby("site_no")["country"].nunique().gt(1).sum())
    log.info(f"  unique stations: {len(df):,}  (USA {(df.country == 'USA').sum():,}, "
             f"BRA {(df.country == 'BRA').sum():,}; {n_shared} site_no values shared across countries)")
    return df


def _to_unit_xyz(lat_deg, lon_deg) -> np.ndarray:
    lat, lon = np.radians(lat_deg), np.radians(lon_deg)
    return np.column_stack([np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)])


def match_to_continent(stations: pd.DataFrame, continent: str, sword_dir: Path) -> pd.DataFrame:
    """Nearest SWORD node per station (exact great-circle order via unit-sphere chord),
    haversine distance, plus reach attributes swot_obs / swot_orbit."""
    nodes_path = sword_dir / f"{continent}_sword_nodes_v17b.gpkg"
    reaches_path = sword_dir / f"{continent}_sword_reaches_v17b.gpkg"
    log.info(f"Loading SWORD {continent} nodes from {nodes_path.name} ...")
    nodes = gpd.read_file(nodes_path, columns=["node_id", "reach_id", "x", "y", "width", "facc",
                                               "lakeflag", "strm_order", "river_name"])
    nodes = pd.DataFrame(nodes.drop(columns=["geometry"], errors="ignore"))
    log.info(f"  {len(nodes):,} nodes")

    tree = cKDTree(_to_unit_xyz(nodes["y"].values, nodes["x"].values))
    _, idx = tree.query(_to_unit_xyz(stations["station_lat"].values,
                                     stations["station_long"].values), k=1)
    df = stations.reset_index(drop=True).copy()
    matched_nodes = nodes.iloc[idx].reset_index(drop=True)
    for col in ["node_id", "reach_id", "width", "facc", "lakeflag", "strm_order", "river_name"]:
        df[col] = matched_nodes[col].values
    df["match_dist_m"] = haversine_distance_m(
        df["station_lat"].values, df["station_long"].values,
        matched_nodes["y"].values, matched_nodes["x"].values)

    reaches = gpd.read_file(reaches_path, columns=["reach_id", "swot_obs", "swot_orbit"])
    reaches_df = pd.DataFrame(reaches.drop(columns=["geometry"], errors="ignore"))
    return df.merge(reaches_df, on="reach_id", how="left")


def apply_spurious_match_cleanups(matched: pd.DataFrame) -> pd.DataFrame:
    prior = matched["matched"].copy()
    lake = prior & matched["lakeflag"].isin(LAKE_DROP_FLAGS)
    far = prior & (matched["match_dist_m"] > DIST_ABSOLUTE_CAP_M) & ~lake
    matched.loc[lake, "matched"] = False
    matched.loc[lake, "filter_path"] = "cleanup_lake_match"
    matched.loc[far, "matched"] = False
    matched.loc[far, "filter_path"] = "cleanup_far_match"
    return matched


def apply_production_filters(sm: pd.DataFrame) -> pd.DataFrame:
    log.info(f"Applying production filters: max({WIDTH_MULTIPLIER}xW, {DIST_FLOOR_M} m), "
             f"DA <= {DA_TOLERANCE} (symmetric), cap {DIST_ABSOLUTE_CAP_M:,} m, "
             f"lake-drop flags {LAKE_DROP_FLAGS} on ALL paths (flag 3 kept)")
    sm["dist_passed"] = [passes_width_distance_filter(d, w) for d, w in zip(sm["match_dist_m"], sm["width"])]
    sm["da_result"] = [passes_da_filter(da, facc) for da, facc in zip(sm["drain_area_km2"], sm["facc"])]
    outcomes = pd.DataFrame(
        [assign_filter_path(dp, da) for dp, da in zip(sm["dist_passed"], sm["da_result"])],
        index=sm.index)
    sm["matched"] = outcomes["matched"]
    sm["filter_path"] = outcomes["filter_path"]

    denom = np.maximum(sm["drain_area_km2"], sm["facc"])
    with np.errstate(invalid="ignore", divide="ignore"):
        sm["da_ratio"] = np.where(denom > 0, np.abs(sm["drain_area_km2"] - sm["facc"]) / denom, np.nan)

    n_before = int(sm["matched"].sum())
    sm = apply_spurious_match_cleanups(sm)
    log.info(f"  Cleanup A (lake_match flags {LAKE_DROP_FLAGS}, all paths): "
             f"-{int((sm['filter_path'] == 'cleanup_lake_match').sum()):,}")
    log.info(f"  Cleanup B (>{DIST_ABSOLUTE_CAP_M:,} m): -{int((sm['filter_path'] == 'cleanup_far_match').sum()):,}")
    log.info(f"  matched after cleanup:   {int(sm['matched'].sum()):,}  (was {n_before:,})")
    return sm


def assign_review_flags(sm: pd.DataFrame) -> pd.DataFrame:
    """'review_distance_only': matched without a DA check; 'near_miss_2km': failed only
    the distance filter with the nearest node within NEAR_MISS_DIST_M."""
    sm["manual_review_flag"] = pd.NA
    dist_only = sm["matched"] & (sm["filter_path"] == "distance_only")
    sm.loc[dist_only, "manual_review_flag"] = "review_distance_only"
    near_miss = (
        ~sm["matched"]
        & sm["filter_path"].isin(["distance_only", "distance_and_da"])
        & ~sm["dist_passed"]
        & (sm["da_result"] != False)  # noqa: E712 (True/False/None)
        & (sm["match_dist_m"] <= NEAR_MISS_DIST_M)
    )
    sm.loc[near_miss, "manual_review_flag"] = "near_miss_2km"
    log.info(f"  review_distance_only: {int(dist_only.sum()):,} matched stations")
    log.info(f"  near_miss_2km:        {int(near_miss.sum()):,} unmatched candidates")
    return sm


def build_dfms_station_matches(sm: pd.DataFrame, dfm: pd.DataFrame) -> pd.DataFrame:
    sm["in_dfms"] = sm["matched"] & (sm["swot_obs"] > 0)
    excl = sm["matched"] & ~sm["in_dfms"]
    sm["dfms_excluded_reason"] = pd.NA
    sm.loc[excl & sm["swot_obs"].isna(), "dfms_excluded_reason"] = "swot_obs_missing"
    sm.loc[excl & (sm["swot_obs"] <= 0), "dfms_excluded_reason"] = "swot_obs_zero"
    log.info(f"  matched but excluded from DFMS by swot_obs: {int(excl.sum()):,} "
             f"({sm.loc[excl, 'dfms_excluded_reason'].value_counts().to_dict()})")

    dfms = sm[sm["in_dfms"]].copy().rename(columns={
        "width": "sword_width_m", "facc": "sword_facc_km2", "lakeflag": "sword_lakeflag",
        "strm_order": "sword_strm_order", "river_name": "sword_river_name",
        "drain_area_km2": "drainage_area_km2",
    })

    state_lookup = dfm[KEY + ["state"]].drop_duplicates(KEY).set_index(KEY)["state"]
    dfms["state"] = pd.MultiIndex.from_frame(dfms[KEY]).map(state_lookup)

    dfm_dt = pd.to_datetime(dfm["measurement_datetime_utc"], utc=True, errors="coerce")
    last = (pd.DataFrame({"country": dfm["country"], "site_no": dfm["site_no"], "dt": dfm_dt})
            .groupby(KEY)["dt"].max().reset_index()
            .rename(columns={"dt": "last_measurement_date"}))
    last["station_active_swot_era"] = last["last_measurement_date"] >= SWOT_CUTOFF
    last["last_measurement_date"] = last["last_measurement_date"].dt.tz_localize(None)  # tz-naive UTC
    dfms = dfms.merge(last, on=KEY, how="left")

    if "altitude_m" in dfm.columns:
        alt = dfm[KEY + ["altitude_m"]].drop_duplicates(KEY).set_index(KEY)["altitude_m"]
        dfms["altitude_m"] = pd.MultiIndex.from_frame(dfms[KEY]).map(alt)

    keep = ["country", "site_no", "state", "station_lat", "station_long",
            "node_id", "reach_id", "swot_obs", "swot_orbit",
            "match_dist_m", "sword_width_m", "sword_facc_km2", "sword_lakeflag",
            "sword_strm_order", "sword_river_name", "drainage_area_km2",
            "da_ratio", "filter_path", "manual_review_flag",
            "last_measurement_date", "station_active_swot_era", "altitude_m"]
    return dfms[[c for c in keep if c in dfms.columns]]


def build_dfms_measurements(dfm: pd.DataFrame, station_matches: pd.DataFrame) -> pd.DataFrame:
    join_cols = ["node_id", "reach_id", "swot_obs", "swot_orbit",
                 "match_dist_m", "sword_width_m", "sword_facc_km2",
                 "sword_lakeflag", "sword_strm_order", "sword_river_name",
                 "da_ratio", "filter_path", "manual_review_flag",
                 "last_measurement_date", "station_active_swot_era"]
    return dfm.merge(station_matches[KEY + join_cols], on=KEY, how="inner")


def write_parquet_csv(df: pd.DataFrame, parquet_path: Path, csv_gz_path: Path):
    df.to_parquet(parquet_path, index=False)
    log.info(f"  wrote {parquet_path}  ({len(df):,} rows x {len(df.columns)} cols)")
    df.to_csv(csv_gz_path, index=False, sep=",", compression="gzip", quoting=csv.QUOTE_NONNUMERIC)
    log.info(f"  wrote {csv_gz_path}")
