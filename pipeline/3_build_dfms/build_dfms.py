"""Build the deposited DFMS.v1 (`dfms_v1_07222026.*`, `dfms_v1_station_matches_07222026.*`).

Ran 2026-07-22 17:55-17:59 UTC as `rebuild_dfm_dfms_07222026.py`. Inputs: the
frozen DFM.v1 (`dfm_v1_06102026.parquet`), SWORD v17b node/reach GeoPackages for
North and South America, and the reviewer decision log
`dfms_review_decisions_combined_07222026.csv`. Steps: nearest-node match, the
distance / drainage-area / lake-flag / 5 km filters, reviewer decisions
(pair -> force match, exclude -> force drop, skip -> no-op), review flags, the
swot_obs > 0 requirement, and the two output tables. Also writes the diagnostic
`dfm_v1_all_station_matches_07222026.parquet` (every station with its filter
outcome; not deposited).
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from dfm_paths import DATA, SWORD_DIR
from sword_match import (
    KEY, apply_production_filters, assign_review_flags, build_dfms_measurements,
    build_dfms_station_matches, load_unique_stations, match_to_continent, write_parquet_csv,
)

logging.basicConfig(format="%(asctime)s  %(levelname)s  %(message)s", level=logging.INFO)
log = logging.getLogger()

TAG = "07222026"
DFM_SOURCE = DATA / "dfm_v1_06102026.parquet"
DECISIONS_CSV = DATA / "dfms_review_decisions_combined_07222026.csv"


def apply_review_decisions(sm: pd.DataFrame) -> pd.DataFrame:
    """Decision log columns: uid, country, site_no, decision, sword_flag, node_override,
    notes, timestamp. Rows with a node_override ask for a different SWORD node; there
    is no repointing code path, so they are logged and left at the automatic result."""
    if not DECISIONS_CSV.exists():
        log.info(f"No review-decisions file ({DECISIONS_CSV.name}); skipping overrides")
        return sm

    ov = pd.read_csv(DECISIONS_CSV, dtype={"site_no": str})
    log.info(f"Ingesting review decisions from {DECISIONS_CSV.name}: {len(ov):,} rows")
    ov["_key"] = list(zip(ov["country"], ov["site_no"]))
    sm_keys = list(zip(sm["country"], sm["site_no"]))
    sm_key_set = set(sm_keys)

    missing = ov[~ov["_key"].isin(sm_key_set)]
    for _, r in missing.iterrows():
        log.warning(f"  target not found (skipped): {r['country']} {r['site_no']}")
    ov = ov[ov["_key"].isin(sm_key_set)]

    node_ov = ov[ov["node_override"].notna()]
    if len(node_ov):
        log.warning(f"  {len(node_ov)} row(s) carry an unsupported node_override "
                    f"({node_ov['decision'].value_counts().to_dict()}) - decision DEFERRED")
        for _, r in node_ov.iterrows():
            log.warning(f"      deferred: {r['country']} {r['site_no']} "
                        f"decision={r['decision']} node_override={r['node_override']}")
    ov = ov[ov["node_override"].isna()]

    unknown = ov[~ov["decision"].isin(["pair", "exclude", "skip"])]
    for _, r in unknown.iterrows():
        log.warning(f"  unknown decision '{r['decision']}' for {r['country']} {r['site_no']} (skipped)")

    pair_set = set(ov.loc[ov["decision"] == "pair", "_key"])
    excl_set = set(ov.loc[ov["decision"] == "exclude", "_key"])
    pair_mask = np.array([k in pair_set for k in sm_keys])
    excl_mask = np.array([k in excl_set for k in sm_keys])
    m_before = sm["matched"].to_numpy().copy()

    sm.loc[pair_mask, "matched"] = True
    sm.loc[pair_mask, "filter_path"] = "manual_add"
    sm.loc[excl_mask, "matched"] = False
    sm.loc[excl_mask, "filter_path"] = "manual_exclude"

    m_after = sm["matched"].to_numpy()
    log.info(f"  pair:    {int(pair_mask.sum()):,} rows  (newly matched:   {int((m_after & ~m_before & pair_mask).sum()):,})")
    log.info(f"  exclude: {int(excl_mask.sum()):,} rows  (newly unmatched: {int((~m_after & m_before & excl_mask).sum()):,})")
    log.info(f"  skip:    {int((ov['decision'] == 'skip').sum()):,} rows  (no-op)")
    log.info(f"  deferred node_override: {len(node_ov):,};  not-found: {len(missing):,};  "
             f"unknown decision: {len(unknown):,}")
    return sm


def main():
    log.info(f"Step 1: load frozen DFM {DFM_SOURCE.name}")
    dfm = pd.read_parquet(DFM_SOURCE)
    log.info(f"  DFM rows: {len(dfm):,}  stations: {dfm.drop_duplicates(KEY).shape[0]:,}")

    log.info("Step 2: match stations to SWORD nodes")
    stations = load_unique_stations(dfm)
    sm = pd.concat([match_to_continent(stations[stations["country"] == "USA"], "na", SWORD_DIR),
                    match_to_continent(stations[stations["country"] == "BRA"], "sa", SWORD_DIR)],
                   ignore_index=True)
    dup_key = int(sm.duplicated(subset=KEY).sum())
    if dup_key:
        raise RuntimeError(f"{dup_key} duplicate (country, site_no) keys in station matches")

    sm = apply_production_filters(sm)
    sm = apply_review_decisions(sm)
    sm = assign_review_flags(sm)
    log.info(f"  matched (passed filters + decisions): {int(sm['matched'].sum()):,}")

    log.info("Step 3: build DFMS station-matches table")
    sm_dfms = build_dfms_station_matches(sm, dfm)

    out_cols = ["country", "site_no", "station_lat", "station_long", "drain_area_km2",
                "node_id", "reach_id", "width", "facc", "lakeflag", "strm_order",
                "river_name", "match_dist_m", "dist_passed", "da_result", "matched",
                "filter_path", "manual_review_flag", "da_ratio",
                "swot_obs", "swot_orbit", "in_dfms", "dfms_excluded_reason"]
    asm_path = DATA / f"dfm_v1_all_station_matches_{TAG}.parquet"
    sm[[c for c in out_cols if c in sm.columns]].to_parquet(asm_path, index=False)
    log.info(f"  wrote {asm_path}  ({len(sm):,} rows)")

    write_parquet_csv(sm_dfms, DATA / f"dfms_v1_station_matches_{TAG}.parquet",
                      DATA / f"dfms_v1_station_matches_{TAG}.csv.gz")
    log.info(f"  DFMS stations: {len(sm_dfms):,} (active SWOT era: {int(sm_dfms['station_active_swot_era'].sum()):,})")
    log.info(f"  by country: {sm_dfms.groupby('country').size().to_dict()}")

    log.info("Step 4: build DFMS measurement table")
    dfms_meas = build_dfms_measurements(dfm, sm_dfms)
    write_parquet_csv(dfms_meas, DATA / f"dfms_v1_{TAG}.parquet", DATA / f"dfms_v1_{TAG}.csv.gz")
    log.info(f"  DFMS measurements: {len(dfms_meas):,} rows "
             f"({dfms_meas.drop_duplicates(KEY).shape[0]:,} unique stations)")


if __name__ == "__main__":
    main()
