#!/usr/bin/env python3
"""Consolidate the per-site NWIS RDB cache into one US measurement table.

Original run: 2026-01-25 22:05-22:10 (log: processing_log.txt).
Inputs : RAW_RDB/rdb_files/*.rdb (Feb-2025 harvest), RAW_RDB/all_stations.csv (NWIS site list)
Outputs: DATA/usgs_dfm_all_measurements.{csv,parquet}, DATA/processing_log.txt

Converts US customary units to SI, derives depth = area / width, converts local
timestamps to UTC, and joins station name, coordinates and state from the site list.
"""
import argparse
import logging
import sys
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import List, Optional

import numpy as np
import pandas as pd
import pytz

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from dfm_paths import DATA, RAW_RDB

RDB_DIR = RAW_RDB / "rdb_files"
METADATA_FILE = RAW_RDB / "all_stations.csv"
OUTPUT_DIR = DATA

FT_TO_M = 0.3048
CFS_TO_CMS = 0.0283168
SQFT_TO_SQM = 0.092903
FPS_TO_MPS = 0.3048

TZ_MAP = {
    'EST': 'US/Eastern', 'EDT': 'US/Eastern',
    'CST': 'US/Central', 'CDT': 'US/Central',
    'MST': 'US/Mountain', 'MDT': 'US/Mountain',
    'PST': 'US/Pacific', 'PDT': 'US/Pacific',
    'AKST': 'US/Alaska', 'AKDT': 'US/Alaska',
    'HST': 'US/Hawaii', 'AST': 'America/Puerto_Rico',
    'ChST': 'Pacific/Guam',
}

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[logging.FileHandler(OUTPUT_DIR / 'processing_log.txt'), logging.StreamHandler()],
)
logger = logging.getLogger(__name__)


def parse_rdb_file(rdb_file: Path) -> Optional[pd.DataFrame]:
    """Return one row per measurement with a discharge value, or None if the file
    has no RDB header, lacks the required columns, or yields no rows."""
    measurements = []
    site_no = rdb_file.stem
    try:
        with open(rdb_file, 'r', errors='replace') as f:
            lines = f.readlines()

        header_idx = next((i for i, l in enumerate(lines) if l.startswith('agency_cd\tsite_no')), None)
        if header_idx is None:
            return None
        headers = lines[header_idx].strip().split('\t')
        col_map = {col: idx for idx, col in enumerate(headers)}
        if not all(col in col_map for col in ('measurement_dt', 'discharge_va')):
            return None

        # header_idx + 1 is the RDB format line (5s, 15s, ...)
        for line in lines[header_idx + 2:]:
            if not line.strip() or line.startswith('#'):
                continue
            parts = line.strip().split('\t')

            def get_val(col):
                if col in col_map and col_map[col] < len(parts):
                    val = parts[col_map[col]].strip()
                    return val if val else None
                return None

            def get_float(col):
                val = get_val(col)
                if val:
                    try:
                        return float(val)
                    except (ValueError, TypeError):
                        pass
                return None

            discharge = get_float('discharge_va')
            if discharge is None:
                continue
            measurements.append({
                'usgs_site_no': site_no.zfill(8),
                'measurement_nu': get_val('measurement_nu'),
                'measurement_dt': get_val('measurement_dt'),
                'tz_cd': get_val('tz_cd'),
                'discharge_cfs': discharge,
                'gage_height_ft': get_float('gage_height_va'),
                'chan_width_ft': get_float('chan_width'),
                'chan_area_sqft': get_float('chan_area'),
                'chan_velocity_fps': get_float('chan_velocity'),
                'chan_nu': get_float('chan_nu') or 1,
                'measured_rating_diff': get_val('measured_rating_diff'),
                'control_type_cd': get_val('control_type_cd'),
                'meas_type': get_val('meas_type'),
                'streamflow_method': get_val('streamflow_method'),
                'q_meas_used_fg': get_val('q_meas_used_fg'),
            })

        if not measurements:
            return None
        return pd.DataFrame(measurements)
    except Exception as e:
        logger.debug(f"Error parsing {rdb_file}: {e}")
        return None


def convert_to_utc(dt_str: str, tz_cd: str) -> Optional[datetime]:
    """Localize the NWIS wall-clock time using tz_cd and convert to UTC.
    Unknown tz codes are left naive; unparseable strings become None."""
    if not dt_str or pd.isna(dt_str):
        return None
    try:
        if len(dt_str) == 10:
            dt = datetime.strptime(dt_str, '%Y-%m-%d')
        elif len(dt_str) == 19:
            dt = datetime.strptime(dt_str, '%Y-%m-%d %H:%M:%S')
        else:
            dt = datetime.strptime(dt_str[:19], '%Y-%m-%d %H:%M:%S')
        if tz_cd and tz_cd in TZ_MAP:
            dt = pytz.timezone(TZ_MAP[tz_cd]).localize(dt).astimezone(pytz.UTC)
        return dt
    except Exception:
        return None


