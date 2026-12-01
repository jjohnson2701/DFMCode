#!/usr/bin/env python3
"""Append the Jan-2026 incremental NWIS pull to the consolidated US table.

Original run: 2026-01-26; re-run 2026-02-05 (output mtimes; no log file).
Inputs : RAW_RDB/rdb_files_update_jan2026/*.rdb, DATA/usgs_dfm_all_measurements.csv
Outputs: DATA/usgs_dfm_all_measurements_merged.{csv,parquet}

New rows are converted to SI (rounded), de-duplicated against the existing table on
(usgs_site_no, measurement_nu), and given station metadata copied from the existing
rows for the same site.
"""
import logging
import sys
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from dfm_paths import DATA, RAW_RDB

UPDATE_DIR = RAW_RDB / "rdb_files_update_jan2026"
EXISTING_FILE = DATA / "usgs_dfm_all_measurements.csv"
OUTPUT_DIR = DATA

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

STATION_METADATA_COLS = ['country', 'agency', 'station_name', 'station_lat', 'station_long', 'state_cd']


def parse_rdb_file_complete(file_path: Path) -> list:
    """Return one dict per USGS data row with a parseable discharge value."""
    measurements = []
    try:
        with open(file_path, 'r', encoding='utf-8', errors='replace') as f:
            lines = f.read().split('\n')

        headers = None
        col_map = {}
        for line in lines:
            if line.startswith('#') or not line.strip():
                continue
            if line.startswith('agency_cd'):
                headers = line.strip().split('\t')
                col_map = {h: i for i, h in enumerate(headers)}
                continue
            if headers and (line.startswith('5s') or line.startswith('15s')):
                continue
            if headers and line.startswith('USGS'):
                parts = line.strip().split('\t')

                def get_val(col):
                    if col in col_map and col_map[col] < len(parts):
                        val = parts[col_map[col]].strip()
                        return val if val else None
                    return None

                def parse_float(val):
                    if val is None:
                        return None
                    try:
                        return float(val)
                    except (ValueError, TypeError):
                        return None

                discharge_cfs = parse_float(get_val('discharge_va'))
                if discharge_cfs is None:
                    continue
                width_ft = parse_float(get_val('chan_width'))
                area_ft2 = parse_float(get_val('chan_area'))
                velocity_fps = parse_float(get_val('chan_velocity'))
                gage_height_ft = parse_float(get_val('gage_height_va'))

                measurements.append({
                    'usgs_site_no': get_val('site_no'),
                    'measurement_datetime_utc': get_val('measurement_dt'),
                    'measurement_nu': get_val('measurement_nu'),
                    'discharge_m3s': round(discharge_cfs * 0.0283168, 6),
                    'measured_width_m': round(width_ft * 0.3048, 3) if width_ft else None,
                    'measured_area_m2': round(area_ft2 * 0.092903, 4) if area_ft2 else None,
                    'measured_velocity_ms': round(velocity_fps * 0.3048, 4) if velocity_fps else None,
                    'gage_height_m': round(gage_height_ft * 0.3048, 4) if gage_height_ft else None,
                    'measured_rating_diff': get_val('measured_rating_diff'),
                    'control_type_cd': get_val('control_type_cd'),
                    'chan_nu': get_val('chan_nu'),
                    'meas_type': get_val('meas_type'),
                    'streamflow_method': get_val('streamflow_method'),
                    'q_meas_used_fg': get_val('q_meas_used_fg'),
                })
    except Exception as e:
        logger.debug(f"Error parsing {file_path}: {e}")
    return measurements


def main():
    update_files = sorted(UPDATE_DIR.glob('*.rdb'))
    logger.info(f"Update files to process: {len(update_files):,}")

    all_new_measurements = []
    with ProcessPoolExecutor(max_workers=16) as executor:
        futures = {executor.submit(parse_rdb_file_complete, f): f for f in update_files}
        for future in as_completed(futures):
            all_new_measurements.extend(future.result())
    logger.info(f"Total new measurements parsed: {len(all_new_measurements):,}")
    if not all_new_measurements:
        logger.warning("No new measurements found!")
        return
    df_new = pd.DataFrame(all_new_measurements)

    df_existing = pd.read_csv(EXISTING_FILE, dtype={'usgs_site_no': str, 'measurement_nu': str})
    logger.info(f"Existing measurements: {len(df_existing):,} rows")

    # Station metadata is not in the incremental RDBs; copy it from existing rows.
    station_metadata = df_existing.groupby('usgs_site_no')[STATION_METADATA_COLS].first().reset_index()
    df_new = df_new.merge(station_metadata, on='usgs_site_no', how='left')
    has_metadata = df_new['station_name'].notna().sum()
    logger.info(f"New measurements with station metadata: {has_metadata:,}/{len(df_new):,}")

    df_new['_key'] = df_new['usgs_site_no'].astype(str) + '_' + df_new['measurement_nu'].astype(str)
    df_existing['_key'] = df_existing['usgs_site_no'].astype(str) + '_' + df_existing['measurement_nu'].astype(str)
    new_only = df_new[~df_new['_key'].isin(set(df_existing['_key']))].copy()
    logger.info(f"Duplicates found (already in existing): {len(df_new) - len(new_only):,}")
    logger.info(f"Truly new measurements to add: {len(new_only):,}")
    new_only = new_only.drop(columns=['_key'])
    df_existing = df_existing.drop(columns=['_key'])

    all_cols = list(df_existing.columns)
    for col in new_only.columns:
        if col not in all_cols:
            all_cols.append(col)
    for col in all_cols:
        if col not in new_only.columns:
            new_only[col] = None
    new_only = new_only[all_cols]

    df_merged = pd.concat([df_existing, new_only], ignore_index=True)
    df_merged = df_merged.sort_values(['usgs_site_no', 'measurement_datetime_utc'])

    df_merged.to_csv(OUTPUT_DIR / 'usgs_dfm_all_measurements_merged.csv', index=False)
    for col in ['usgs_site_no', 'measurement_nu']:
        df_merged[col] = df_merged[col].astype(str)
    df_merged.to_parquet(OUTPUT_DIR / 'usgs_dfm_all_measurements_merged.parquet', index=False)

    logger.info(f"Original measurements: {len(df_existing):,}")
    logger.info(f"New measurements added: {len(new_only):,}")
    logger.info(f"Final total: {len(df_merged):,}")
    logger.info(f"Unique sites: {df_merged['usgs_site_no'].nunique():,}")


if __name__ == "__main__":
    main()
