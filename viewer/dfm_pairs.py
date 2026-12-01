#!/usr/bin/env python3
# ABOUTME: Pair gauges to SWORD nodes (nearest node, width-scaled distance threshold, drainage-area check,
# ABOUTME: 5 km cap, reservoir/canal drop) and write a pairs CSV that dfm_images.py renders for manual review.
"""Pair gauges to SWORD.

Input: a CSV with one row per gauge (or point). Accepted forms:
  - site numbers only (USGS): coordinates, name and drainage area are looked up from the USGS Water Data API;
  - lat/lon only: points get IDs pt0001, pt0002, ...;
  - site_no + lat + lon (+ anything else).
Column names are matched loosely (site_no/site/station_id/id, lat/latitude, lon/long/longitude, drainage_area_km2/
drain_area_km2/da_km2, drainage_area_sqmi). Optional: country, agency, station_name, river_name, sword_region
(af/as/eu/na/oc/sa; all available regions are searched when missing), sword_node_id (a pairing you already have: kept and
evaluated, not re-paired). Any other columns are carried through to the review sidebar.
USGS lookups use the key in $USGS_API_KEY or ~/.usgs_api_key when present (anonymous requests are rate-limited).

Output: the same rows plus sword_node_id, sword_reach_id, sword_region, match_dist_m, threshold_m, dist_passed,
da_ratio_sym, da_result, matched, filter_path, swot_obs, swot_orbit and group (review folder).

    python dfm_pairs.py gauges.csv pairs.csv --sword-dir /path/to/SWORD/gpkg
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request

import pandas as pd

import dfm_common as C

ALIASES = {"site_no": ["site_no", "site", "station", "station_id", "site_id", "id", "monitoring_location_number", "gauge_id"],
           "lat": ["lat", "latitude", "station_lat", "dec_lat_va", "y"],
           "lon": ["lon", "long", "longitude", "station_long", "dec_long_va", "x"],
           "drainage_area_km2": ["drainage_area_km2", "drain_area_km2", "da_km2"]}
SQMI_TO_KM2 = 2.589988
USGS_API = "https://api.waterdata.usgs.gov/ogcapi/v0/collections/monitoring-locations/items"


def _usgs_key():
    k = os.environ.get("USGS_API_KEY")
    p = os.path.expanduser("~/.usgs_api_key")
    if not k and os.path.exists(p):
        k = open(p).read().strip()
    return k or None


def usgs_lookup(site_nos, batch=50):
    """{site_no: dict(lat, lon, station_name, drainage_area_km2)} from the USGS Water Data API (monitoring-locations)."""
    key, out = _usgs_key(), {}
    sites = [str(s).replace("USGS-", "") for s in site_nos]
    for i in range(0, len(sites), batch):
        ids = ",".join("USGS-" + s for s in sites[i:i + batch])
        req = urllib.request.Request(f"{USGS_API}?id={ids}&f=json&limit={batch}", headers={"X-Api-Key": key} if key else {})
        with urllib.request.urlopen(req, timeout=60) as r:
            feats = json.load(r).get("features", [])
        for f in feats:
            pr, g = f["properties"], f.get("geometry") or {}
            if g.get("type") != "Point":
                continue
            da = pr.get("drainage_area")
            out[pr["monitoring_location_number"]] = dict(
                lon=g["coordinates"][0], lat=g["coordinates"][1], station_name=pr.get("monitoring_location_name") or "",
                drainage_area_km2=None if da is None else float(da) * SQMI_TO_KM2)
    return out


def prepare_gauges(df):
    """Normalize column names, number bare points, and fill USGS coordinates/name/drainage area from the USGS API.
    Rows still without coordinates are dropped with a message."""
    df = df.copy()
    low = {c.lower().strip(): c for c in df.columns}
    for std, names in ALIASES.items():
        if std not in df.columns:
            hit = next((low[n] for n in names if n in low), None)
            if hit is not None:
                df = df.rename(columns={hit: std})
    if "drainage_area_km2" not in df.columns and "drainage_area_sqmi" in df.columns:
        df["drainage_area_km2"] = pd.to_numeric(df["drainage_area_sqmi"], errors="coerce") * SQMI_TO_KM2
    for c in ("site_no", "lat", "lon"):
        if c not in df.columns:
            df[c] = None
    df["site_no"] = df["site_no"].astype("string").str.strip().str.replace(r"^USGS-", "", regex=True)
    blank = df["site_no"].isna() | (df["site_no"] == "")
    df.loc[blank, "site_no"] = [f"pt{i + 1:04d}" for i in range(int(blank.sum()))]
    df["lat"], df["lon"] = pd.to_numeric(df["lat"], errors="coerce"), pd.to_numeric(df["lon"], errors="coerce")
    need = df["lat"].isna() | df["lon"].isna()
    agency = df["agency"].astype(str).str.upper() if "agency" in df else pd.Series("", index=df.index)
    usgs = need & agency.isin(["", "USGS", "NAN", "NONE"]) & df["site_no"].str.fullmatch(r"\d{8,15}").fillna(False)
    if usgs.any():
        info = usgs_lookup(df.loc[usgs, "site_no"].tolist())
        for i in df.index[usgs]:
            r = info.get(df.at[i, "site_no"])
            if not r:
                continue
            df.at[i, "lat"], df.at[i, "lon"] = r["lat"], r["lon"]
            for k in ("station_name", "drainage_area_km2"):
                if k not in df.columns:
                    df[k] = None
                if pd.isna(df.at[i, k]) or df.at[i, k] in ("", None):
                    df.at[i, k] = r[k]
            for k, v in (("agency", "USGS"), ("country", "USA")):
                if k not in df.columns:
                    df[k] = None
                if pd.isna(df.at[i, k]) or df.at[i, k] in ("", None):
                    df.at[i, k] = v
        print(f"USGS lookup: {sum(1 for s in df.loc[usgs, 'site_no'] if s in info)} of {int(usgs.sum())} sites found", flush=True)
    bad = df["lat"].isna() | df["lon"].isna()
    if bad.any():
        print(f"dropping {int(bad.sum())} row(s) without coordinates: {', '.join(df.loc[bad, 'site_no'].astype(str)[:20])}", flush=True)
    return df[~bad].reset_index(drop=True)


def pair_gauges(df, sword):
    out = []
    for _, r in df.iterrows():
        rec = r.to_dict()
        lat, lon = float(r["lat"]), float(r["lon"])
        da = pd.to_numeric(r.get("drainage_area_km2"), errors="coerce")
        nid = str(r.get("sword_node_id", "") or "").strip()
        if nid and nid.lower() != "nan":
            reg = C.Sword.region_of(nid)
            nodes = sword.nodes(reg)
            if nid not in nodes.index:
                rec.update(filter_path="node_not_in_sword", matched=False, group="05_other_unmatched", sword_region=reg)
                out.append(rec)
                continue
            node = nodes.loc[nid]
            dist = float(C.haversine_m(lat, lon, node["y"], node["x"]))
        else:
            regs = [str(r["sword_region"])] if str(r.get("sword_region", "") or "") in C.REGIONS else None
            reg, node, dist = sword.nearest(lat, lon, regs)
            nid = str(node["node_id"])
        reach = sword.reaches(reg).loc[str(node["reach_id"])] if str(node["reach_id"]) in sword.reaches(reg).index else None
        ev = C.evaluate_pair(dist, node.get("width"), da, node.get("facc"), node.get("lakeflag"))
        rec.update(sword_node_id=nid, sword_reach_id=str(node["reach_id"]), sword_region=reg, match_dist_m=round(dist, 1),
                   threshold_m=ev["threshold_m"], dist_passed=ev["dist_passed"], da_ratio_sym=ev["da_ratio_sym"],
                   da_result=ev["da_result"], matched=ev["matched"], filter_path=ev["filter_path"],
                   swot_obs=None if reach is None else reach.get("swot_obs"),
                   swot_orbit=None if reach is None else reach.get("swot_orbit"))
        rec.setdefault("group", None)
        if not rec.get("group") or str(rec["group"]).lower() == "nan":
            rec["group"] = C.review_group(ev, dist)
        out.append(rec)
    return pd.DataFrame(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("gauges_csv")
    ap.add_argument("pairs_csv")
    ap.add_argument("--sword-dir", required=True, help="folder with <region>_sword_{nodes,reaches}_<version>.gpkg")
    ap.add_argument("--sword-version", default="v17b")
    a = ap.parse_args(argv)
    df = prepare_gauges(pd.read_csv(a.gauges_csv, dtype=str))
    if df.empty:
        sys.exit("no gauges with coordinates")
    sword = C.Sword(a.sword_dir, a.sword_version)
    if not sword.available_regions():
        sys.exit(f"no SWORD {a.sword_version} files found in {a.sword_dir}")
    P = pair_gauges(df, sword)
    P.to_csv(a.pairs_csv, index=False)
    print(P.groupby("group").size().to_string())
    print(f"wrote {a.pairs_csv} ({len(P)} gauges)")


if __name__ == "__main__":
    main()
