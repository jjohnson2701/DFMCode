"""Parse the NWIS site-info RDB batches and merge drainage area into the DFM measurements.

Original run: 2026-02-24 (output mtime 19:21 UTC; stdout only).

Input : DATA/nwis_site_info/batch_*.rdb, DATA/usgs_dfm_all_measurements_merged.parquet
Output: DATA/usgs_dfm_all_measurements_merged_da.parquet  (+ drain_area_sqmi, drain_area_km2)

Where a site appears in several batches the first non-null drainage area is kept.
"""
import logging
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from dfm_paths import DATA

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger(__name__)

SQMI_TO_KM2 = 2.58999


def parse_nwis_rdb_batch(file_path: Path) -> pd.DataFrame:
    """One site-info RDB file -> DataFrame(site_no, drain_area_sqmi, drain_area_km2)."""
    if not file_path.exists():
        return pd.DataFrame()
    try:
        with open(file_path, encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
    except Exception as e:
        logger.warning(f"Could not read {file_path}: {e}")
        return pd.DataFrame()

    header_idx = next((i for i, l in enumerate(lines) if l.startswith("agency_cd")), None)
    if header_idx is None:
        return pd.DataFrame()
    headers = lines[header_idx].strip().split("\t")
    if "site_no" not in headers or "drain_area_va" not in headers:
        return pd.DataFrame()
    site_idx = headers.index("site_no")
    da_idx = headers.index("drain_area_va")

    records = []
    for line in lines[header_idx + 2:]:          # +2 skips the RDB format line
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split("\t")
        site_no = parts[site_idx].strip().zfill(8) if site_idx < len(parts) else None
        if not site_no:
            continue
        raw_da = parts[da_idx].strip() if da_idx < len(parts) else ""
        drain_area_sqmi = None
        if raw_da:
            try:
                drain_area_sqmi = float(raw_da)
            except ValueError:
                pass
        records.append({"site_no": site_no, "drain_area_sqmi": drain_area_sqmi})

    if not records:
        return pd.DataFrame()
    df = pd.DataFrame(records)
    df["drain_area_km2"] = df["drain_area_sqmi"] * SQMI_TO_KM2
    return df


def collect_drainage_areas(batch_dir: Path) -> pd.DataFrame:
    """Parse every batch_*.rdb in batch_dir; one row per site, first non-null DA kept."""
    batch_files = sorted(batch_dir.glob("batch_*.rdb"))
    logger.info(f"Parsing {len(batch_files)} batch files from {batch_dir}")
    frames = [df for df in (parse_nwis_rdb_batch(f) for f in batch_files) if len(df) > 0]
    if not frames:
        logger.warning("No data parsed from batch files")
        return pd.DataFrame(columns=["site_no", "drain_area_sqmi", "drain_area_km2"])
    combined = pd.concat(frames, ignore_index=True)
    combined = combined.sort_values("drain_area_sqmi", na_position="last")
    combined = combined.drop_duplicates(subset="site_no", keep="first")
    logger.info(f"Total unique stations: {len(combined):,}, "
                f"with DA: {combined['drain_area_km2'].notna().sum():,}")
    return combined.reset_index(drop=True)


def main(batch_dir: Path, input_parquet: Path, output_parquet: Path):
    da = collect_drainage_areas(batch_dir)
    dfm = pd.read_parquet(input_parquet)
    logger.info(f"{len(dfm):,} rows, {dfm['usgs_site_no'].nunique():,} unique stations")
    da["site_no"] = da["site_no"].str.zfill(8)
    dfm = dfm.merge(da[["site_no", "drain_area_sqmi", "drain_area_km2"]],
                    left_on="usgs_site_no", right_on="site_no", how="left").drop(columns=["site_no"])
    matched = dfm["drain_area_km2"].notna().sum()
    logger.info(f"Rows with DA: {matched:,}/{len(dfm):,}; stations with DA: "
                f"{dfm.loc[dfm['drain_area_km2'].notna(), 'usgs_site_no'].nunique():,}")
    dfm.to_parquet(output_parquet, index=False)
    logger.info(f"Saved {output_parquet}")


if __name__ == "__main__":
    main(batch_dir=DATA / "nwis_site_info",
         input_parquet=DATA / "usgs_dfm_all_measurements_merged.parquet",
         output_parquet=DATA / "usgs_dfm_all_measurements_merged_da.parquet")
