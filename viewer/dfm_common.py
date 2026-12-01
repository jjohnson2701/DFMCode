# ABOUTME: Shared pieces of the DFM-SWORD pairing review tool: the pairing rules, SWORD access by region,
# ABOUTME: and the basemap sources with their licenses and the cloud check.
"""DFM-SWORD pairing review: shared rules, SWORD access and imagery sources.

Pairing rules:
  - nearest SWORD node by great-circle distance;
  - distance threshold = max(WIDTH_MULTIPLIER x SWORD node width, DIST_FLOOR_M); FALLBACK_DIST_M when width <= 0 or missing;
  - drainage-area check when the gauge has a drainage area: symmetric ratio |DA - facc| / max(DA, facc) <= DA_TOLERANCE;
  - matches beyond DIST_ABSOLUTE_CAP_M are dropped; nodes with lakeflag in LAKE_DROP_FLAGS (reservoir, canal) are not river matches.
"""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pandas as pd

WIDTH_MULTIPLIER = 2.0
DIST_FLOOR_M = 200.0
FALLBACK_DIST_M = 500.0
DA_TOLERANCE = 0.30
DIST_ABSOLUTE_CAP_M = 5_000.0
LAKE_DROP_FLAGS = (1, 2)          # SWORD lakeflag: 1 lake/reservoir, 2 canal (3 = tidal river is kept)
NEAR_MISS_M = 2_000.0             # review window for gauges that fail only the distance test
CLOUD_RETRY_THRESHOLD = 0.15      # fraction of bright, neutral pixels in the central half of the map

# SWORD region file by the first digit of a reach/node ID (verified on SWORD v17b).
REGION_BY_DIGIT = {"1": "af", "2": "eu", "3": "as", "4": "as", "5": "oc", "6": "sa", "7": "na", "8": "na", "9": "na"}
REGIONS = ("af", "as", "eu", "na", "oc", "sa")


# ── pairing rules ────────────────────────────────────────────────────────────
def threshold_for(width) -> float:
    if width is None or pd.isna(width) or width <= 0:
        return float(max(FALLBACK_DIST_M, DIST_FLOOR_M))
    return float(max(WIDTH_MULTIPLIER * width, DIST_FLOOR_M))


def da_ratio_sym(da_km2, facc_km2):
    """|DA - facc| / max(DA, facc), or None when either is missing or not positive."""
    try:
        da, fa = float(da_km2), float(facc_km2)
    except (TypeError, ValueError):
        return None
    if math.isnan(da) or math.isnan(fa) or max(da, fa) <= 0:
        return None
    return abs(da - fa) / max(da, fa)


