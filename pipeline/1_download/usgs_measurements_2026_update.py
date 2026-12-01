#!/usr/bin/env python3
# HISTORICAL: the USGS nwis/measurements service this script calls was retired in 2026; kept as the record of the request.
"""Incremental per-site pull of USGS field measurements made after a given date.

Original run: 2026-01-25 22:24 -> 2026-01-26 00:02, --begin-date 2025-02-01
(log: download_jan2026.log; 73,833 sites, 10,505 with new data,
68,376 measurements, 41 errors).

Input : RAW_RDB/rdb_files_feb2025_backup/*.rdb  (site list = existing file stems)
Output: RAW_RDB/rdb_files_update_jan2026/<site_no>.rdb  (only sites with >= 1 new row)
        DATA/download_recent_<timestamp>.txt              (log)

Endpoint (retired by USGS in early 2026):
  https://nwis.waterdata.usgs.gov/nwis/measurements  format=rdb_expanded, begin_date=...
"""
import argparse
import logging
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from dfm_paths import DATA, RAW_RDB

EXISTING_RDB_DIR = RAW_RDB / "rdb_files_feb2025_backup"
UPDATE_DIR = RAW_RDB / "rdb_files_update_jan2026"
LOG_DIR = DATA

NWIS_URL = "https://nwis.waterdata.usgs.gov/nwis/measurements"
MIN_DELAY = 0.2
MAX_RETRIES = 3

logger = logging.getLogger(__name__)


def download_recent(site_no: str, begin_date: str) -> dict:
    result = {"site_no": site_no, "success": False, "measurements": 0,
              "no_recent_data": False, "error": None}
    output_file = UPDATE_DIR / f"{site_no}.rdb"
    if output_file.exists():
        result["success"] = True
        result["measurements"] = -1
        return result

    params = {"site_no": site_no, "agency_cd": "USGS",
              "format": "rdb_expanded", "begin_date": begin_date}
    for attempt in range(MAX_RETRIES):
        try:
            response = requests.get(NWIS_URL, params=params, timeout=30)
            if response.status_code == 200:
                content = response.text
                if content.strip().startswith("<!DOCTYPE") or "<html" in content[:500]:
                    if "No data were found" in content or "no data" in content.lower():
                        result.update(success=True, no_recent_data=True, measurements=0)
                    else:
                        result["error"] = "HTML error page (site not found)"
                    return result
                if not (content.startswith("#") or "agency_cd" in content):
                    result["error"] = "Invalid response format"
                    return result
                n = sum(1 for l in content.split("\n") if l.startswith("USGS"))
                if n > 0:
                    output_file.write_text(content)
                    result.update(success=True, measurements=n)
                else:
                    result.update(success=True, no_recent_data=True, measurements=0)
                time.sleep(MIN_DELAY)
                return result
            elif response.status_code == 404:
                result["error"] = "Not found (404)"
                return result
            else:
                result["error"] = f"HTTP {response.status_code}"
                time.sleep(2 ** attempt)
        except requests.exceptions.Timeout:
            result["error"] = "Timeout"
            time.sleep(2 ** attempt)
        except requests.exceptions.RequestException as e:
            result["error"] = str(e)
            time.sleep(2 ** attempt)
    return result


def main():
    ap = argparse.ArgumentParser(description="Download recent USGS measurements")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--begin-date", type=str, default="2025-02-01")
    ap.add_argument("--limit", type=int, default=None)
    args = ap.parse_args()

    UPDATE_DIR.mkdir(parents=True, exist_ok=True)
    log_file = LOG_DIR / f"download_recent_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt"
    logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s",
                        handlers=[logging.FileHandler(log_file), logging.StreamHandler()])

    sites = sorted(f.stem for f in EXISTING_RDB_DIR.glob("*.rdb"))
    if args.limit:
        sites = sites[:args.limit]
    logger.info(f"Begin date filter: {args.begin_date}; sites: {len(sites):,}; "
                f"workers: {args.workers}; output: {UPDATE_DIR}")

    start = datetime.now()
    with_data = no_data = skipped = errors = total = 0
    error_list = []
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(download_recent, s, args.begin_date): s for s in sites}
        for i, fut in enumerate(as_completed(futures), 1):
            r = fut.result()
            if r["success"]:
                if r["measurements"] == -1:
                    skipped += 1
                elif r["measurements"] > 0:
                    with_data += 1
                    total += r["measurements"]
                else:
                    no_data += 1
            else:
                errors += 1
                error_list.append((r["site_no"], r["error"]))
            if i % 500 == 0 or i == len(sites):
                logger.info(f"Progress: {i:,}/{len(sites):,} | With data: {with_data:,} | "
                            f"No new: {no_data:,} | Errors: {errors} | Measurements: {total:,}")

    logger.info(f"Total sites processed: {len(sites):,}")
    logger.info(f"Sites with new measurements: {with_data:,}")
    logger.info(f"Sites with no new measurements: {no_data:,}")
    logger.info(f"Already processed (skipped): {skipped:,}")
    logger.info(f"Errors: {errors}")
    logger.info(f"Total new measurements found: {total:,}")
    logger.info(f"Total time: {(datetime.now() - start).total_seconds() / 60:.1f} minutes")
    for site, err in error_list[:20]:
        logger.info(f"  {site}: {err}")


if __name__ == "__main__":
    main()
