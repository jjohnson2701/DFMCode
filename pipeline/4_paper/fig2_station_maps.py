"""Figure 2 — DFM -> DFMS filter-outcome maps (CONUS + Alaska inset, Brazil).

Original: Fig1_dfms_swot_coverage_07222026.py, run 2026-07-28.
Inputs : DATA/dfm_v1_all_station_matches_07222026.parquet  (per-station filter outcome)
         DATA/dfm_v1_06102026.parquet                       (SWOT-era activity overlay)
Outputs: FIG_DIR/fig2_station_maps.{png,svg}

Basemap (CartoDB Positron via contextily) is optional; a flat fill is used if unavailable.
"""
import sys
from pathlib import Path

import geopandas as gpd
import matplotlib.patches as mpatches
import matplotlib.pyplot as plt
import pandas as pd
import pyproj
from matplotlib.gridspec import GridSpec

try:
    import contextily as ctx
    HAVE_CTX = True
except Exception:
    HAVE_CTX = False

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from dfm_paths import DATA, FIG_DIR

FIG_DIR.mkdir(parents=True, exist_ok=True)
ALL_MATCHES = DATA / "dfm_v1_all_station_matches_07222026.parquet"
DFM_PATH = DATA / "dfm_v1_06102026.parquet"

# Later (higher zorder) categories draw on top.
CATEGORIES = {
    "Paired (DFMS.v1)":            {"color": "#2ca25f", "zorder": 5, "size": 8, "alpha": 0.9},
    "Matched, no SWOT obs":        {"color": "#99d8c9", "zorder": 4, "size": 4, "alpha": 0.7},
    "Rejected: DA mismatch":       {"color": "#8856a7", "zorder": 4, "size": 2.4, "alpha": 0.7},
    "Rejected: distance (has DA)": {"color": "#f0a500", "zorder": 2, "size": 1.2, "alpha": 0.4},
    "Rejected: distance (no DA)":  {"color": "#d99a9a", "zorder": 1, "size": 1.2, "alpha": 0.4},
}
SWOT_COLOR = "#0077b6"   # stations active during the SWOT science mission
SIZE_MULT = 0.75

CONUS_BOUNDS = (-140, 21, -65, 53)   # wide so the Alaska inset sits over open ocean
ALASKA_BOUNDS = (-180, 51, -129, 72)
BRAZIL_BOUNDS = (-75, -34, -34, 6)

_transformer = pyproj.Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True)


def to_mercator(lon, lat):
    return _transformer.transform(lon, lat)


def bounds_to_mercator(b):
    xmin, ymin = to_mercator(b[0], b[1])
    xmax, ymax = to_mercator(b[2], b[3])
    return xmin, ymin, xmax, ymax


def classify(row) -> str:
    """Filter outcome -> plotting category, using the final matched flag (so reviewer
    add-backs show as Paired and reviewer excludes fall into the rejected buckets)."""
    if row["matched"]:
        return "Paired (DFMS.v1)" if row["swot_obs"] > 0 else "Matched, no SWOT obs"
    if row["dist_passed"] and row["filter_path"] == "distance_and_da":
        return "Rejected: DA mismatch"
    if row["filter_path"] == "distance_and_da":
        return "Rejected: distance (has DA)"
    return "Rejected: distance (no DA)"


def load_and_classify(parquet_path: Path) -> gpd.GeoDataFrame:
    df = pd.read_parquet(parquet_path)
    df["category"] = df.apply(classify, axis=1)
    return gpd.GeoDataFrame(
        df, geometry=gpd.points_from_xy(df["station_long"], df["station_lat"]), crs="EPSG:4326")


def filter_bounds(gdf, b):
    return gdf[(gdf["station_lat"] >= b[1]) & (gdf["station_lat"] <= b[3]) &
              (gdf["station_long"] >= b[0]) & (gdf["station_long"] <= b[2])].copy()


def plot_filter_outcomes(ax, gdf_subset, size_scale=1.0):
    gdf_3857 = gdf_subset.to_crs("EPSG:3857")
    for cat, style in CATEGORIES.items():
        subset = gdf_3857[gdf_3857["category"] == cat]
        if len(subset) == 0:
            continue
        subset.plot(ax=ax, color=style["color"], markersize=style["size"] * size_scale * SIZE_MULT,
                    alpha=style["alpha"], zorder=style["zorder"])
    return gdf_3857


