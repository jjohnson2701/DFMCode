"""Cleanup pass over Apr17Export: sentinels, extreme geometry, exact duplicates, csv.gz.

Original run: 2026-04-23 20:52-20:54 UTC (results tabulated in Apr24Export/README.md).
Inputs : DATA/Apr17Export/{dfm_v1,dfms_v1,dfms_v1_station_matches}.parquet
Outputs: DATA/Apr24Export/<same stem>.{parquet,csv.gz}

Per measurement table, in order: clear altitude sentinels (< -1000 m), apply the one
known altitude rescue, promote data_quality_flag to extreme_geometry, drop exact
duplicates on DEDUP_KEYS. Station matches additionally gain station_lat/long.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from dfm_paths import DATA

SRC = DATA / "Apr17Export"
OUT = DATA / "Apr24Export"
OUT.mkdir(parents=True, exist_ok=True)

WIDTH_MAX_M = 10_000        # Amazon at-mouth is ~11 km but no gauge sits there
AREA_MAX_M2 = 1_000_000
DEPTH_MAX_M = 200
VELOCITY_ABS_MAX_MS = 10
ALT_SENTINEL_M = -1000      # anything below this is USGS -9999 fill

# One site whose altitude was lost to an RDB dedup bug upstream.
ALTITUDE_RESCUES = {("USA", "07290880"): 17.28}

DEDUP_KEYS = [
    "country", "site_no", "measurement_datetime_utc",
    "measurement_nu", "discharge_m3s", "measured_width_m", "measured_area_m2",
]


def clean_altitude_sentinel(df: pd.DataFrame) -> tuple[pd.DataFrame, int]:
    if "altitude_m" not in df.columns:
        return df, 0
    mask = df["altitude_m"] < ALT_SENTINEL_M
    n = int(mask.sum())
    if n:
        df = df.copy()
        df.loc[mask, "altitude_m"] = pd.NA
    return df, n


def rescue_altitudes(df: pd.DataFrame) -> tuple[pd.DataFrame, int]:
    if "altitude_m" not in df.columns or "country" not in df.columns:
        return df, 0
    df = df.copy()
    n = 0
    for (country, site), alt in ALTITUDE_RESCUES.items():
        mask = (df["country"] == country) & (df["site_no"].astype(str) == site) & df["altitude_m"].isna()
        hit = int(mask.sum())
        if hit:
            df.loc[mask, "altitude_m"] = alt
            n += hit
    return df, n


def flag_extreme_geometry(df: pd.DataFrame) -> tuple[pd.DataFrame, int]:
    """Promote data_quality_flag from 'pass' to 'extreme_geometry'; never overwrite
    an existing non-pass flag such as entry_error."""
    if "data_quality_flag" not in df.columns:
        return df, 0
    df = df.copy()
    bad = pd.Series(False, index=df.index)
    if "measured_width_m" in df.columns:
        bad |= df["measured_width_m"] > WIDTH_MAX_M
    if "measured_area_m2" in df.columns:
        bad |= df["measured_area_m2"] > AREA_MAX_M2
    if "calculated_depth_m" in df.columns:
        bad |= df["calculated_depth_m"] > DEPTH_MAX_M
    if "measured_velocity_ms" in df.columns:
        bad |= df["measured_velocity_ms"].abs() > VELOCITY_ABS_MAX_MS
    promote = bad & (df["data_quality_flag"] == "pass")
    n = int(promote.sum())
    if n:
        df.loc[promote, "data_quality_flag"] = "extreme_geometry"
    return df, n


def dedup_exact(df: pd.DataFrame) -> tuple[pd.DataFrame, int]:
    keys = [k for k in DEDUP_KEYS if k in df.columns]
    if not keys:
        return df, 0
    before = len(df)
    df = df.drop_duplicates(subset=keys, keep="first").reset_index(drop=True)
    return df, before - len(df)


def add_lat_long_to_station_matches(sm: pd.DataFrame, dfms: pd.DataFrame) -> pd.DataFrame:
    """Attach the first non-null station_lat/long per (country, site_no) from DFMS."""
    coords = (dfms.dropna(subset=["station_lat", "station_long"])
                  .groupby(["country", "site_no"])[["station_lat", "station_long"]]
                  .first().reset_index())
    sm = sm.copy().merge(coords, on=["country", "site_no"], how="left")
    head = [c for c in ["country", "site_no", "state", "station_lat", "station_long"] if c in sm.columns]
    return sm[head + [c for c in sm.columns if c not in head]]


def write_pair(df: pd.DataFrame, stem: str) -> None:
    tbl = pa.Table.from_pandas(df, preserve_index=False)
    pq.write_table(tbl, OUT / f"{stem}.parquet", version="2.6", write_statistics=True)
    df.to_csv(OUT / f"{stem}.csv.gz", index=False, compression="gzip")
    print(f"wrote {stem}: {len(df):,} rows x {len(df.columns)} cols")


def process_measurement_table(df: pd.DataFrame, name: str) -> pd.DataFrame:
    df, n_sent = clean_altitude_sentinel(df)
    df, n_res = rescue_altitudes(df)
    df, n_flag = flag_extreme_geometry(df)
    df, n_dup = dedup_exact(df)
    print(f"{name}: altitude sentinels cleared {n_sent:,}; altitude rescues {n_res:,}; "
          f"promoted to extreme_geometry {n_flag:,}; exact duplicates dropped {n_dup:,}")
    return df


def main() -> None:
    dfm = process_measurement_table(pd.read_parquet(SRC / "dfm_v1.parquet", engine="pyarrow"), "dfm_v1")
    dfms = process_measurement_table(pd.read_parquet(SRC / "dfms_v1.parquet", engine="pyarrow"), "dfms_v1")

    sm = pd.read_parquet(SRC / "dfms_v1_station_matches.parquet", engine="pyarrow")
    sm, n_sent = clean_altitude_sentinel(sm)
    sm, n_res = rescue_altitudes(sm)
    sm = add_lat_long_to_station_matches(sm, dfms)
    print(f"dfms_v1_station_matches: altitude sentinels cleared {n_sent:,}; altitude rescues {n_res:,}; "
          f"station_lat/long attached {int(sm['station_lat'].notna().sum()):,} / {len(sm):,}")

    write_pair(dfm, "dfm_v1")
    write_pair(dfms, "dfms_v1")
    write_pair(sm, "dfms_v1_station_matches")


if __name__ == "__main__":
    main()
