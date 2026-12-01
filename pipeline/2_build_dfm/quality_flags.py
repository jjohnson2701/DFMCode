"""Add data_quality_flag to DFM.v1 and reinsert the 7 Brazilian entry-error records.

Original run: 2026-04-15 18:13-18:20 UTC (see Apr15Export/reviewer_response/task_summary.md).
Inputs : DATA/Apr15Export/{dfm_v1,dfm_v1_us}.parquet,
         INTL/Brazildischarge_measurements-fulldatabase.xlsx.csv  (export provided by the
             Servico Geologico do Brasil; not in this repository),
         INTL/ana_station_inventory_matched.parquet
Outputs: DATA/Apr15Export/reviewer_response/{dfm_v1,dfm_v1_us}.{parquet,csv}

Flags: extreme_qva_ratio when (v*A)/Q falls outside [0.01, 100]; entry_error for the
seven Brazilian rows with width > 5,000 m that had been dropped upstream.
"""
from __future__ import annotations

import csv
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from dfm_paths import DATA, INTL

APR = DATA / "Apr15Export"
OUT = APR / "reviewer_response"
OUT.mkdir(parents=True, exist_ok=True)
RAW_CSV = INTL / "Brazildischarge_measurements-fulldatabase.xlsx.csv"
ANA_INV = INTL / "ana_station_inventory_matched.parquet"


def extreme_qva_mask(df: pd.DataFrame) -> pd.Series:
    """Same filter as the Q=vA validation figure: Q, v, A non-null and non-zero,
    Q > 0, v*A > 0, and (v*A)/Q outside [0.01, 100]."""
    Q = df["discharge_m3s"]
    v = df["measured_velocity_ms"]
    A = df["measured_area_m2"]
    step1 = Q.notna() & v.notna() & A.notna() & (Q != 0) & (v != 0) & (A != 0)
    q_calc = v * A
    eligible = step1 & (Q > 0) & (q_calc > 0)
    ratio = q_calc / Q
    return eligible & ((ratio > 100) | (ratio < 0.01))


def build_entry_error_rows(dfm_template: pd.DataFrame) -> pd.DataFrame:
    """Rebuild the 7 width > 5,000 m Brazilian records from the SGB CSV in the
    dfm_v1 schema, enriched with ANA inventory metadata."""
    raw = pd.read_csv(RAW_CSV, low_memory=False)
    raw.columns = [c.strip() for c in raw.columns]
    big = raw[raw["Widht_m"] > 5000].copy()
    assert len(big) == 7, f"Expected 7 width>5000 records, found {len(big)}"

    big["site_no"] = big["EstacaoCodigo"].astype(str)
    big["measurement_nu"] = big["Number_of_measure"].astype("Int64").astype(str)
    big["measurement_datetime_utc"] = pd.to_datetime(
        big["DATE"] + " " + big["TIME"].astype(str), errors="coerce")

    rows = pd.DataFrame({
        "country": "BRA",
        "agency": "ANA",
        "site_no": big["site_no"].values,
        "state_cd": None,
        "measurement_datetime_utc": big["measurement_datetime_utc"].values,
        "measurement_nu": big["measurement_nu"].values,
        "discharge_m3s": big["FLOW_m3/s"].astype(float).values,
        "measured_width_m": big["Widht_m"].astype(float).values,
        "measured_area_m2": big["Wet_Area_m2"].astype(float).values,
        "measured_velocity_ms": big["Flow_Speed_m/s"].astype(float).values,
        "calculated_depth_m": big["Depth_m"].astype(float).values,
        "gage_height_m": big["Water_level_meters"].astype(float).values,
        "chan_nu": None,
        "measured_rating_diff": None,
        "control_type_cd": None,
        "meas_type": None,
        "streamflow_method": None,
        "q_meas_used_fg": None,
    })

    inv = pd.read_parquet(ANA_INV)
    inv_m = inv[["Codigo_str", "Nome", "Latitude", "Longitude", "RioNome", "BaciaCodigo",
                 "SubBaciaCodigo", "nmEstado", "nmMunicipio", "AreaDrenagem", "Altitude"]].rename(
        columns={
            "Codigo_str": "site_no",
            "Nome": "station_name",
            "Latitude": "station_lat",
            "Longitude": "station_long",
            "RioNome": "river_name",
            "BaciaCodigo": "basin_code",
            "SubBaciaCodigo": "sub_basin_code",
            "nmEstado": "state_name",
            "nmMunicipio": "municipality",
            "AreaDrenagem": "drainage_area_km2",
            "Altitude": "altitude_m",
        })
    rows = rows.merge(inv_m, on="site_no", how="left")
    return rows.reindex(columns=dfm_template.columns)


def main() -> None:
    dfm = pd.read_parquet(APR / "dfm_v1.parquet")
    dfm_us = pd.read_parquet(APR / "dfm_v1_us.parquet")

    dfm["data_quality_flag"] = "pass"
    extreme = extreme_qva_mask(dfm)
    dfm.loc[extreme, "data_quality_flag"] = "extreme_qva_ratio"
    print(f"extreme_qva_ratio: {extreme.sum():,} records "
          f"by country: {dfm.loc[extreme, 'country'].value_counts().to_dict()}")

    entry_rows = build_entry_error_rows(dfm)
    entry_rows["data_quality_flag"] = "entry_error"
    dfm_full = pd.concat([dfm, entry_rows], ignore_index=True)
    print(f"dfm_v1: {len(dfm_full):,} rows (was {len(dfm):,}, +{len(entry_rows)})")
    print(pd.crosstab(dfm_full["country"], dfm_full["data_quality_flag"]))

    dfm_us["data_quality_flag"] = "pass"
    extreme_us = extreme_qva_mask(dfm_us)
    dfm_us.loc[extreme_us, "data_quality_flag"] = "extreme_qva_ratio"
    print(f"dfm_v1_us extreme_qva_ratio: {extreme_us.sum():,} records")

    for df, name in [(dfm_full, "dfm_v1"), (dfm_us, "dfm_v1_us")]:
        df.to_parquet(OUT / f"{name}.parquet", index=False)
        df.to_csv(OUT / f"{name}.csv", index=False, quoting=csv.QUOTE_NONNUMERIC)


if __name__ == "__main__":
    main()