def haversine_m(lat1, lon1, lat2, lon2):
    r = 6_371_008.8
    p1, p2 = np.radians(lat1), np.radians(lat2)
    dp, dl = p2 - p1, np.radians(np.asarray(lon2) - np.asarray(lon1))
    a = np.sin(dp / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(dl / 2) ** 2
    return 2 * r * np.arcsin(np.sqrt(a))


def unit_xyz(lat, lon):
    la, lo = np.radians(lat), np.radians(lon)
    return np.column_stack([np.cos(la) * np.cos(lo), np.cos(la) * np.sin(lo), np.sin(la)])


def evaluate_pair(match_dist_m, width, da_km2, facc_km2, lakeflag=None):
    """The pairing decision for one gauge-node pair: dict(threshold_m, dist_passed, da_ratio_sym, da_result, matched, filter_path)."""
    thr = threshold_for(width)
    dist_ok = bool(match_dist_m is not None and match_dist_m <= thr and match_dist_m <= DIST_ABSOLUTE_CAP_M)
    ratio = da_ratio_sym(da_km2, facc_km2)
    da_res = None if ratio is None else bool(ratio <= DA_TOLERANCE)
    lake_drop = lakeflag is not None and not pd.isna(lakeflag) and int(lakeflag) in LAKE_DROP_FLAGS
    if da_res is None:
        matched, path = dist_ok, "distance_only"
    else:
        matched, path = dist_ok and da_res, "distance_and_da"
    if lake_drop and matched:
        matched, path = False, path + "+lake_cleanup"
    return dict(threshold_m=thr, dist_passed=dist_ok, da_ratio_sym=ratio, da_result=da_res, matched=matched, filter_path=path)


def review_group(ev, match_dist_m):
    """Review group for a pair."""
    if ev["matched"]:
        return "01_matched"
    ratio = ev["da_ratio_sym"]
    if ev["dist_passed"] and ev["da_result"] is False and ratio is not None and 0.30 < ratio <= 0.50:
        return "02_da_borderline"
    near = match_dist_m is not None and match_dist_m <= NEAR_MISS_M and not ev["dist_passed"]
    if near and ev["da_result"] is True:
        return "03_da_pass_dist_fail"
    if near and ev["da_result"] is None:
        return "04_no_da_near_miss"
    return "05_other_unmatched"


# ── SWORD access ─────────────────────────────────────────────────────────────
NODE_COLS = ["node_id", "reach_id", "x", "y", "river_name", "node_len", "width", "max_width", "width_var", "facc", "wse",
             "lakeflag", "main_side", "trib_flag", "n_chan_max", "n_chan_mod", "type", "obstr_type", "grod_id", "hfalls_id",
             "dist_out", "meand_len", "sinuosity", "manual_add"]
REACH_COLS = ["reach_id", "river_name", "width", "max_width", "facc", "wse", "slope", "lakeflag", "main_side", "trib_flag",
              "n_chan_max", "n_chan_mod", "type", "obstr_type", "grod_id", "dist_out", "rch_id_up", "rch_id_dn", "reach_len",
              "swot_obs", "swot_orbit"]


class Sword:
    """SWORD node and reach tables by region, loaded on demand from <dir>/<region>_sword_{nodes,reaches}_<version>.gpkg."""

    def __init__(self, sword_dir, version="v17b"):
        self.dir, self.version = Path(sword_dir), version
        self._nodes, self._reaches, self._trees = {}, {}, {}

    def path(self, region, kind):
        return self.dir / f"{region}_sword_{kind}_{self.version}.gpkg"

    def available_regions(self):
        return [r for r in REGIONS if self.path(r, "nodes").exists() and self.path(r, "reaches").exists()]

    def _read(self, region, kind, cols):
        import pyogrio
        p = self.path(region, kind)
        have = set(pyogrio.read_info(p)["fields"])
        df = pyogrio.read_dataframe(p, columns=[c for c in cols if c in have], read_geometry=False)
        key = "node_id" if kind == "nodes" else "reach_id"
        df[key] = df[key].astype(str)
        if "reach_id" in df:
            df["reach_id"] = df["reach_id"].astype(str)
        return df.set_index(key, drop=False)

    def nodes(self, region):
        if region not in self._nodes:
            self._nodes[region] = self._read(region, "nodes", NODE_COLS)
        return self._nodes[region]

    def reaches(self, region):
        if region not in self._reaches:
            self._reaches[region] = self._read(region, "reaches", REACH_COLS)
        return self._reaches[region]

    @staticmethod
    def region_of(sword_id):
        return REGION_BY_DIGIT.get(str(sword_id).strip()[:1])

    @staticmethod
    def guess_regions(lat, lon):
        """Candidate SWORD regions for a point from rough, overlapping continent boxes (a shortcut; nearest() falls back to all)."""
        r = []
        if lon < -25 and lat > 5: r.append("na")
        if -95 < lon < -30 and lat < 15: r.append("sa")
        if -30 < lon < 70 and lat > 30: r.append("eu")
        if -30 < lon < 60 and lat < 40: r.append("af")
        if lon > 25 and lat > -12: r.append("as")
        if lon > 90 and lat < 5 or lon < -150: r.append("oc")
        return r

    def nearest(self, lat, lon, regions=None):
        """Nearest node over the given regions (default: the guessed regions, then all available if nothing lies within the
        absolute distance cap). Returns (region, node row, distance in m)."""
        if regions is None:
            avail = self.available_regions()
            guess = [g for g in self.guess_regions(float(lat), float(lon)) if g in avail]
            best = self.nearest(lat, lon, guess) if guess else None
            if best is not None and best[2] <= DIST_ABSOLUTE_CAP_M:
                return best
            return self.nearest(lat, lon, avail)
        from scipy.spatial import cKDTree
        best = None
        q = unit_xyz(np.atleast_1d(lat), np.atleast_1d(lon))
        for reg in regions:
            nd = self.nodes(reg)
            if reg not in self._trees:
                self._trees[reg] = cKDTree(unit_xyz(nd["y"].values, nd["x"].values))
            _, i = self._trees[reg].query(q, k=1)
            row = nd.iloc[int(i[0])]
            d = float(haversine_m(lat, lon, row["y"], row["x"]))
            if best is None or d < best[2]:
                best = (reg, row, d)
        return best

    def neighbour_names(self, region, rch_ids):
        if rch_ids is None or str(rch_ids).lower() in ("", "nan", "none"):
            return ""
        names = self.reaches(region)["river_name"]
        out = {names.get(p) for p in str(rch_ids).split()}
        return " / ".join(sorted(n for n in out if isinstance(n, str) and n not in ("NODATA", "NaN")))


# ── imagery ──────────────────────────────────────────────────────────────────
# Each source: (url template or 'esri', zoom, license, attribution, redistributable)
# EOX licenses as published on s2maps.eu (please confirm before release): the 2016 mosaic is CC BY 4.0, later years CC BY-NC-SA 4.0.
SOURCES = {
    "usgs_imagery": ("https://basemap.nationalmap.gov/arcgis/rest/services/USGSImageryOnly/MapServer/tile/{z}/{y}/{x}", 15,
                     "Public domain (U.S. Government)", "USGS The National Map: Orthoimagery", True),
    "s2cloudless_2023": ("https://tiles.maps.eox.at/wmts/1.0.0/s2cloudless-2023_3857/default/g/{z}/{y}/{x}.jpg", 14,
                         "CC BY-NC-SA 4.0", "Sentinel-2 cloudless 2023 by EOX IT Services GmbH (contains modified Copernicus Sentinel data 2023)", True),
    "s2cloudless_2016": ("https://tiles.maps.eox.at/wmts/1.0.0/s2cloudless_3857/default/g/{z}/{y}/{x}.jpg", 14,
                         "CC BY 4.0", "Sentinel-2 cloudless 2016 by EOX IT Services GmbH (contains modified Copernicus Sentinel data 2016)", True),
    "esri_z14": ("esri", 14, "Esri terms of use (not for redistribution)", "Esri World Imagery", False),
    "esri_z13": ("esri", 13, "Esri terms of use (not for redistribution)", "Esri World Imagery", False),
    "esri_z15": ("esri", 15, "Esri terms of use (not for redistribution)", "Esri World Imagery", False),
    "s2cloudless_2020": ("https://tiles.maps.eox.at/wmts/1.0.0/s2cloudless-2020_3857/default/g/{z}/{y}/{x}.jpg", 14,
                         "CC BY-NC-SA 4.0", "Sentinel-2 cloudless 2020 by EOX IT Services GmbH (contains modified Copernicus Sentinel data 2020)", True),
}
# Tried in order; the first source with a cloud fraction <= the threshold is kept, otherwise the clearest one.
PRESETS = {
    "open": ["usgs_imagery", "s2cloudless_2023", "s2cloudless_2016"],          # default: shareable (US 1 m, else 10 m)
    "open-cc-by": ["usgs_imagery", "s2cloudless_2016"],                         # no non-commercial clause
    "esri": ["esri_z14", "esri_z13", "esri_z15", "s2cloudless_2020"],          # Esri imagery; not for redistribution
}


def cloud_fraction(img: np.ndarray) -> float:
    """Fraction of bright, low-chroma (white/grey) pixels -- clouds, snow, haze, no-data -- over the central 50% x 50% crop
    (where the gauge and matched node are drawn)."""
    h, w = img.shape[:2]
    crop = img[h // 4: 3 * h // 4, w // 4: 3 * w // 4, :3].astype(np.int16)
    bright = crop.min(axis=-1) > 190
    neutral = (crop.max(axis=-1) - crop.min(axis=-1)) < 40
    return float((bright & neutral).mean())


def blank_fraction(img: np.ndarray) -> float:
    """Fraction of the central crop that is flat no-data (identical neighbouring pixels in all bands)."""
    h, w = img.shape[:2]
    crop = img[h // 4: 3 * h // 4, w // 4: 3 * w // 4, :3].astype(np.int16)
    flat = (np.abs(np.diff(crop, axis=1)).sum(axis=-1) == 0)
    return float(flat.mean())


def fetch_basemap(xmin, ymin, xmax, ymax, preset="open", threshold=CLOUD_RETRY_THRESHOLD):
    """Try the preset's sources in order; return dict(img, extent, source, cloud_frac, license, attribution, redistributable)
    for the first acceptable one (cloud and no-data fraction <= threshold), else the clearest, else None."""
    import contextily as cx
    best = None
    for name in PRESETS[preset]:
        url, zoom, lic, attr, ok_share = SOURCES[name]
        src = cx.providers.Esri.WorldImagery if url == "esri" else url
        try:
            img, ext = cx.bounds2img(xmin, ymin, xmax, ymax, zoom=zoom, source=src)
        except Exception:
            continue                      # outside coverage (e.g. USGS outside the US) or unreachable
        bad = max(cloud_fraction(img), blank_fraction(img))
        cand = dict(img=img, extent=ext, source=name, cloud_frac=bad, license=lic, attribution=attr, redistributable=ok_share)
        if best is None or bad < best["cloud_frac"]:
            best = cand
        if bad <= threshold:
            break
    return best
