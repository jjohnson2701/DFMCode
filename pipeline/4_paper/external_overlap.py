"""Overlap of the U.S. DFMS.v1 stations with three published datasets (Background section).

Original: check scripts of 2026-08-11 (m6, m9, m10), joined into one script; the calculations are unchanged.
Inputs : DATA/dfms_v1_station_matches_07222026.parquet
         EXTERNAL/HyG_20240220.csv                               column Gage_ID
         EXTERNAL/sciencebase/hydroswot/SWOT_ADCP_Dataset.xlsx   column site_no  (HYDRoSWOT, ScienceBase 57435ae5e4b07e28b660af55)
         EXTERNAL/sciencebase/rsq_flowresistance/ADCP_compiled.csv   column gage_id  (RSQ, ScienceBase 6878181dd4be025a4973e08b)
Output : printed counts, and TABLE_DIR/external_overlap.csv

Station numbers are compared as text, left-padded with zeros to 8 characters. HyG has no stations in Alaska, so the
count without Alaska is also given. Set DFM_EXTERNAL to the folder that holds the three datasets.
"""
import os
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from dfm_paths import DATA, REPO

EXTERNAL = Path(os.environ.get("DFM_EXTERNAL", DATA / "external"))
TABLE_DIR = Path(os.environ.get("DFM_TABLES", REPO / "tables"))


def pad(values):
    s = pd.Series(list(values)).astype(str).str.strip().str.replace(r"\.0$", "", regex=True)
    return set(s.str.zfill(8))


def main():
    sm = pd.read_parquet(DATA / "dfms_v1_station_matches_07222026.parquet", columns=["country", "site_no", "state"])
    sm = sm[sm["country"] == "USA"]
    us = pad(sm["site_no"])
    alaska = pad(sm[sm["state"].astype(str).str.upper() == "AK"]["site_no"])

    hyg = pad(pd.read_csv(EXTERNAL / "HyG_20240220.csv", dtype={"Gage_ID": str}, usecols=["Gage_ID"])["Gage_ID"].dropna())
    hs = pad(pd.read_excel(EXTERNAL / "sciencebase/hydroswot/SWOT_ADCP_Dataset.xlsx", dtype=str,
                           usecols=["site_no"])["site_no"].dropna())
    rsq = pad(pd.read_csv(EXTERNAL / "sciencebase/rsq_flowresistance/ADCP_compiled.csv", dtype={"gage_id": str},
                          usecols=["gage_id"])["gage_id"].dropna())

    rows = [("U.S. DFMS.v1 stations", len(us), 100.0)]
    for name, other in (("HyG", hyg), ("HYDRoSWOT", hs), ("RSQ", rsq)):
        print(f"{name}: {len(other):,} stations in the dataset")
        rows.append((f"in {name}", len(us & other), 100 * len(us & other) / len(us)))
    none = us - (hyg | hs | rsq)
    rows.append(("in none of the three", len(none), 100 * len(none) / len(us)))
    rows.append(("in all three", len(us & hyg & hs & rsq), 100 * len(us & hyg & hs & rsq) / len(us)))
    rows.append(("RSQ stations that are also in HyG and HYDRoSWOT (% of RSQ in DFMS)", len(us & rsq & hyg & hs),
                 100 * len(us & rsq & hyg & hs) / max(len(us & rsq), 1)))
    rows.append(("in none of the three, Alaska only", len(none & alaska), 100 * len(none & alaska) / len(us)))
    rows.append(("in none of the three, without Alaska (% of non-Alaska)", len(none - alaska),
                 100 * len(none - alaska) / len(us - alaska)))
    out = pd.DataFrame(rows, columns=["group", "stations", "percent"]).round({"percent": 1})
    TABLE_DIR.mkdir(parents=True, exist_ok=True)
    out.to_csv(TABLE_DIR / "external_overlap.csv", index=False)
    print(out.to_string(index=False))


if __name__ == "__main__":
    main()
