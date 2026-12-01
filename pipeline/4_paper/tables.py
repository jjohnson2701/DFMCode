"""Tables 2 and 3 and the consistency statistics quoted in the text.

Original: generate_dfm_tables.py (2026-06-25), summary and quality parts; the calculations are unchanged.
Input  : DATA/dfm_v1_06102026.parquet
Outputs: TABLE_DIR/table2_summary_by_country.csv
         TABLE_DIR/table3_usa_quality_by_method.csv
         TABLE_DIR/consistency_by_quality_rating.csv   (USA, by measured_rating_diff; and Brazil, all records)

Table 2: counts and time span use all records; medians and means use records with discharge > 0.
Table 3: "all four" = width, area, velocity and depth present. The Q = v x A statistics use records with Q > 0, velocity
and area present, and Q / (v A) inside 0.01-100; eps = |Q - v A| / |Q|.
"""
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from dfm_paths import DATA, REPO

TABLE_DIR = Path(os.environ.get("DFM_TABLES", REPO / "tables"))
NAMED9 = ["WADE", "CWAY", "CRAN", "BRDS", "MBOT", "BOAT", "ICE", "BRUS", "UNSP"]
GEOMETRY = ["measured_width_m", "measured_area_m2", "measured_velocity_ms", "calculated_depth_m"]


def med(s):
    return float(np.nanmedian(s)) if s.notna().any() else np.nan


def mean(s):
    return float(np.nanmean(s)) if s.notna().any() else np.nan


def summary(frame, combined=False):
    pos = frame[frame["discharge_m3s"] > 0]
    yr = pd.to_datetime(frame["measurement_datetime_utc"], errors="coerce").dt.year.dropna()
    return {
        "Total measurements": len(frame),
        "Unique stations": frame.drop_duplicates(["country", "site_no"]).shape[0],
        "States/regions": "" if combined else frame["state"].dropna().nunique(),
        "Temporal coverage": f"{int(yr.min())}-{int(yr.max())}",
        "Discharge median (m3/s)": round(med(pos["discharge_m3s"]), 2),
        "Discharge mean (m3/s)": round(mean(pos["discharge_m3s"]), 2),
        "Width median (m)": round(med(pos["measured_width_m"]), 2),
        "Width mean (m)": round(mean(pos["measured_width_m"]), 2),
        "Depth median (m)": round(med(pos["calculated_depth_m"]), 2),
        "Velocity median (m/s)": round(med(pos["measured_velocity_ms"]), 2),
    }


def quality(frame):
    """n, share with all four geometry fields, n in the Q = v A test, median eps (%), share with eps < 5 %."""
    n = len(frame)
    all4 = frame[GEOMETRY].notna().all(axis=1).sum() / n if n else np.nan
    q, v, a = frame["discharge_m3s"], frame["measured_velocity_ms"], frame["measured_area_m2"]
    sub = frame[(q > 0) & v.notna() & a.notna()]
    ratio = sub["discharge_m3s"] / (sub["measured_velocity_ms"] * sub["measured_area_m2"])
    sub = sub[(ratio >= 0.01) & (ratio <= 100) & np.isfinite(ratio)]
    if not len(sub):
        return n, all4, 0, np.nan, np.nan
    eps = (sub["discharge_m3s"] - sub["measured_velocity_ms"] * sub["measured_area_m2"]).abs() / sub["discharge_m3s"].abs()
    return n, all4, len(sub), float(np.nanmedian(eps)) * 100, float((eps < 0.05).mean())


def quality_row(label, frame):
    n, all4, nq, med_eps, eps5 = quality(frame)
    return {"group": label, "n": n, "all_four_pct": round(all4 * 100, 1), "n_qva": nq,
            "median_eps_pct": round(med_eps, 2), "eps_below_5pct_pct": round(eps5 * 100, 1)}


def main():
    dfm = pd.read_parquet(DATA / "dfm_v1_06102026.parquet")
    us, br = dfm[dfm["country"] == "USA"], dfm[dfm["country"] == "BRA"]
    TABLE_DIR.mkdir(parents=True, exist_ok=True)

    t2 = pd.DataFrame({"USA": summary(us), "Brazil": summary(br), "Combined": summary(dfm, combined=True)})
    t2.to_csv(TABLE_DIR / "table2_summary_by_country.csv", index_label="metric")
    print(t2.to_string(), "\n")

    rows = [quality_row(code, us[us["meas_type"] == code]) for code in NAMED9]
    rows.append(quality_row("OTHR (all other codes and missing)", us[~us["meas_type"].isin(NAMED9)]))
    rows.append(quality_row("Total (USA)", us))
    t3 = pd.DataFrame(rows)
    t3.to_csv(TABLE_DIR / "table3_usa_quality_by_method.csv", index=False)
    print(t3.to_string(index=False), "\n")

    rows = [quality_row(f"USA rating {r}", g) for r, g in us.groupby(us["measured_rating_diff"].fillna("missing"))]
    rows += [quality_row("Brazil (all)", br), quality_row("Combined", dfm)]
    tq = pd.DataFrame(rows)
    tq.to_csv(TABLE_DIR / "consistency_by_quality_rating.csv", index=False)
    print(tq.to_string(index=False))


if __name__ == "__main__":
    main()