def plot_recent_overlay(ax, gdf_3857, recent_stations, size_scale=1.0):
    recent = gdf_3857[(gdf_3857["category"] == "Paired (DFMS.v1)") &
                      (gdf_3857["site_no"].isin(recent_stations))]
    if len(recent) > 0:
        recent.plot(ax=ax, color=SWOT_COLOR, markersize=6 * size_scale * SIZE_MULT, alpha=0.95, zorder=6)
    return len(recent)


def add_geo_ticks(ax, lons, lats, fontsize=9.5):
    ax.set_xticks([to_mercator(lon, 0)[0] for lon in lons])
    ax.set_xticklabels([f"{abs(lon)}°{'W' if lon < 0 else 'E'}" for lon in lons], fontsize=fontsize)
    ax.set_yticks([to_mercator(0, lat)[1] for lat in lats])
    ax.set_yticklabels([f"{abs(lat)}°{'S' if lat < 0 else 'N'}" for lat in lats], fontsize=fontsize)
    ax.tick_params(axis="both", length=3, color="0.6", labelcolor="0.4")
    for s in ["top", "right"]:
        ax.spines[s].set_visible(False)
    for s in ["left", "bottom"]:
        ax.spines[s].set_color("0.7")
        ax.spines[s].set_linewidth(0.6)


def add_basemap(ax, zoom=5):
    if not HAVE_CTX:
        ax.set_facecolor("#e8f4f8")
        return
    try:
        ctx.add_basemap(ax, source=ctx.providers.CartoDB.Positron, zoom=zoom, attribution=False)
    except Exception:
        ax.set_facecolor("#e8f4f8")


def count_legend(ax, gdf, n_swot, loc="lower right", fontsize=13):
    """Per-panel counts: swatch + count, in the same order as the main legend."""
    counts = gdf["category"].value_counts()
    handles = [mpatches.Patch(color=SWOT_COLOR)]
    labels = [f"{n_swot:,}"]
    for k, v in CATEGORIES.items():
        handles.append(mpatches.Patch(color=v["color"], alpha=min(v["alpha"] + 0.3, 1.0)))
        labels.append(f"{counts.get(k, 0):,}")
    return ax.legend(handles=handles, labels=labels, loc=loc, fontsize=fontsize,
                     framealpha=0.9, edgecolor="0.5", handlelength=1.1, handleheight=1.1,
                     handletextpad=0.5, labelspacing=0.35, borderpad=0.5)


def load_recent_stations(parquet_path: Path, cutoff="2023-04-01") -> dict:
    df = pd.read_parquet(parquet_path, columns=["country", "site_no", "measurement_datetime_utc"])
    df["measurement_datetime_utc"] = pd.to_datetime(df["measurement_datetime_utc"], utc=True)
    recent = df[df["measurement_datetime_utc"] >= pd.Timestamp(cutoff, tz="UTC")]
    return {country: set(grp["site_no"].unique()) for country, grp in recent.groupby("country")}