def process_batch(rdb_files: List[Path]) -> pd.DataFrame:
    dfs = [df for df in (parse_rdb_file(f) for f in rdb_files) if df is not None]
    return pd.concat(dfs, ignore_index=True) if dfs else pd.DataFrame()


def main():
    parser = argparse.ArgumentParser(description='Consolidate all USGS DFM data')
    parser.add_argument('--workers', type=int, default=8)
    parser.add_argument('--limit', type=int, default=None, help='Limit files for testing')
    args = parser.parse_args()

    logger.info("CONSOLIDATE ALL US DISCHARGE FIELD MEASUREMENTS")
    rdb_files = sorted(RDB_DIR.glob('*.rdb'))
    logger.info(f"Found {len(rdb_files):,} RDB files to process")
    if args.limit:
        rdb_files = rdb_files[:args.limit]

    metadata = pd.read_csv(METADATA_FILE, dtype={'site_no': str}, low_memory=False)
    metadata['site_no'] = metadata['site_no'].str.zfill(8)
    logger.info(f"Loaded metadata for {len(metadata):,} stations")

    batch_size = 100
    batches = [rdb_files[i:i + batch_size] for i in range(0, len(rdb_files), batch_size)]
    all_dfs = []
    files_with_data = 0
    with ProcessPoolExecutor(max_workers=args.workers) as executor:
        futures = {executor.submit(process_batch, batch): batch for batch in batches}
        for future in as_completed(futures):
            df = future.result()
            if len(df) > 0:
                all_dfs.append(df)
                files_with_data += len(df['usgs_site_no'].unique())
    logger.info(f"Processing complete: {files_with_data:,} files with data, "
                f"{len(rdb_files) - files_with_data:,} empty/errors")

    df = pd.concat(all_dfs, ignore_index=True)
    logger.info(f"Total measurements: {len(df):,}")

    df['discharge_m3s'] = df['discharge_cfs'] * CFS_TO_CMS
    df['gage_height_m'] = df['gage_height_ft'] * FT_TO_M
    df['measured_width_m'] = df['chan_width_ft'] * FT_TO_M
    df['measured_area_m2'] = df['chan_area_sqft'] * SQFT_TO_SQM
    df['measured_velocity_ms'] = df['chan_velocity_fps'] * FPS_TO_MPS
    df['calculated_depth_m'] = df['measured_area_m2'] / df['measured_width_m']
    df.loc[~np.isfinite(df['calculated_depth_m']), 'calculated_depth_m'] = np.nan
    df['measurement_datetime_utc'] = df.apply(
        lambda r: convert_to_utc(r['measurement_dt'], r['tz_cd']), axis=1)

    df = df.merge(
        metadata[['site_no', 'station_nm', 'dec_lat_va', 'dec_long_va', 'state_cd']],
        left_on='usgs_site_no', right_on='site_no', how='left')
    df['country'] = 'USA'
    df['agency'] = 'USGS'
    df = df.rename(columns={'station_nm': 'station_name',
                            'dec_lat_va': 'station_lat',
                            'dec_long_va': 'station_long'})

    final_cols = [
        'country', 'agency', 'usgs_site_no', 'station_name', 'station_lat', 'station_long',
        'state_cd', 'measurement_datetime_utc', 'measurement_nu', 'discharge_m3s',
        'measured_width_m', 'measured_area_m2', 'measured_velocity_ms', 'calculated_depth_m',
        'gage_height_m', 'chan_nu', 'measured_rating_diff', 'control_type_cd',
        'meas_type', 'streamflow_method', 'q_meas_used_fg',
    ]
    df = df[[c for c in final_cols if c in df.columns]]

    csv_path = OUTPUT_DIR / 'usgs_dfm_all_measurements.csv'
    df.to_csv(csv_path, index=False)
    try:
        df.to_parquet(OUTPUT_DIR / 'usgs_dfm_all_measurements.parquet', index=False)
    except Exception as e:
        logger.warning(f"Could not save parquet: {e}")

    logger.info(f"Total measurements: {len(df):,}")
    logger.info(f"Unique stations: {df['usgs_site_no'].nunique():,}")
    logger.info(f"Output saved to: {csv_path}")


if __name__ == "__main__":
    main()
