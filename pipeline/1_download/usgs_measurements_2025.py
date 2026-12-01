#!/usr/bin/env python3
# HISTORICAL: the USGS nwis/measurements service this script calls was retired in 2026; kept as the record of the request.
"""Full per-site harvest of USGS discharge field measurements (legacy NWIS RDB).

Original run: 2025-02-25 00:45-19:20 (see docs/HOW_IT_WAS_BUILT.md for the log).
Consolidated from the original eight-module harvester; per-station summary files,
the statistics CSV and the performance monitor were dropped, everything that decides
what gets fetched and written is unchanged.

Input : all_stations.csv (NWIS site list; site_no is the second column)
Output: <output>/rdb_files/<site_no>.rdb  - only for sites whose RDB has a parseable
                                            discharge value
        <output>/processed_stations.txt  - append-only resume log
        <output>/stations_with_data.txt  - sites with any of discharge/width/area/velocity

Endpoint (retired by USGS in early 2026):
  https://waterdata.usgs.gov/nwis/measurements?site_no=<8-digit>&agency_cd=USGS&format=rdb_expanded
No client-side rate limit was applied beyond the thread count; config.py declared
60 requests/minute but nothing enforced it.
"""
import argparse
import logging
import os
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from dfm_paths import RAW_RDB

REQUEST_TIMEOUT = 30
BATCH_SIZE = 100          # stations submitted to the pool per batch
FILE_WRITE_BATCH = 50     # RDB responses buffered before a batched write


def configure_http_session() -> requests.Session:
    session = requests.Session()
    retry = Retry(total=3, backoff_factor=1, status_forcelist=[429, 500, 502, 503, 504])
    adapter = HTTPAdapter(pool_connections=400, pool_maxsize=400,
                          max_retries=retry, pool_block=False)
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    return session


def read_site_list(path: str) -> list[str]:
    stations = []
    with open(path) as f:
        next(f)
        for line in f:
            parts = line.strip().split(",")
            if len(parts) > 1:
                site = parts[1].strip()
                if site and site != "0000USGS":
                    stations.append(site)
    return list(dict.fromkeys(stations))


def parse_rdb(rdb_text: str) -> dict:
    """Presence flags from the expanded-RDB body. Fixed column positions
    (measurement_dt=3, discharge_va=9, chan_width=11, chan_area=12, chan_velocity=13)
    as in the original parser."""
    flags = {"has_discharge": False, "has_width": False, "has_area": False, "has_velocity": False}
    header_found = format_line_found = False
    for line in rdb_text.split("\n"):
        if not line or line.startswith("#"):
            continue
        if not header_found and "agency_cd" in line:
            header_found = True
            continue
        if header_found and not format_line_found and "5s" in line:
            format_line_found = True
            continue
        if header_found and format_line_found and "\t" in line:
            fields = line.strip().split("\t")
            if len(fields) < 14:
                continue
            for key, idx in (("has_discharge", 9), ("has_width", 11),
                             ("has_area", 12), ("has_velocity", 13)):
                val = fields[idx].strip()
                if val and val != "Unspecified":
                    try:
                        float(val)
                        flags[key] = True
                    except ValueError:
                        pass
    return flags


class Harvester:
    def __init__(self, output_dir: str, session: requests.Session):
        self.output_dir = output_dir
        self.rdb_dir = os.path.join(output_dir, "rdb_files")
        os.makedirs(self.rdb_dir, exist_ok=True)
        self.session = session
        self.success = self.error = self.with_discharge = 0
        self._buffer = []
        self._lock = threading.Lock()

    def process_station(self, site_no: str):
        """Returns (site_no, flags) or None on error / no data."""
        try:
            site_no = site_no.strip()
            if not site_no.isdigit():
                logging.error(f"Invalid station ID format: {site_no}")
                self.error += 1
                return None
            site_no = site_no.zfill(8)
            url = (f"https://waterdata.usgs.gov/nwis/measurements?site_no={site_no}"
                   f"&agency_cd=USGS&format=rdb_expanded")
            response = self.session.get(url, timeout=REQUEST_TIMEOUT)
            if response.status_code != 200:
                logging.error(f"HTTP error {response.status_code} for station {site_no}")
                self.error += 1
                return None
            if "No sites found" in response.text:
                return None
            flags = parse_rdb(response.text)
            if flags["has_discharge"]:
                self._buffer.append((site_no, response.text))
                if len(self._buffer) >= FILE_WRITE_BATCH:
                    self.flush()
                self.with_discharge += 1
            self.success += 1
            return site_no, flags
        except Exception as e:
            logging.error(f"Error processing station {site_no}: {e}")
            self.error += 1
            return None

    def flush(self):
        with self._lock:
            for site_no, content in self._buffer:
                with open(os.path.join(self.rdb_dir, f"{site_no}.rdb"), "w",
                          buffering=1024 * 1024) as f:
                    f.write(content)
            self._buffer = []


def write_stations_with_data(records, path):
    with open(path, "w") as f:
        for site_no, flags in records:
            if any(flags.values()):
                f.write(f"{site_no}\n")


def main():
    ap = argparse.ArgumentParser(description="USGS field-measurement harvester")
    ap.add_argument("--input", "-i", required=True, help="station list CSV (site_no in column 2)")
    ap.add_argument("--output", "-o", default=str(RAW_RDB))
    ap.add_argument("--threads", "-t", type=int, default=100)
    ap.add_argument("--resume", "-r", action="store_true")
    ap.add_argument("--start-index", type=int, default=0)
    ap.add_argument("--end-index", type=int, default=None)
    args = ap.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s",
                        handlers=[logging.StreamHandler(), logging.FileHandler("usgs_collector.log")])
    os.makedirs(args.output, exist_ok=True)
    processed_path = os.path.join(args.output, "processed_stations.txt")
    with_data_path = os.path.join(args.output, "stations_with_data.txt")

    processed = set()
    if args.resume and os.path.exists(processed_path):
        processed = {l.strip() for l in open(processed_path)}

    stations = read_site_list(args.input)
    if not stations:
        logging.error("No valid station IDs found in input file")
        return
    logging.info(f"Found {len(stations)} unique stations to process")
    end = args.end_index if args.end_index is not None else len(stations)
    stations = stations[args.start_index:end]

    harvester = Harvester(args.output, configure_http_session())
    records = []
    submitted = 0
    with ThreadPoolExecutor(max_workers=args.threads) as pool:
        try:
            for i in range(0, len(stations), BATCH_SIZE):
                futures = []
                for site in stations[i:i + BATCH_SIZE]:
                    if site in processed:
                        continue
                    futures.append(pool.submit(harvester.process_station, site))
                    submitted += 1
                for fut in futures:
                    try:
                        result = fut.result()
                    except Exception as e:
                        logging.error(f"Error processing station: {e}")
                        harvester.error += 1
                        continue
                    if result:
                        records.append(result)
                        with open(processed_path, "a") as f:
                            f.write(f"{result[0]}\n")
                write_stations_with_data(records, with_data_path)
                done = min(i + BATCH_SIZE, len(stations))
                logging.info(f"Progress: {done}/{len(stations)} | submitted {submitted} "
                             f"success {harvester.success} error {harvester.error} "
                             f"with_discharge {harvester.with_discharge}")
        except KeyboardInterrupt:
            logging.info("Processing interrupted by user")
        finally:
            harvester.flush()
            logging.info(f"Final: submitted {submitted} success {harvester.success} "
                         f"error {harvester.error} with_discharge {harvester.with_discharge}")


if __name__ == "__main__":
    main()
