"""Download NWIS site metadata (drainage area, altitude, coordinates) for every DFM station.

Original run: 2026-02-24 12:10-12:17 (log: nwis_site_info/fetch.log;
738 batches of up to 100 sites, 0 failed).

Input : DATA/usgs_dfm_all_measurements_merged.parquet  (column usgs_site_no)
Output: DATA/nwis_site_info/batch_NNNNN.rdb  (raw site-service RDB, expanded output)

Endpoint: https://waterservices.usgs.gov/nwis/site/  format=rdb, siteOutput=expanded
Set NWIS_CONTACT to put a contact address in the User-Agent header.
"""
import logging
import os
import sys
import time
from pathlib import Path

import pandas as pd
import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from dfm_paths import DATA

NWIS_SITE_URL = "https://waterservices.usgs.gov/nwis/site/"
BATCH_SIZE = 100
REQUEST_DELAY = 0.5
MAX_RETRIES = 3
RETRY_DELAY = 5

logger = logging.getLogger(__name__)


def fetch_batch(site_nos: list[str], session: requests.Session) -> str | None:
    params = {"format": "rdb", "sites": ",".join(site_nos), "siteOutput": "expanded"}
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            resp = session.get(NWIS_SITE_URL, params=params, timeout=30)
            if resp.status_code == 200:
                return resp.text
            logger.warning(f"HTTP {resp.status_code} on attempt {attempt}: {resp.url}")
        except requests.RequestException as e:
            logger.warning(f"Request error on attempt {attempt}: {e}")
        if attempt < MAX_RETRIES:
            time.sleep(RETRY_DELAY)
    return None


def main(input_parquet: Path, output_dir: Path, batch_size: int = BATCH_SIZE):
    output_dir.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s",
                        handlers=[logging.FileHandler(output_dir / "fetch.log"),
                                  logging.StreamHandler()])

    df = pd.read_parquet(input_parquet, columns=["usgs_site_no"])
    site_nos = sorted(df["usgs_site_no"].str.zfill(8).unique().tolist())
    batches = [site_nos[i:i + batch_size] for i in range(0, len(site_nos), batch_size)]
    existing = {f.stem for f in output_dir.glob("batch_*.rdb")}
    logger.info(f"{len(site_nos):,} stations, {len(batches):,} batches, "
                f"{len(existing):,} already downloaded")

    session = requests.Session()
    session.headers["User-Agent"] = f"SWOT-research/1.0 ({os.environ.get('NWIS_CONTACT', 'dfm-v1')})"

    n_ok = n_fail = 0
    for i, batch in enumerate(batches):
        name = f"batch_{i:05d}"
        if name in existing:
            continue
        text = fetch_batch(batch, session)
        if text is not None:
            (output_dir / f"{name}.rdb").write_text(text, encoding="utf-8")
            n_ok += 1
        else:
            logger.error(f"Failed to fetch {name} after {MAX_RETRIES} attempts")
            n_fail += 1
        if (i + 1) % 50 == 0 or (i + 1) == len(batches):
            logger.info(f"Progress: {i + 1:,}/{len(batches):,} batches ({n_ok} ok, {n_fail} failed)")
        time.sleep(REQUEST_DELAY)
    logger.info(f"Complete. {n_ok} batches saved, {n_fail} failed.")


if __name__ == "__main__":
    main(input_parquet=DATA / "usgs_dfm_all_measurements_merged.parquet",
         output_dir=DATA / "nwis_site_info")
