# ABOUTME: SWORD map context for the interactive viewer: for each gauge, the SWORD nodes and reach lines within a radius,
# ABOUTME: stored in the manifest entry so the browser can draw them over a live basemap (no images rendered).
"""Map context for the interactive viewer.

add_context(entries, sword) adds entry["ctx"] = {"r": radius_m, "nodes": [[lat, lon, node_id, reach_id, width_m, lakeflag], ...],
"reaches": [[reach_id, [[lat, lon], ...]], ...]} to every manifest entry. The radius is max(2 km, 1.5 x match distance),
at most 10 km. Reach lines are cut to that radius and rounded to 5 decimals (about 1 m).
"""
from __future__ import annotations

import numpy as np

import dfm_common as C

R_EARTH = 6_371_000.0
MIN_RADIUS_M, MAX_RADIUS_M = 2_000.0, 10_000.0


def radius_for(entry) -> float:
    d = entry.get("match_dist_m") or 0
    return float(min(max(MIN_RADIUS_M, 1.5 * d), MAX_RADIUS_M))


def _reach_lines(sword, region, reach_ids):
    """reach_id -> list of (n, 2) lon/lat arrays, read once per region for the reaches that are needed."""
    import pyogrio
    import shapely
    ids = sorted(set(reach_ids))
    out = {}
    for i in range(0, len(ids), 500):
        part = ",".join(ids[i:i + 500])
        g = pyogrio.read_dataframe(sword.path(region, "reaches"), columns=["reach_id"], where=f"reach_id IN ({part})")
        for rid, geom in zip(g["reach_id"].astype(str), g.geometry.values):
            parts = geom.geoms if geom.geom_type.startswith("Multi") else [geom]
            out[rid] = [shapely.get_coordinates(p) for p in parts]
    return out


def add_context(entries, sword):
    from scipy.spatial import cKDTree
    near, need = [], {}
    for e in entries:
        reg = e.get("sword_region")
        if not reg or reg not in sword.available_regions():
            near.append(None)
            continue
        nd = sword.nodes(reg)
        if reg not in sword._trees:
            sword._trees[reg] = cKDTree(C.unit_xyz(nd["y"].values, nd["x"].values))
        r = radius_for(e)
        chord = 2 * np.sin(r / R_EARTH / 2)
        q = C.unit_xyz(np.atleast_1d(e["station_lat"]), np.atleast_1d(e["station_long"]))[0]
        sub = nd.iloc[sorted(sword._trees[reg].query_ball_point(q, chord))]
        near.append((reg, r, sub))
        need.setdefault(reg, set()).update(sub["reach_id"].astype(str))
        if e.get("sword_reach_id"):
            need[reg].add(str(e["sword_reach_id"]))
    lines = {reg: _reach_lines(sword, reg, ids) for reg, ids in need.items()}
    for e, n in zip(entries, near):
        if n is None:
            continue
        reg, r, sub = n
        lat0, lon0 = e["station_lat"], e["station_long"]
        nodes = [[round(float(y), 5), round(float(x), 5), str(i), str(rid), None if w != w else round(float(w)), int(lf)]
                 for i, y, x, rid, w, lf in zip(sub["node_id"], sub["y"], sub["x"], sub["reach_id"], sub["width"],
                                                 sub["lakeflag"].fillna(0))]
        reaches = []
        for rid in sorted(set(sub["reach_id"].astype(str)) | {str(e.get("sword_reach_id") or "")} - {""}):
            for xy in lines[reg].get(rid, []):
                keep = C.haversine_m(lat0, lon0, xy[:, 1], xy[:, 0]) <= 1.3 * r
                if keep.sum() < 2:
                    continue
                i0, i1 = np.flatnonzero(keep)[[0, -1]]       # one run from first to last vertex inside the radius
                seg = xy[max(i0 - 1, 0):i1 + 2]
                reaches.append([rid, [[round(float(b), 5), round(float(a), 5)] for a, b in seg]])
        e["ctx"] = {"r": round(r), "nodes": nodes, "reaches": reaches}
    return entries
