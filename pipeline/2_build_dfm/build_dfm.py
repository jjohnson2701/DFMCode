"""Write the deposited DFM.v1 (`dfm_v1_06102026.parquet` / `.csv.gz`).

Ran 2026-06-10 23:02 UTC as Step 1 of `rebuild_dfm_dfms_06102026.py`. Reads
`dfm_v1_04282026.parquet` (the Apr-24 cleanup plus the channel-metadata
enrichment), normalises the code vocabularies, and writes the dated deposit
files. The original script went on to build a DFMS that was superseded by the
07222026 build (`3_build_dfms/build_dfms.py`).
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "3_build_dfms"))
from dfm_paths import DATA
from sword_match import KEY, normalize_vocab, write_parquet_csv

logging.basicConfig(format="%(asctime)s  %(levelname)s  %(message)s", level=logging.INFO)
log = logging.getLogger()

TAG = "06102026"
SOURCE = DATA / "dfm_v1_04282026.parquet"


def main():
    log.info(f"Step 1: load {SOURCE.name} and normalize vocab")
    dfm = pd.read_parquet(SOURCE)
    log.info(f"  DFM rows: {len(dfm):,}  stations: {dfm.drop_duplicates(KEY).shape[0]:,}")
    dfm = normalize_vocab(dfm)
    write_parquet_csv(dfm, DATA / f"dfm_v1_{TAG}.parquet", DATA / f"dfm_v1_{TAG}.csv.gz")


if __name__ == "__main__":
    main()
