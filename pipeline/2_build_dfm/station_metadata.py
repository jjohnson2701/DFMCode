"""Unify the schema of DFM.v1 / DFMS.v1 / station_matches and fill station metadata.

Original run: 2026-04-17 ~17:00 UTC (log: docs/logs/station_metadata.log).
Inputs : DATA/Apr15Export/reviewer_response/{dfm_v1,dfms_v1_us,dfms_v1_brazil,
             dfms_v1_us_station_matches,dfms_v1_brazil_station_matches}.parquet,
         DATA/nwis_site_info/batch_*.rdb (NWIS site service: altitude, drainage area),
         INTL/ana_station_inventory_matched.parquet
Outputs: DATA/Apr17Export/{dfm_v1,dfms_v1,dfms_v1_station_matches}.{parquet,csv}

Derives a two-letter `state` (FIPS for USA, state name for BRA), drops basin_code,
fills null altitude_m / drainage_area_km2 from NWIS (USA) or ANA (BRA), and casts
timestamps to datetime64[ns].
"""
import sys
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from dfm_paths import DATA, INTL

APR15 = DATA / "Apr15Export" / "reviewer_response"
OUT = DATA / "Apr17Export"
NWIS_RDB_DIR = DATA / "nwis_site_info"
ANA_INVENTORY = INTL / "ana_station_inventory_matched.parquet"
OUT.mkdir(parents=True, exist_ok=True)

FT_TO_M = 0.3048
SQMI_TO_SQKM = 2.589988

FIPS_TO_USPS = {
    "01": "AL", "02": "AK", "04": "AZ", "05": "AR", "06": "CA",
    "08": "CO", "09": "CT", "10": "DE", "11": "DC", "12": "FL",
    "13": "GA", "15": "HI", "16": "ID", "17": "IL", "18": "IN",
    "19": "IA", "20": "KS", "21": "KY", "22": "LA", "23": "ME",
    "24": "MD", "25": "MA", "26": "MI", "27": "MN", "28": "MS",
    "29": "MO", "30": "MT", "31": "NE", "32": "NV", "33": "NH",
    "34": "NJ", "35": "NM", "36": "NY", "37": "NC", "38": "ND",
    "39": "OH", "40": "OK", "41": "OR", "42": "PA", "44": "RI",
    "45": "SC", "46": "SD", "47": "TN", "48": "TX", "49": "UT",
    "50": "VT", "51": "VA", "53": "WA", "54": "WV", "55": "WI",
    "56": "WY", "60": "AS", "66": "GU", "69": "MP", "72": "PR",
    "78": "VI",
}

BR_STATE_TO_ABBR = {
    "ACRE": "AC", "ALAGOAS": "AL", "AMAPÁ": "AP", "AMAZONAS": "AM",
    "BAHIA": "BA", "CEARÁ": "CE", "DISTRITO FEDERAL": "DF",
    "ESPÍRITO SANTO": "ES", "GOIÁS": "GO", "MARANHÃO": "MA",
    "MATO GROSSO": "MT", "MATO GROSSO DO SUL": "MS", "MINAS GERAIS": "MG",
    "PARÁ": "PA", "PARAÍBA": "PB", "PARANÁ": "PR", "PERNAMBUCO": "PE",
    "PIAUÍ": "PI", "RIO DE JANEIRO": "RJ", "RIO GRANDE DO NORTE": "RN",
    "RIO GRANDE DO SUL": "RS", "RONDÔNIA": "RO", "RORAIMA": "RR",
    "SANTA CATARINA": "SC", "SÃO PAULO": "SP", "SERGIPE": "SE",
    "TOCANTINS": "TO",
}

# Upstream stages serialize these as ISO strings; re-parse to real timestamps
# (timezone-naive, already UTC wall time).
DATETIME_COLS = ["measurement_datetime_utc", "last_measurement_date"]