def main():
    print(f"Loading {ALL_MATCHES.name} ...")
    gdf_all = load_and_classify(ALL_MATCHES)
    gdf_us = gdf_all[gdf_all["country"] == "USA"].copy()
    gdf_br = gdf_all[gdf_all["country"] == "BRA"].copy()
    print(f"  USA {len(gdf_us):,}, BRA {len(gdf_br):,} stations")

    recent_by_country = load_recent_stations(DFM_PATH)

    gdf_conus = filter_bounds(gdf_us, CONUS_BOUNDS)
    gdf_alaska = filter_bounds(gdf_us, ALASKA_BOUNDS)
    gdf_brazil = filter_bounds(gdf_br, BRAZIL_BOUNDS)

    conus_m = bounds_to_mercator(CONUS_BOUNDS)
    ak_m = bounds_to_mercator(ALASKA_BOUNDS)
    br_m = bounds_to_mercator(BRAZIL_BOUNDS)

    # width_ratios = each panel's Mercator aspect, so both panels come out the same height.
    conus_ar = (conus_m[2] - conus_m[0]) / (conus_m[3] - conus_m[1])
    br_ar = (br_m[2] - br_m[0]) / (br_m[3] - br_m[1])

    fig = plt.figure(figsize=(20, 10))
    gs = GridSpec(1, 2, width_ratios=[conus_ar, br_ar], wspace=0.05, figure=fig)

    # CONUS
    ax_c = fig.add_subplot(gs[0])
    g3857 = plot_filter_outcomes(ax_c, gdf_conus, size_scale=1.0)
    n_swot_c = plot_recent_overlay(ax_c, g3857, recent_by_country.get("USA", set()), size_scale=1.0)
    add_basemap(ax_c, zoom=5)
    ax_c.set_xlim(conus_m[0], conus_m[2]); ax_c.set_ylim(conus_m[1], conus_m[3])
    ax_c.set_aspect("equal")
    add_geo_ticks(ax_c, lons=[-130, -120, -110, -100, -90, -80, -70], lats=[25, 30, 35, 40, 45, 50])
    ax_c.set_title("USA (CONUS)", fontsize=15, pad=8)

    patches = [mpatches.Patch(color=SWOT_COLOR, label="Paired + active measurements (Apr 2023+)")]
    patches += [mpatches.Patch(color=v["color"], label=k, alpha=min(v["alpha"] + 0.3, 1.0))
                for k, v in CATEGORIES.items()]
    main_leg = ax_c.legend(handles=patches, loc="lower left", fontsize=12, framealpha=0.85,
                           edgecolor="0.5", title="Filter outcome", title_fontsize=12)
    ax_c.add_artist(main_leg)
    count_legend(ax_c, gdf_conus, n_swot_c, loc="lower right", fontsize=11)

    # Alaska inset
    ax_ak = ax_c.inset_axes([0.0, 0.68, 0.22, 0.32])
    g_ak = plot_filter_outcomes(ax_ak, gdf_alaska, size_scale=1.3)
    n_swot_ak = plot_recent_overlay(ax_ak, g_ak, recent_by_country.get("USA", set()), size_scale=1.3)
    add_basemap(ax_ak, zoom=4)
    ax_ak.set_xlim(ak_m[0], ak_m[2]); ax_ak.set_ylim(ak_m[1], ak_m[3])
    ax_ak.set_aspect("equal")
    ax_ak.set_xticks([]); ax_ak.set_yticks([]); ax_ak.set_title("Alaska", fontsize=11, pad=3)
    ax_ak.patch.set_edgecolor("0.3"); ax_ak.patch.set_linewidth(1.5)
    count_legend(ax_ak, gdf_alaska, n_swot_ak, loc="upper right", fontsize=8.0)

    # Brazil
    ax_br = fig.add_subplot(gs[1])
    g_br = plot_filter_outcomes(ax_br, gdf_brazil, size_scale=1.5)
    n_swot_br = plot_recent_overlay(ax_br, g_br, recent_by_country.get("BRA", set()), size_scale=1.5)
    add_basemap(ax_br, zoom=4)
    ax_br.set_xlim(br_m[0], br_m[2]); ax_br.set_ylim(br_m[1], br_m[3])
    ax_br.set_aspect("equal")
    add_geo_ticks(ax_br, lons=[-70, -60, -50, -40], lats=[-30, -20, -10, 0])
    ax_br.set_title("Brazil", fontsize=15, pad=8)
    count_legend(ax_br, gdf_brazil, n_swot_br, loc="lower right", fontsize=11)

    out_png = FIG_DIR / "fig2_station_maps.png"
    out_svg = FIG_DIR / "fig2_station_maps.svg"
    fig.savefig(out_png, dpi=200, bbox_inches="tight", facecolor="white")
    fig.savefig(out_svg, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print(f"Saved: {out_png}")
    print(f"  CONUS active: {n_swot_c:,}  Alaska active: {n_swot_ak:,}  Brazil active: {n_swot_br:,}")
    print(f"  Total paired (DFMS.v1): {(gdf_all['category'] == 'Paired (DFMS.v1)').sum():,}")


if __name__ == "__main__":
    main()
