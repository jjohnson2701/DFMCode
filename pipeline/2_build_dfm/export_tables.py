"""Schema-standardised export of the Mar-2026 DFM/DFMS builds (Apr15Export).

Original run: 2026-04-15 16:19-16:22 UTC (output mtimes).
Inputs : DATA/{dfm_v1,dfm_v1_us,dfm_v1_*_all_station_matches,dfms_v1_*,dfms_v1_*_station_matches}.parquet
Outputs: DATA/Apr15Export/<same stem>.{parquet,csv}

Renames usgs_site_no -> site_no, collapses the two drainage-area columns into
drainage_area_km2, and moves the DFMS measurement block after the timestamp.
"""
import csv
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from dfm_paths import DATA

SRC = DATA
OUT = DATA / "Apr15Export"
OUT.mkdir(parents=True, exist_ok=True)

DFMS_MEASUREMENT_BLOCK = [
    "measurement_nu", "discharge_m3s", "gage_height_m", "measured_width_m",
    "measured_area_m2", "measured_velocity_ms", "calculated_depth_m", "chan_nu",
]


def standardize(df: pd.DataFrame) -> pd.DataFrame:
    df = df.rename(columns={"usgs_site_no": "site_no"})
    if "drainage_area_km2" in df.columns and "drain_area_km2" in df.columns:
        # Both present (Brazil DFMS) and identical: keep drainage_area_km2.
        df = df.drop(columns=["drain_area_km2"])
    elif "drain_area_km2" in df.columns:
        df = df.rename(columns={"drain_area_km2": "drainage_area_km2"})
    return df


def reorder_dfms(df: pd.DataFrame) -> pd.DataFrame:
    block = [c for c in DFMS_MEASUREMENT_BLOCK if c in df.columns]
    others = [c for c in df.columns if c not in block]
    insert_at = others.index("measurement_datetime_utc") + 1
    return df[others[:insert_at] + block + others[insert_at:]]


def write_pair(df: pd.DataFrame, name: str) -> None:
    df.to_parquet(OUT / f"{name}.parquet", index=False)
    # QUOTE_NONNUMERIC keeps site_no quoted so spreadsheet tools preserve leading zeros.
    df.to_csv(OUT / f"{name}.csv", index=False, quoting=csv.QUOTE_NONNUMERIC)
    print(f"  {name}: {len(df):>10,} rows x {len(df.columns):>2} cols")


def export(src_name: str, *, is_dfms_measurements: bool = False) -> None:
    df = standardize(pd.read_parquet(SRC / f"{src_name}.parquet"))
    if is_dfms_measurements:
        df = reorder_dfms(df)
    write_pair(df, src_name)


def main() -> None:
    export("dfm_v1")
    export("dfm_v1_us")
    export("dfm_v1_us_all_station_matches")
    export("dfm_v1_brazil_all_station_matches")
    export("dfms_v1_us", is_dfms_measurements=True)
    export("dfms_v1_brazil", is_dfms_measurements=True)
    export("dfms_v1_us_station_matches")
    export("dfms_v1_brazil_station_matches")


if __name__ == "__main__":
    main()
