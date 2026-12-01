#!/usr/bin/env python3
# ABOUTME: Render one review image per gauge-SWORD pair (satellite basemap with cloud check, SWORD reaches/nodes, matched node,
# ABOUTME: distance-threshold ring, attribute sidebar) plus per-group manifests for the browser viewer. Defaults to openly
# ABOUTME: licensed imagery.
"""Render review images and manifests from a pairs CSV.

    python dfm_images.py pairs.csv OUT_DIR --sword-dir /path/to/SWORD/gpkg [--basemap open] [--groups 02_da_borderline]
                         [--max 10] [--shard 0/4] [--tile-cache DIR]

Input CSV: a pairs table (site_no, lat, lon, sword_node_id) or simply a station list -- USGS site numbers and/or lat/lon -- in
which case gauges are first located (USGS API) and paired to SWORD with the default rules (dfm_pairs.py), and the table used is
saved as OUT_DIR/pairs_used.csv. Optional: country, agency, station_name, river_name,
drainage_area_km2, group (sub-folder; default 'all'), and any of match_dist_m, threshold_m, matched, filter_path,
manual_review_flag, da_ratio_sym, swot_obs, swot_orbit (computed from SWORD when absent). Other columns are shown in the
viewer's "Other" section. Rows are reviewed in file order within each group.

Basemap presets (see dfm_common.PRESETS): 'open' (default; USGS orthoimagery in the US, Sentinel-2 cloudless elsewhere: shareable),
'open-cc-by' (no non-commercial clause), 'esri' (Esri World Imagery: NOT for redistribution).
Each image is stamped with its imagery attribution and license; dfm_bundle.py copies them into the manifest from the
render reports.
Existing images are skipped (resumable). Run several shards (--shard i/n) in parallel; shard 0 writes the manifests.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

import dfm_common as C

AGENCY = {"USA": "USGS", "BRA": "ANA"}
KNOWN = {"site_no", "lat", "lon", "sword_node_id", "sword_reach_id", "sword_region", "country", "agency", "station_name",
         "river_name", "drainage_area_km2", "group", "match_dist_m", "threshold_m", "matched", "filter_path", "manual_review_flag",
         "da_ratio_sym", "da_ratio", "da_result", "dist_passed", "swot_obs", "swot_orbit", "sort_key"}


def _f(v, nd=None):
    if v is None:
        return None
    try:
        if pd.isna(v):
            return None
    except (TypeError, ValueError):
        pass
    try:
        v = float(v)
    except (TypeError, ValueError):
        return v
    return round(v, nd) if nd is not None else v


def _i(v):
    v = _f(v)
    return int(v) if isinstance(v, float) else None


def _s(v):
    return "" if v is None or (isinstance(v, float) and np.isnan(v)) or str(v).lower() == "nan" else str(v)


def _b(v):
    if isinstance(v, (bool, np.bool_)):
        return bool(v)
    s = _s(v).strip().lower()
    return True if s in ("true", "1", "yes") else False if s in ("false", "0", "no") else None


def make_entry(row, sword):
    nid = _s(row.get("sword_node_id")).split(".")[0]
    reg = _s(row.get("sword_region")) or C.Sword.region_of(nid)
    nodes = sword.nodes(reg)
    no = nodes.loc[nid] if nid in nodes.index else None
    rid = _s(row.get("sword_reach_id")) or (str(no["reach_id"]) if no is not None else "")
    reaches = sword.reaches(reg)
    re_ = reaches.loc[rid] if rid in reaches.index else None
    lat, lon = float(row["lat"]), float(row["lon"])
    country = _s(row.get("country"))
    agency = _s(row.get("agency")) or AGENCY.get(country, country or "gauge")
    uid = f"{country or agency}_{_s(row['site_no'])}"

    dist = _f(row.get("match_dist_m"))
    if dist is None and no is not None:
        dist = float(C.haversine_m(lat, lon, no["y"], no["x"]))
    width = None if no is None else no.get("width")
    ev = C.evaluate_pair(dist, width, row.get("drainage_area_km2"), None if no is None else no.get("facc"),
                         None if no is None else no.get("lakeflag"))
    thr = _f(row.get("threshold_m")) or ev["threshold_m"]
    ratio = _f(row.get("da_ratio_sym"))
    if ratio is None:
        ratio = _f(row.get("da_ratio"))
    if ratio is None:
        ratio = ev["da_ratio_sym"]
    matched = _b(row.get("matched"))
    no_a = (lambda k, nd=None: _f(no[k], nd) if no is not None and k in no.index else None)
    re_a = (lambda k, nd=None: _f(re_[k], nd) if re_ is not None and k in re_.index else None)
    e = {
        "image": f"{uid}.jpg", "uid": uid, "site_no": _s(row["site_no"]), "country": country, "agency": agency,
        "station_name": _s(row.get("station_name")), "station_river_name": _s(row.get("river_name")),
        "station_lat": lat, "station_long": lon, "station_da_km2": _f(row.get("drainage_area_km2"), 1),
        "match_dist_m": _f(dist, 0), "threshold_m": _f(thr, 0),
        "exceedance_m": _f(dist - thr, 0) if dist is not None else None,
        "filter_path": _s(row.get("filter_path")) or ev["filter_path"],
        "matched": ev["matched"] if matched is None else matched,
        "manual_review_flag": _s(row.get("manual_review_flag")),
        "da_ratio_sym": _f(ratio, 4), "category": _s(row.get("group")) or "all",
        "sword_node_id": nid, "sword_node_river_name": _s(no["river_name"]) if no is not None else "",
        "sword_node_width_m": no_a("width", 0), "sword_node_max_width_m": no_a("max_width", 0),
        "sword_node_width_var": no_a("width_var", 1), "sword_node_facc_km2": no_a("facc", 1), "sword_node_wse_m": no_a("wse", 1),
        "sword_node_node_len_m": no_a("node_len", 0), "sword_node_sinuosity": no_a("sinuosity", 2),
        "sword_node_meand_len_m": no_a("meand_len", 0), "sword_node_lakeflag": _i(no_a("lakeflag")),
        "sword_node_main_side": _i(no_a("main_side")), "sword_node_n_chan_max": _i(no_a("n_chan_max")),
        "sword_node_n_chan_mod": _i(no_a("n_chan_mod")), "sword_node_trib_flag": _i(no_a("trib_flag")),
        "sword_node_type": _i(no_a("type")), "sword_node_obstr_type": _i(no_a("obstr_type")),
        "sword_node_grod_id": _i(no_a("grod_id")), "sword_node_hfalls_id": _i(no_a("hfalls_id")),
        "sword_node_dist_out_km": _f(no_a("dist_out") / 1000, 1) if no_a("dist_out") is not None else None,
        "sword_node_manual_add": _i(no_a("manual_add")),
        "sword_reach_id": rid, "sword_reach_river_name": _s(re_["river_name"]) if re_ is not None else "",
        "sword_reach_upstream_rivers": sword.neighbour_names(reg, re_["rch_id_up"]) if re_ is not None else "",
        "sword_reach_downstream_rivers": sword.neighbour_names(reg, re_["rch_id_dn"]) if re_ is not None else "",
        "sword_reach_width_m": re_a("width", 0), "sword_reach_max_width_m": re_a("max_width", 0),
        "sword_reach_facc_km2": re_a("facc", 1), "sword_reach_wse_m": re_a("wse", 1), "sword_reach_slope": re_a("slope", 6),
        "sword_reach_len_m": re_a("reach_len", 0),
        "sword_reach_dist_out_km": _f(re_a("dist_out") / 1000, 1) if re_a("dist_out") is not None else None,
        "sword_reach_lakeflag": _i(re_a("lakeflag")), "sword_reach_main_side": _i(re_a("main_side")),
        "sword_reach_n_chan_max": _i(re_a("n_chan_max")), "sword_reach_n_chan_mod": _i(re_a("n_chan_mod")),
        "sword_reach_trib_flag": _i(re_a("trib_flag")), "sword_reach_type": _i(re_a("type")),
        "sword_reach_obstr_type": _i(re_a("obstr_type")), "sword_reach_grod_id": _i(re_a("grod_id")),
        "swot_obs": _i(row.get("swot_obs")) if _f(row.get("swot_obs")) is not None else (_i(re_a("swot_obs")) or 0),
        "swot_orbit": _s(row.get("swot_orbit")) or (_s(re_["swot_orbit"]) if re_ is not None and "swot_orbit" in re_.index else ""),
        "sword_region": reg, "sword_version": sword.version,
    }
    for k, v in row.items():                      # user columns -> "Other" section in the viewer
        if k not in KNOWN and k not in e:
            e[k] = _f(v) if isinstance(v, (int, float, np.number)) else _s(v)
    return e


# ── map panel ─────────────────────────────────────────────────────
def draw_map(ax, entry, sword, preset, cloud_threshold):
    import geopandas as gpd
    from matplotlib.lines import Line2D
    lat0, lon0 = entry["station_lat"], entry["station_long"]
    matched_node, matched_reach = str(entry["sword_node_id"]), str(entry["sword_reach_id"])
    match_dist = entry["match_dist_m"] or 0
    threshold_m = entry["threshold_m"] or 0
    sw_w = entry["sword_node_width_m"] or 0
    # view: at least ~2.4 km each way, wider when the threshold ring or the matched node reaches further (wide rivers)
    need_m = 1.3 * max(threshold_m or 0.0, match_dist or 0.0)
    half_lat = max(0.022, need_m / 111_320)
    half_lon = half_lat / np.cos(np.radians(lat0))
    bbox = (lon0 - half_lon, lat0 - half_lat, lon0 + half_lon, lat0 + half_lat)
    reg = entry["sword_region"]
    nodes = gpd.read_file(sword.path(reg, "nodes"), bbox=bbox, columns=["node_id", "reach_id", "width"])
    if len(nodes) == 0:                            # nothing nearby: widen the view 4x
        half_lat *= 4
        half_lon *= 4
        bbox = (lon0 - half_lon, lat0 - half_lat, lon0 + half_lon, lat0 + half_lat)
        nodes = gpd.read_file(sword.path(reg, "nodes"), bbox=bbox, columns=["node_id", "reach_id", "width"])
    reaches = gpd.read_file(sword.path(reg, "reaches"), bbox=bbox, columns=["reach_id", "width"])
    for df in (nodes, reaches):
        for c in ("node_id", "reach_id"):
            if c in df:
                df[c] = df[c].astype(str)
    nodes_m, reaches_m = nodes.to_crs(3857), reaches.to_crs(3857)
    gauge = gpd.GeoDataFrame(geometry=gpd.points_from_xy([lon0], [lat0]), crs=4326).to_crs(3857)
    gx, gy = float(gauge.geometry.x.iloc[0]), float(gauge.geometry.y.iloc[0])
    theta = np.linspace(0, 2 * np.pi, 200)
    ring_lat = lat0 + threshold_m * np.sin(theta) / 111_320
    ring_lon = lon0 + threshold_m * np.cos(theta) / (111_320 * np.cos(np.radians(lat0)))
    ring = gpd.GeoDataFrame(geometry=gpd.points_from_xy(ring_lon, ring_lat), crs=4326).to_crs(3857)
    corners = gpd.GeoDataFrame(geometry=gpd.points_from_xy([bbox[0], bbox[2]], [bbox[1], bbox[3]]), crs=4326).to_crs(3857)
    xmin, xmax = corners.geometry.x.min(), corners.geometry.x.max()
    ymin, ymax = corners.geometry.y.min(), corners.geometry.y.max()
    ax.set_xlim(xmin, xmax)
    ax.set_ylim(ymin, ymax)
    ax.set_aspect("equal")

    entry.update(basemap="none", basemap_cloud_frac=None, basemap_license="", basemap_attribution="")
    try:
        bm = C.fetch_basemap(xmin, ymin, xmax, ymax, preset, cloud_threshold)
    except Exception:
        bm = None
    if bm is not None:
        e = bm["extent"]
        ax.imshow(bm["img"], extent=(e[0], e[1], e[2], e[3]), zorder=1)
        entry.update(basemap=bm["source"], basemap_cloud_frac=round(bm["cloud_frac"], 3), basemap_license=bm["license"],
                     basemap_attribution=bm["attribution"])
        ax.text(0.995, 0.005, f"Imagery: {bm['attribution']} | {bm['license']}", transform=ax.transAxes, ha="right", va="bottom",
                fontsize=6.5, color="#222", zorder=10, bbox=dict(facecolor="white", edgecolor="none", alpha=0.75, pad=1.5))

    if len(reaches_m):
        reaches_m.plot(ax=ax, color="#9bbcd6", linewidth=1.8, alpha=0.95, zorder=3)
    if len(nodes_m):
        nodes_m.plot(ax=ax, color="white", markersize=10, edgecolor="black", linewidth=0.4, zorder=4)
    mreach = reaches_m[reaches_m["reach_id"] == matched_reach]
    if len(mreach):
        mreach.plot(ax=ax, color="#1f6feb", linewidth=2.6, zorder=5)
    same = nodes_m[(nodes_m["reach_id"] == matched_reach) & (nodes_m["node_id"] != matched_node)]
    if len(same):
        same.plot(ax=ax, color="cyan", markersize=34, marker="o", edgecolor="black", linewidth=0.4, zorder=6)
    mnode = nodes_m[nodes_m["node_id"] == matched_node]
    nx_ = ny_ = None
    if len(mnode):
        mnode.plot(ax=ax, color="red", markersize=140, marker="o", edgecolor="black", linewidth=1.0, zorder=7)
        nx_, ny_ = float(mnode.geometry.x.iloc[0]), float(mnode.geometry.y.iloc[0])
    ax.plot(ring.geometry.x.values, ring.geometry.y.values, color="orange", linewidth=1.8, linestyle="--", zorder=8)
    ax.plot(gx, gy, marker="*", color="yellow", markersize=24, markeredgecolor="black", markeredgewidth=1.4, zorder=9)
    # node offsets along the matched reach: SWORD numbers nodes from the downstream end upstream, so +k = k nodes upstream
    # (the convention of the viewer's "use node" box)
    reach_nodes = nodes_m[nodes_m["reach_id"] == matched_reach].copy()
    placed = []                                        # offset-label node positions (points), also avoided by the distance label
    if len(reach_nodes) and matched_node in set(reach_nodes["node_id"]):
        reach_nodes["_n"] = reach_nodes["node_id"].astype("int64")
        reach_nodes = reach_nodes.sort_values("_n").reset_index(drop=True)
        i0 = int(reach_nodes.index[reach_nodes["node_id"] == matched_node][0])
        # nearest offsets first; skip a label that would sit within 18 pt of one already placed (dense or wide reaches,
        # where nodes are close together on the map)
        for i in sorted(reach_nodes.index, key=lambda j: (abs(j - i0), j)):
            off, r = i - i0, reach_nodes.loc[i]
            if not 1 <= abs(off) <= 5:
                continue
            pxy = ax.transData.transform((r.geometry.x, r.geometry.y)) * 72.0 / ax.figure.dpi   # points
            if any(np.hypot(*(pxy - q)) < 18 for q in placed):
                continue
            placed.append(pxy)
            ax.annotate(f"{off:+d}", xy=(r.geometry.x, r.geometry.y), xytext=(5, 4), textcoords="offset points",
                        fontsize=7.5, fontweight="bold", color="black", zorder=9,
                        bbox=dict(boxstyle="round,pad=0.12", facecolor="cyan", edgecolor="none", alpha=0.85))
    if nx_ is not None:
        ax.plot([gx, nx_], [gy, ny_], color="red", linewidth=1.0, linestyle=":", zorder=8)
        # distance label: beside the gauge-node line, perpendicular to it; when the two are close on the map, around the
        # gauge. Of the candidate spots (preferred first), take the one farthest from the gauge, the nodes and the offset
        # labels, so it never covers them. Positions in points.
        k = 72.0 / ax.figure.dpi
        (pgx, pgy), (pnx, pny) = ax.transData.transform([(gx, gy), (nx_, ny_)]) * k
        vx, vy = pnx - pgx, pny - pgy
        sep = float(np.hypot(vx, vy)) or 1.0
        ux, uy = vx / sep, vy / sep
        if sep < 60:                                   # close together: around the gauge, away from the node first
            anchor, base = (gx, gy), np.array([pgx, pgy])
            cands = [(r * c, r * d) for r in (42, 60) for a in np.radians(np.arange(0, 360, 30))
                     for c, d in [(-ux * np.cos(a) + uy * np.sin(a), -uy * np.cos(a) - ux * np.sin(a))]]
        else:                                          # well apart: midpoint, pushed sideways off the line
            anchor, base = ((gx + nx_) / 2, (gy + ny_) / 2), np.array([(pgx + pnx) / 2, (pgy + pny) / 2])
            cands = [(sg * -uy * r, sg * ux * r) for r in (22, 34) for sg in (1, -1)]
        obst = [np.array([pgx, pgy]), np.array([pnx, pny])] + [q + (13, 9) for q in placed]
        if len(reach_nodes):
            obst += list(ax.transData.transform(np.c_[reach_nodes.geometry.x, reach_nodes.geometry.y]) * k)
        def clearance(o):                              # label box is ~2.5x wider than tall: stretch y distances
            c = base + o
            return min(np.hypot((c[0] - q[0]) / 2.5, c[1] - q[1]) for q in obst)
        off = max(cands, key=lambda o: min(clearance(o), 12.0))   # first candidate with >= 12 pt clearance wins
        ax.annotate(f"{match_dist:.0f} m", xy=anchor, xytext=off, textcoords="offset points", ha="center", va="center",
                    fontsize=10, color="red", fontweight="bold", zorder=10,
                    bbox=dict(facecolor="white", edgecolor="red", alpha=0.92))
    legend = [
        Line2D([0], [0], marker="*", color="w", markerfacecolor="yellow", markeredgecolor="black", markersize=13,
               label=f"{entry['agency']} gauge {entry['site_no']}"),
        Line2D([0], [0], marker="o", color="w", markerfacecolor="red", markeredgecolor="black", markersize=11,
               label=f"matched SWORD node ({match_dist:.0f} m)"),
        Line2D([0], [0], marker="o", color="w", markerfacecolor="cyan", markeredgecolor="black", markersize=8,
               label="other nodes on matched reach"),
        Line2D([0], [0], marker="o", color="w", markerfacecolor="white", markeredgecolor="black", markersize=7,
               label="other nearby SWORD nodes"),
        Line2D([0], [0], color="#1f6feb", linewidth=2.6, label=f"matched SWORD reach (w={sw_w:.0f} m)"),
        Line2D([0], [0], color="orange", linewidth=1.8, linestyle="--", label=f"distance threshold ({threshold_m:.0f} m)"),
        Line2D([0], [0], marker="s", color="w", markerfacecolor="cyan", markersize=8,
               label="+k / -k: nodes upstream / downstream of the matched node"),
    ]
    ax.legend(handles=legend, loc="upper left", fontsize=8, framealpha=0.92)
    ax.set_xticks([])
    ax.set_yticks([])


# ── sidebar panel ─────────────────────────────────────────────────
COLOR_FG, COLOR_DIM, COLOR_HEAD = "#222", "#888", "#1f6feb"
CLASS_COLOR = {"": COLOR_FG, "warn": "#cc7000", "bad": "#c62828", "good": "#2e7d32"}


def sections_for(entry):
    return [
        (f"STATION ({entry['agency']})", [("site_no", "site_no"), ("country", "country"), ("station_name", "station_name"),
                                         ("station_river_name", "river"), ("station_lat", "lat"), ("station_long", "lon"),
                                         ("station_da_km2", "station DA km²")]),
        ("MATCH OUTCOME", [("match_dist_m", "match_dist_m"), ("threshold_m", "threshold_m"), ("exceedance_m", "exceedance_m"),
                           ("filter_path", "filter_path"), ("matched", "matched"), ("manual_review_flag", "review_flag"),
                           ("da_ratio_sym", "da_ratio_sym"), ("category", "group")]),
        ("SWORD NODE (matched)", [(f"sword_node_{k}", lbl) for k, lbl in (
            ("id", "node_id"), ("river_name", "river"), ("width_m", "width_m"), ("max_width_m", "max_width_m"),
            ("width_var", "width_var"), ("facc_km2", "facc_km²"), ("wse_m", "wse_m"), ("node_len_m", "node_len_m"),
            ("sinuosity", "sinuosity"), ("meand_len_m", "meand_len_m"), ("lakeflag", "lakeflag"), ("main_side", "main_side"),
            ("n_chan_max", "n_chan_max"), ("n_chan_mod", "n_chan_mod"), ("trib_flag", "trib_flag"), ("type", "type"),
            ("obstr_type", "obstr_type"), ("grod_id", "grod_id"), ("hfalls_id", "hfalls_id"), ("dist_out_km", "dist_out_km"),
            ("manual_add", "manual_add"))]),
    ]


def classify(k, v):
    if v is None or v == "" or (isinstance(v, float) and pd.isna(v)):
        return ""
    try:
        nv = float(v)
    except (TypeError, ValueError):
        nv = None
    if k == "match_dist_m" and nv is not None and nv > 1000: return "warn"
    if k == "exceedance_m" and nv is not None and nv > 0: return "warn"
    if k == "da_ratio_sym" and nv is not None and nv > C.DA_TOLERANCE: return "warn"
    if k.endswith(("lakeflag", "main_side", "obstr_type", "grod_id", "hfalls_id")) and str(v) != "0": return "warn"
    if k.endswith("n_chan_max") and nv is not None and nv > 1: return "warn"
    if k == "sword_node_manual_add" and str(v) != "0": return "warn"
    if k == "sword_node_sinuosity" and nv is not None and nv > 1.5: return "warn"
    if k == "filter_path" and "cleanup" in str(v): return "bad"
    if k == "filter_path" and "manual_add" in str(v): return "good"
    if k == "manual_review_flag" and str(v): return "warn"
    if k == "matched" and v is False: return "bad"
    if k == "matched" and v is True: return "good"
    return ""


def fmt(v, key=""):
    if v is None or (isinstance(v, float) and pd.isna(v)): return "—"
    if isinstance(v, bool): return "true" if v else "false"
    if isinstance(v, float):
        if key in ("station_lat", "station_long"): return f"{v:.4f}"
        if abs(v) >= 100: return f"{v:.0f}"
        if abs(v) >= 1: return f"{v:.2f}"
        return f"{v:.4f}"
    return str(v)


def draw_sidebar(ax, entry):
    from matplotlib.patches import Rectangle
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.set_xticks([])
    ax.set_yticks([])
    for s in ax.spines.values():
        s.set_visible(False)
    ax.add_patch(Rectangle((0, 0), 1, 1, facecolor="#f5f5f5", edgecolor="#bbb", linewidth=0.8, zorder=0))
    y, line_h, gap = 0.985, 0.0205, 0.012
    title = f"{entry['agency']} {entry['site_no']}" + (f" — {entry['station_name'][:36]}" if entry.get("station_name") else "")
    ax.text(0.5, y, title, ha="center", va="top", fontsize=10.5, fontweight="bold", color=COLOR_FG, family="DejaVu Sans",
            transform=ax.transAxes)
    y -= 0.03
    for head, fields in sections_for(entry):
        ax.add_patch(Rectangle((0.02, y - line_h + 0.004), 0.96, line_h + 0.002, facecolor="#e3edfa", edgecolor=COLOR_HEAD,
                               linewidth=0.5, zorder=1))
        ax.text(0.04, y - 0.006, head, ha="left", va="top", fontsize=9.5, fontweight="bold", color=COLOR_HEAD,
                family="DejaVu Sans Mono", transform=ax.transAxes)
        y -= line_h + 0.005
        for key, label in fields:
            if key not in entry:
                continue
            v = entry[key]
            if v is None or v == "" or (isinstance(v, float) and pd.isna(v)):
                color, vstr = COLOR_DIM, "—"
            else:
                color, vstr = CLASS_COLOR[classify(key, v)], fmt(v, key)
                vstr = vstr if len(vstr) <= 28 else vstr[:27] + "…"
            ax.text(0.04, y, label, ha="left", va="top", fontsize=8.6, color=COLOR_DIM, family="DejaVu Sans Mono",
                    transform=ax.transAxes)
            ax.text(0.46, y, vstr, ha="left", va="top", fontsize=8.6, color=color, family="DejaVu Sans Mono",
                    fontweight="bold" if color not in (COLOR_FG, COLOR_DIM) else "normal", transform=ax.transAxes)
            y -= line_h
        y -= gap


def render_page(entry, out_path, sword, preset, cloud_threshold):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig = plt.figure(figsize=(15, 9))
    gs = fig.add_gridspec(1, 2, width_ratios=[5, 3.2], wspace=0.04, left=0.02, right=0.98, top=0.96, bottom=0.04)
    draw_map(fig.add_subplot(gs[0, 0]), entry, sword, preset, cloud_threshold)
    draw_sidebar(fig.add_subplot(gs[0, 1]), entry)
    fig.savefig(out_path, dpi=130, bbox_inches="tight", facecolor="white")
    plt.close(fig)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pairs_csv")
    ap.add_argument("out_dir")
    ap.add_argument("--sword-dir", required=True)
    ap.add_argument("--sword-version", default="v17b")
    ap.add_argument("--basemap", default="open", choices=sorted(C.PRESETS))
    ap.add_argument("--cloud-threshold", type=float, default=C.CLOUD_RETRY_THRESHOLD)
    ap.add_argument("--groups", nargs="*", help="only these groups (default: all in the CSV)")
    ap.add_argument("--max", type=int, help="at most this many images per group (pilot)")
    ap.add_argument("--shard", default="0/1", help="i/n: render every n-th pair starting at i")
    ap.add_argument("--tile-cache", help="folder for cached map tiles (neighbouring gauges reuse tiles)")
    ap.add_argument("--map", action="store_true",
                    help="interactive viewer: write the SWORD nodes and reach lines near each gauge into the manifest and render no images")
    a = ap.parse_args(argv)

    if not a.map:
        import contextily as cx
        if a.tile_cache:
            cx.set_cache_dir(a.tile_cache)
    if a.basemap == "esri":
        print("NOTE: Esri World Imagery is not licensed for redistribution; do not share these images.", flush=True)
    shard_i, shard_n = (int(x) for x in a.shard.split("/"))
    P = pd.read_csv(a.pairs_csv, dtype=str)
    sword = C.Sword(a.sword_dir, a.sword_version)
    unpaired = ("sword_node_id" not in P.columns) or P["sword_node_id"].isna().any()
    if unpaired:                                      # station list / lat-lon list: pair first
        import dfm_pairs
        P = dfm_pairs.prepare_gauges(P)
        if "sword_node_id" not in P.columns:
            P["sword_node_id"] = None
        todo_pair = P["sword_node_id"].isna() | (P["sword_node_id"].astype(str).str.strip().isin(["", "nan"]))
        done = P[~todo_pair]
        newp = dfm_pairs.pair_gauges(P[todo_pair], sword) if todo_pair.any() else P.iloc[0:0]
        P = pd.concat([done, newp], ignore_index=True).astype({"sword_node_id": str})
        paired_csv = Path(a.out_dir) / "pairs_used.csv"
        Path(a.out_dir).mkdir(parents=True, exist_ok=True)
        P.to_csv(paired_csv, index=False)
        print(f"paired {int(todo_pair.sum())} gauge(s) to SWORD; full table in {paired_csv}", flush=True)
    for c in ("lat", "lon"):
        P[c] = pd.to_numeric(P[c], errors="coerce")
    if "group" not in P:
        P["group"] = "all"
    P["group"] = P["group"].fillna("all").astype(str)
    out_root = Path(a.out_dir)
    groups = [g for g in dict.fromkeys(P["group"]) if not a.groups or g in a.groups]
    for g in groups:
        df = P[P["group"] == g]
        out = out_root / g
        out.mkdir(parents=True, exist_ok=True)
        print(f"{g}: {len(df)} pairs; building manifest ...", flush=True)
        entries = [make_entry(r, sword) for _, r in df.iterrows()]
        if a.map:
            import dfm_context
            dfm_context.add_context(entries, sword)
            (out / "manifest.json").write_text(json.dumps(entries, separators=(",", ":")))
            print(f"{g}: map context written for {sum('ctx' in e for e in entries)} of {len(entries)} gauges", flush=True)
            continue
        if shard_i == 0:                                 # written up front so the viewer works while images render; one writer
            (out / "manifest.json").write_text(json.dumps(entries, indent=1))
        todo = (entries[:a.max] if a.max else entries)[shard_i::shard_n]
        ok = skip = fail = 0
        report, t0 = {}, time.time()
        for j, e in enumerate(todo, 1):
            p = out / e["image"]
            if p.exists() and p.stat().st_size > 1000:
                skip += 1
                continue
            try:
                render_page(e, p, sword, a.basemap, a.cloud_threshold)
                ok += 1
                report[e["uid"]] = {k: e.get(k) for k in ("basemap", "basemap_cloud_frac", "basemap_license", "basemap_attribution")}
            except Exception as exc:                     # keep going; the failure is listed
                fail += 1
                print(f"  [{j}/{len(todo)}] {e['uid']} FAIL: {exc}", flush=True)
            if ok and (ok % 25 == 0 or j == len(todo)):
                el = time.time() - t0
                print(f"  [{j}/{len(todo)}] {el / 60:.1f} min, {el / max(ok, 1):.1f} s/img, ok={ok} skip={skip} fail={fail}",
                      flush=True)
        (out / f"render_report_shard{shard_i}.json").write_text(json.dumps(report, indent=1))
        cloudy = sum(1 for v in report.values() if (v["basemap_cloud_frac"] or 0) > a.cloud_threshold)
        print(f"{g} shard {shard_i}/{shard_n}: ok={ok} skipped={skip} fail={fail}; still cloudy after fallbacks: {cloudy}", flush=True)
    info = dict(created_utc=dt.datetime.utcnow().isoformat(timespec="seconds"), pairs_csv=str(a.pairs_csv), basemap=a.basemap,
                sources=C.PRESETS[a.basemap], cloud_threshold=a.cloud_threshold, sword_version=a.sword_version, groups=groups,
                rules=dict(width_multiplier=C.WIDTH_MULTIPLIER, dist_floor_m=C.DIST_FLOOR_M, fallback_dist_m=C.FALLBACK_DIST_M,
                           da_tolerance=C.DA_TOLERANCE, dist_cap_m=C.DIST_ABSOLUTE_CAP_M))
    if shard_i == 0:
        (out_root / "run_info.json").write_text(json.dumps(info, indent=1))


if __name__ == "__main__":
    main()
