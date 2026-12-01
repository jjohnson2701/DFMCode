"""Numbers quoted in the Usage Notes: measurement position and station coordinate accuracy (U.S. stations).

Inputs : DATA/dfm_v1_06102026.parquet, DATA/dfms_v1_station_matches_07222026.parquet
         DATA/nwis_site_info/batch_*.rdb   (USGS site information; holds coord_acy_cd, which is not in DFM.v1)
Output : printed, and TABLE_DIR/coordinate_accuracy.csv

coord_acy_cd is the accuracy that USGS states for the station coordinates: H 0.01 s, 1 0.1 s, 5 0.5 s, S 1 s (about
30 m), R 3 s, F 5 s (about 150 m), T 10 s (about 300 m), M 1 minute, U unknown.
"""
import io
import os
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from dfm_paths import DATA, REPO

TABLE_DIR = Path(os.environ.get("DFM_TABLES", REPO / "tables"))


def site_accuracy():
    parts = []
    for f in sorted((DATA / "nwis_site_info").glob("*.rdb")):
        lines = [ln for ln in open(f, errors="replace") if not ln.startswith("#")]
        if len(lines) >= 3:                                   # header, format line, rows
            parts.append(pd.read_csv(io.StringIO("".join([lines[0]] + lines[2:])), sep="\t", dtype=str,
                                     usecols=["site_no", "coord_acy_cd"]))
    return pd.concat(parts).drop_duplicates("site_no")


def main():
    us = pd.read_parquet(DATA / "dfm_v1_06102026.parquet",
                         columns=["country", "site_no", "meas_location_cd", "meas_location_dist_m"])
    us = us[us["country"] == "USA"]
    known = us["meas_location_cd"].isin(["UPST", "DNST", "ATGA"])
    d = us["meas_location_dist_m"]
    print(f"U.S. records with a known measurement position: {known.mean() * 100:.1f} %; "
          f"with a distance: {d.notna().mean() * 100:.1f} % (median {d.median():.0f} m, 90th percentile {d.quantile(0.9):.0f} m)")

    acc = site_accuracy()
    sm = pd.read_parquet(DATA / "dfms_v1_station_matches_07222026.parquet", columns=["country", "site_no"])
    sets = {"DFM.v1 U.S. stations": pd.DataFrame({"site_no": us["site_no"].unique()}),
            "DFMS.v1 U.S. stations": sm[sm["country"] == "USA"][["site_no"]]}
    out = {}
    for name, st in sets.items():
        code = st.merge(acc, on="site_no", how="left")["coord_acy_cd"].fillna("not in site information")
        out[name] = (code.value_counts() / len(st) * 100).round(1)
    table = pd.DataFrame(out).fillna(0)
    TABLE_DIR.mkdir(parents=True, exist_ok=True)
    table.to_csv(TABLE_DIR / "coordinate_accuracy.csv", index_label="coord_acy_cd")
    print(table.to_string())


if __name__ == "__main__":
    main()