def load_nwis_site_metadata(rdb_dir: Path) -> pd.DataFrame:
    """One row per site_no with altitude (m) and drainage area (km2) from the
    NWIS site-service RDB batches; first non-null value wins on duplicates."""
    records = []
    for p in sorted(rdb_dir.glob("batch_*.rdb")):
        with open(p, encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
        hdr_idx = next((i for i, l in enumerate(lines) if l.startswith("agency_cd")), None)
        if hdr_idx is None:
            continue
        hdrs = lines[hdr_idx].rstrip("\n").split("\t")
        wanted = {"site_no", "alt_va", "alt_datum_cd", "drain_area_va"}
        if not wanted.issubset(hdrs):
            continue
        idx = {c: hdrs.index(c) for c in wanted}
        for line in lines[hdr_idx + 2:]:
            if not line.strip() or line.startswith("#"):
                continue
            parts = line.rstrip("\n").split("\t")
            if idx["site_no"] >= len(parts):
                continue
            site = parts[idx["site_no"]].strip()
            if not site:
                continue

            def _f(k):
                if idx[k] >= len(parts):
                    return None
                v = parts[idx[k]].strip()
                if not v:
                    return None
                try:
                    return float(v)
                except ValueError:
                    return None

            def _s(k):
                if idx[k] >= len(parts):
                    return None
                v = parts[idx[k]].strip()
                return v or None

            records.append({
                "site_no": site.zfill(8),
                "alt_va": _f("alt_va"),
                "alt_datum_cd": _s("alt_datum_cd"),
                "drain_area_va": _f("drain_area_va"),
            })
    df = pd.DataFrame(records)
    df = df.sort_values(["drain_area_va", "alt_va"], na_position="last")
    df = df.drop_duplicates(subset="site_no", keep="first").reset_index(drop=True)
    df["alt_m_nwis"] = df["alt_va"] * FT_TO_M
    df["da_km2_nwis"] = df["drain_area_va"] * SQMI_TO_SQKM
    return df.set_index("site_no")[["alt_m_nwis", "da_km2_nwis", "alt_datum_cd"]]


def _derive_state(row_country, state_cd_val, state_name_val):
    if row_country == "USA":
        if isinstance(state_cd_val, str) and state_cd_val:
            return FIPS_TO_USPS.get(state_cd_val.zfill(2))
        return None
    if row_country == "BRA":
        if isinstance(state_name_val, str) and state_name_val.strip():
            return BR_STATE_TO_ABBR.get(state_name_val.strip().upper())
        return None
    return None


def add_state_column(df: pd.DataFrame) -> pd.DataFrame:
    """Create `state` from state_cd (USA) or state_name (BRA); drop both sources."""
    empty = pd.Series([None] * len(df), index=df.index, dtype="object")
    scd = df["state_cd"].astype("object") if "state_cd" in df.columns else empty
    snm = df["state_name"].astype("object") if "state_name" in df.columns else empty

    def _norm_cd(v):
        # Brazil rows carry float NaN in state_cd; treat as missing, keep strings.
        if v is None or (isinstance(v, float) and pd.isna(v)):
            return None
        return str(v).strip() if str(v).strip() else None

    scd = scd.map(_norm_cd)
    df["state"] = [_derive_state(c, cd, nm) for c, cd, nm in zip(df["country"], scd, snm)]
    cols_to_drop = [c for c in ("state_cd", "state_name") if c in df.columns]
    if cols_to_drop:
        df = df.drop(columns=cols_to_drop)
    return df


def ensure_country_column(df: pd.DataFrame, default: str) -> pd.DataFrame:
    if "country" in df.columns:
        return df
    df = df.copy()
    df["country"] = default
    return df


def join_us_altitude_da(df: pd.DataFrame, nwis_meta: pd.DataFrame) -> pd.DataFrame:
    """Fill null altitude_m / drainage_area_km2 on USA rows from NWIS."""
    if "altitude_m" not in df.columns:
        df["altitude_m"] = pd.NA
    if "drainage_area_km2" not in df.columns:
        df["drainage_area_km2"] = pd.NA
    df["altitude_m"] = pd.to_numeric(df["altitude_m"], errors="coerce")
    df["drainage_area_km2"] = pd.to_numeric(df["drainage_area_km2"], errors="coerce")

    us_mask = df["country"] == "USA"
    if us_mask.any():
        sites = df.loc[us_mask, "site_no"].astype(str).str.zfill(8)
        nwis_alt = sites.map(nwis_meta["alt_m_nwis"])
        nwis_da = sites.map(nwis_meta["da_km2_nwis"])
        alt_col = df.loc[us_mask, "altitude_m"]
        da_col = df.loc[us_mask, "drainage_area_km2"]
        df.loc[us_mask, "altitude_m"] = alt_col.where(alt_col.notna(), nwis_alt.values)
        df.loc[us_mask, "drainage_area_km2"] = da_col.where(da_col.notna(), nwis_da.values)
    return df


def join_br_altitude_da(df: pd.DataFrame, ana: pd.DataFrame) -> pd.DataFrame:
    """Fill null altitude_m / drainage_area_km2 on BRA rows from the ANA inventory."""
    ana_lookup = ana.set_index(ana["Codigo_str"].astype(str))[["Altitude", "AreaDrenagem"]]
    br_mask = df["country"] == "BRA"
    if br_mask.any():
        sites = df.loc[br_mask, "site_no"].astype(str)
        ana_alt = sites.map(ana_lookup["Altitude"])
        ana_da = sites.map(ana_lookup["AreaDrenagem"])
        alt_col = df.loc[br_mask, "altitude_m"]
        da_col = df.loc[br_mask, "drainage_area_km2"]
        df.loc[br_mask, "altitude_m"] = alt_col.where(alt_col.notna(), ana_alt.values)
        df.loc[br_mask, "drainage_area_km2"] = da_col.where(da_col.notna(), ana_da.values)
    return df


def drop_basin_code(df: pd.DataFrame) -> pd.DataFrame:
    return df.drop(columns=["basin_code"]) if "basin_code" in df.columns else df


def reorder_columns(df: pd.DataFrame, leading: list) -> pd.DataFrame:
    head = [c for c in leading if c in df.columns]
    return df[head + [c for c in df.columns if c not in head]]


def cast_datetime_cols(df: pd.DataFrame, cols=DATETIME_COLS) -> pd.DataFrame:
    # format="ISO8601" is required: dfms_us carries space-separated timestamps
    # ("2022-06-30 23:02:00") and dfms_br T-separated ("1986-03-22T07:00:00").
    # pandas >= 2.0 infers the format from the first non-null value and applies it
    # uniformly, silently coercing the other partition to NaT (pandas 2.2.3).
    for c in cols:
        if c in df.columns and not pd.api.types.is_datetime64_any_dtype(df[c]):
            df[c] = pd.to_datetime(df[c], errors="coerce", format="ISO8601")
    return df


def write_both(df: pd.DataFrame, stem: str):
    # Force nanosecond resolution so parquet stores [ns] and the CSV uses one
    # uniform timestamp format (no date-only shorthand for midnight).
    for c in df.columns:
        if pd.api.types.is_datetime64_any_dtype(df[c]) and df[c].dtype != "datetime64[ns]":
            df[c] = df[c].astype("datetime64[ns]")
    tbl = pa.Table.from_pandas(df, preserve_index=False)
    pq.write_table(tbl, OUT / f"{stem}.parquet", version="2.6", write_statistics=True)
    df.to_csv(OUT / f"{stem}.csv", index=False, date_format="%Y-%m-%d %H:%M:%S")
    print(f"wrote {stem}: {len(df):,} rows, {len(df.columns)} cols")


def build_site_to_state_lookup(measurements_df: pd.DataFrame) -> pd.Series:
    """site_no -> modal state, from a measurements table that already has `state`."""
    g = measurements_df.dropna(subset=["state"]).groupby("site_no")["state"]
    return g.agg(lambda s: s.mode().iloc[0] if len(s.mode()) else None)


def main():
    nwis_meta = load_nwis_site_metadata(NWIS_RDB_DIR)
    print(f"NWIS site metadata: {len(nwis_meta):,} sites; "
          f"alt_m: {nwis_meta['alt_m_nwis'].notna().sum():,}; "
          f"da_km2: {nwis_meta['da_km2_nwis'].notna().sum():,}")

    ana = pd.read_parquet(ANA_INVENTORY, engine="pyarrow")
    ana["Codigo_str"] = ana["Codigo_str"].astype(str)
    print(f"ANA inventory: {len(ana):,} stations; Altitude: {ana['Altitude'].notna().sum():,}; "
          f"AreaDrenagem: {ana['AreaDrenagem'].notna().sum():,}")

    dfm = pd.read_parquet(APR15 / "dfm_v1.parquet", engine="pyarrow")
    print(f"dfm_v1 read: {len(dfm):,} rows, country counts: {dict(dfm['country'].value_counts())}")
    dfm = add_state_column(dfm)
    dfm = drop_basin_code(dfm)
    dfm = join_us_altitude_da(dfm, nwis_meta)
    dfm = join_br_altitude_da(dfm, ana)
    dfm = reorder_columns(dfm, ["country", "agency", "site_no", "station_name", "state"])
    write_both(dfm, "dfm_v1")

    dfms_us = ensure_country_column(pd.read_parquet(APR15 / "dfms_v1_us.parquet", engine="pyarrow"), "USA")
    dfms_br = ensure_country_column(pd.read_parquet(APR15 / "dfms_v1_brazil.parquet", engine="pyarrow"), "BRA")
    dfms = pd.concat([dfms_us, dfms_br], ignore_index=True, sort=False)
    dfms = add_state_column(dfms)
    dfms = drop_basin_code(dfms)
    dfms = join_us_altitude_da(dfms, nwis_meta)
    dfms = join_br_altitude_da(dfms, ana)
    dfms = reorder_columns(dfms, ["country", "agency", "site_no", "station_name", "state"])
    dfms = cast_datetime_cols(dfms)
    write_both(dfms, "dfms_v1")

    sm_us = ensure_country_column(pd.read_parquet(APR15 / "dfms_v1_us_station_matches.parquet", engine="pyarrow"), "USA")
    sm_br = ensure_country_column(pd.read_parquet(APR15 / "dfms_v1_brazil_station_matches.parquet", engine="pyarrow"), "BRA")
    sm = pd.concat([sm_us, sm_br], ignore_index=True, sort=False)
    # station_matches has no state_cd / state_name: take state from the measurements.
    sm["state"] = sm["site_no"].astype(str).map(build_site_to_state_lookup(dfms))
    sm["altitude_m"] = pd.to_numeric(pd.Series(pd.NA, index=sm.index), errors="coerce")
    sm = join_us_altitude_da(sm, nwis_meta)
    sm = join_br_altitude_da(sm, ana)
    sm = reorder_columns(sm, ["country", "site_no", "state"])
    sm = cast_datetime_cols(sm)
    write_both(sm, "dfms_v1_station_matches")


if __name__ == "__main__":
    main()
