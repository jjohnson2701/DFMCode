#!/usr/bin/env python3
"""Figure 1 — DFM -> DFMS.v1 matching Sankey.

Original: fig_sankey_filter_paths_09092026_compact_large.py, run 2026-09-09.
Inputs : DATA/dfm_v1_all_station_matches_07222026.parquet  (one row per candidate station-reach pair)
         DATA/dfms_v1_station_matches_07222026.parquet      (delivered stations, SWOT-era flag)
Outputs: FIG_DIR/fig1_sankey.{png,svg,html}

Reject flows (DA-fail pool, far rejects, not-restored sink) are drawn on a compressed scale so
the matched -> DFMS -> active pathway stays legible; blocks that were shrunk are labelled
"(compressed)". Filter constants come from pipeline/3_build_dfms/filters.py.
"""
from __future__ import annotations

import sys
from collections import defaultdict
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "3_build_dfms"))
from dfm_paths import DATA, FIG_DIR
from filters import DA_TOLERANCE, DIST_ABSOLUTE_CAP_M  # noqa: F401  (DA_TOLERANCE documented in caption)

FIG_DIR.mkdir(parents=True, exist_ok=True)
ASM_PATH = DATA / "dfm_v1_all_station_matches_07222026.parquet"
SM_PATH = DATA / "dfms_v1_station_matches_07222026.parquet"
STEM = FIG_DIR / "fig1_sankey"
NEAR_MISS_DIST_M = 2_000

# Broken scale: reject flows <= KNEE render true size; the excess above KNEE is shrunk by SHRINK.
KNEE, SHRINK = 800, 0.08
def comp(v: float) -> float:
    return v if v <= KNEE else KNEE + (v - KNEE) * SHRINK

FS_LABEL, FS_NOTE, FS_LEG = 26, 20, 22
WIDTH, HEIGHT = 1900, 1330
NODE_PAD, NODE_THICK = 26, 22
MARGIN = dict(l=20, r=330, t=30, b=70)

# Node colours: blue = surviving pathway, green = released product, orange = manual review,
# red = removed (cleanup or reviewer), grey = rejected, purple = in DFMS.v1 but not SWOT-era active.
C_START="#34495e"; C_DA_PA="#2c7fb8"; C_DA_MI="#9ecae1"; C_DA_FA="#969696"
C_PATH=C_DA_PA
C_KEEP="#41ab5d"; C_MATCH=C_KEEP; C_DORM="#9e9ac8"
C_REVIEW="#fe9929"; C_EXCL="#d6604d"; C_REJECT="#bdbdbd"; C_NOSWOT="#fdae6b"
# Link colours follow the source node, except red which marks removal and follows the destination.
L_DAPA="rgba(44,127,184,0.40)"; L_DAMI="rgba(158,202,225,0.50)"; L_DAFA="rgba(150,150,150,0.30)"
L_PATH=L_DAPA
L_KEEP="rgba(65,171,93,0.45)";  L_MATCH=L_KEEP;                  L_REVIEW="rgba(254,153,41,0.60)"
L_EXCL="rgba(214,96,77,0.60)";  L_REJ="rgba(189,189,189,0.35)";  L_NOSWOT="rgba(253,174,107,0.60)"
L_ACTIVE=L_KEEP;                 L_DORM="rgba(158,154,200,0.60)"

LEGEND = [
    (C_DA_PA,  "Passes drainage-area check"),
    (C_DA_MI,  "No drainage area reported"),
    (C_REVIEW, "Routed to manual review"),
    (C_EXCL,   "Removed (cleanup rule or reviewer)"),
    (C_REJECT, "Rejected, not carried forward"),
    (C_KEEP,   "Released in DFMS.v1"),
    (C_NOSWOT, "No SWOT overpass"),
    (C_DORM,   "In DFMS.v1, not active in SWOT era"),
]


def compute_flows(a: pd.DataFrame) -> dict:
    N = len(a)
    dist_ok = a["dist_passed"] == True                      # noqa: E712
    da = a["da_result"]
    da_pa, da_mi, da_fa = (da == True), da.isna(), (da == False)  # noqa: E712
    near = a["match_dist_m"] <= NEAR_MISS_DIST_M
    lake = a["lakeflag"].isin([1, 2])
    far5 = a["match_dist_m"] > DIST_ABSOLUTE_CAP_M
    matched = a["matched"] == True                          # noqa: E712

    prelim = dist_ok & (da_pa | da_mi)
    clean_lake = prelim & lake
    clean_far = prelim & ~lake & far5
    auto_matched = prelim & ~clean_lake & ~clean_far
    adds = matched & ~auto_matched
    drops = ~matched & auto_matched

    f = {"total": N}
    f["da_pass"], f["da_missing"], f["da_fail"] = int(da_pa.sum()), int(da_mi.sum()), int(da_fa.sum())
    f["pa_dist_pass"] = int((da_pa & dist_ok).sum())
    f["mi_dist_pass"] = int((da_mi & dist_ok).sum())
    f["prelim"] = int(prelim.sum())
    f["clean_lake"] = int(clean_lake.sum()); f["clean_far"] = int(clean_far.sum())
    f["auto_matched"] = int(auto_matched.sum())
    poolA = da_pa & ~dist_ok & near
    poolB = da_mi & ~dist_ok & near
    poolC = da_fa
    far_pa = da_pa & ~dist_ok & ~near
    far_mi = da_mi & ~dist_ok & ~near
    f["poolA"], f["poolB"], f["poolC"] = int(poolA.sum()), int(poolB.sum()), int(poolC.sum())
    f["far_pa"], f["far_mi"] = int(far_pa.sum()), int(far_mi.sum())
    f["addA"] = int((adds & poolA).sum()); f["addB"] = int((adds & poolB).sum())
    f["addC"] = int((adds & poolC).sum())
    f["add_lake"] = int((adds & clean_lake).sum()); f["add_far"] = int((adds & clean_far).sum())
    f["adds"], f["drops"] = int(adds.sum()), int(drops.sum())
    f["poolA_no"] = f["poolA"] - f["addA"]; f["poolB_no"] = f["poolB"] - f["addB"]
    f["poolC_no"] = f["poolC"] - f["addC"]
    f["lake_removed"] = f["clean_lake"] - f["add_lake"]; f["far_removed"] = f["clean_far"] - f["add_far"]
    f["kept"] = f["auto_matched"] - f["drops"]
    f["matched"] = int(matched.sum())
    f["in_dfms"] = int((a["in_dfms"] == True).sum())         # noqa: E712
    f["no_swot"] = int((a["dfms_excluded_reason"] == "swot_obs_zero").sum())

    sm = pd.read_parquet(SM_PATH, columns=["station_active_swot_era"])
    f["active_swot"] = int((sm["station_active_swot_era"] == True).sum())   # noqa: E712
    f["notactive_swot"] = len(sm) - f["active_swot"]

    assert f["da_pass"] + f["da_missing"] + f["da_fail"] == N
    assert f["prelim"] - f["clean_lake"] - f["clean_far"] == f["auto_matched"]
    assert f["addA"] + f["addB"] + f["addC"] + f["add_lake"] + f["add_far"] == f["adds"]
    assert f["kept"] + f["adds"] == f["matched"]
    assert f["matched"] - f["no_swot"] == f["in_dfms"]
    assert f["active_swot"] + f["notactive_swot"] == f["in_dfms"]
    return f


def build_figure(f: dict) -> go.Figure:
    N = f["total"]
    km = DIST_ABSOLUTE_CAP_M // 1000
    pdfms = lambda x: f"{100 * x / f['in_dfms']:.0f}%"   # percentages are of DFMS.v1
    not_restored = f['poolA_no'] + f['poolB_no'] + f['poolC_no'] + f['lake_removed'] + f['far_removed']
    far_rej = f['far_pa'] + f['far_mi']

    nodes = [
        (f"Candidate pairs<br>{N:,}", C_START),                                           # 0
        (f"DA pass<br>{f['da_pass']:,}", C_DA_PA),                                        # 1
        (f"DA missing<br>{f['da_missing']:,}", C_DA_MI),                                  # 2
        (f"DA fail<br>{f['da_fail']:,}", C_DA_FA),                                        # 3
        (f"Dist-pass & DA-ok<br>{f['prelim']:,}", C_PATH),                                # 4
        (f"Near-miss, DA agrees · {f['poolA']:,}", C_REVIEW),                             # 5
        (f"Near-miss, no DA · {f['poolB']:,}", C_REVIEW),                                 # 6
        (f"DA mismatch · {f['poolC']:,}", C_REVIEW),                                      # 7
        (f"Too far<br>{far_rej:,}", C_REJECT),                                            # 8
        (f"Lake/canal<br>{f['clean_lake']:,}", C_EXCL),                                   # 9
        (f"&gt;{km} km<br>{f['clean_far']:,}", C_EXCL),                                   # 10
        (f"Auto-matched<br>{f['auto_matched']:,}", C_PATH),                               # 11
        (f"<b>Reviewer add-backs +{f['adds']:,}</b><br>"
         f"{f['addA']} near-miss, DA agrees<br>"
         f"{f['addC']} DA mismatch · {f['addB']} no DA<br>"
         f"{f['add_lake']+f['add_far']} cleanup restored", C_REVIEW),                     # 12
        (f"Reviewer excluded<br>−{f['drops']:,}", C_EXCL),                               # 13
        (f"Not restored<br>{not_restored:,}", C_REJECT),                                  # 14
        (f"<b>Matched pairs</b><br>{f['matched']:,}", C_PATH),                            # 15
        (f"<b>In DFMS.v1</b><br>{f['in_dfms']:,}", C_MATCH),                              # 16
        (f"No SWOT overpass<br>{f['no_swot']:,}", C_NOSWOT),                              # 17
        (f"<b>Active in SWOT era</b><br>"
         f"{f['active_swot']:,} ({pdfms(f['active_swot'])})", C_MATCH),                   # 18
        (f"Not active<br>{f['notactive_swot']:,} "
         f"({pdfms(f['notactive_swot'])})", C_DORM),                                      # 19
    ]
    labels = [n[0] for n in nodes]; colors = [n[1] for n in nodes]

    # Displayed link values: matched-relevant flows true size, reject bulk compressed; pool
    # inbound = true add-back out + compressed not-restored out so conservation holds.
    d = {
        (1,4): f['pa_dist_pass'], (2,4): f['mi_dist_pass'],
        (4,9): f['clean_lake'], (4,10): f['clean_far'], (4,11): f['auto_matched'],
        (5,12): f['addA'], (6,12): f['addB'], (7,12): f['addC'],
        (9,12): f['add_lake'], (10,12): f['add_far'],
        (11,15): f['kept'], (11,13): f['drops'], (12,15): f['adds'],
        (15,16): f['in_dfms'], (15,17): f['no_swot'],
        (16,18): f['active_swot'], (16,19): f['notactive_swot'],
        (5,14): comp(f['poolA_no']), (6,14): comp(f['poolB_no']), (7,14): comp(f['poolC_no']),
        (9,14): comp(f['lake_removed']), (10,14): comp(f['far_removed']),
        (1,8): comp(f['far_pa']), (2,8): comp(f['far_mi']),
    }
    d[(1,5)] = f['addA'] + comp(f['poolA_no'])
    d[(2,6)] = f['addB'] + comp(f['poolB_no'])
    d[(3,7)] = f['addC'] + comp(f['poolC_no'])
    d[(0,1)] = d[(1,4)] + d[(1,5)] + d[(1,8)]
    d[(0,2)] = d[(2,4)] + d[(2,6)] + d[(2,8)]
    d[(0,3)] = d[(3,7)]

    lcmap = {
        (0,1):L_DAPA,(0,2):L_DAMI,(0,3):L_DAFA,(1,4):L_DAPA,(1,5):L_DAPA,(1,8):L_REJ,
        (2,4):L_DAMI,(2,6):L_DAMI,(2,8):L_REJ,(3,7):L_DAFA,(4,9):L_EXCL,(4,10):L_EXCL,
        (4,11):L_PATH,(5,12):L_REVIEW,(6,12):L_REVIEW,(7,12):L_REVIEW,(9,12):L_REVIEW,
        (10,12):L_REVIEW,(5,14):L_REJ,(6,14):L_REJ,(7,14):L_REJ,(9,14):L_REJ,(10,14):L_REJ,
        (11,15):L_PATH,(11,13):L_EXCL,(12,15):L_REVIEW,(15,16):L_MATCH,(15,17):L_NOSWOT,
        (16,18):L_ACTIVE,(16,19):L_DORM,
    }
    order = [(0,1),(0,2),(0,3),(1,4),(1,5),(1,8),(2,4),(2,6),(2,8),(3,7),(4,9),(4,10),(4,11),
             (5,12),(6,12),(7,12),(9,12),(10,12),(5,14),(6,14),(7,14),(9,14),(10,14),
             (11,15),(11,13),(12,15),(15,16),(15,17),(16,18),(16,19)]
    s=[k[0] for k in order]; t=[k[1] for k in order]; v=[d[k] for k in order]; lc=[lcmap[k] for k in order]

    outs=defaultdict(float); ins=defaultdict(float)
    for (a_,b_),val in d.items():
        outs[a_]+=val; ins[b_]+=val
    dsize={i:max(outs[i],ins[i]) for i in range(len(nodes))}
    Ndisp=dsize[0]

    tsize={0:N,1:f['da_pass'],2:f['da_missing'],3:f['da_fail'],4:f['prelim'],5:f['poolA'],
           6:f['poolB'],7:f['poolC'],8:far_rej,9:f['clean_lake'],10:f['clean_far'],
           11:f['auto_matched'],12:f['adds'],13:f['drops'],14:not_restored,15:f['matched'],
           16:f['in_dfms'],17:f['no_swot'],18:f['active_swot'],19:f['notactive_swot']}
    for i in range(len(nodes)):
        if dsize[i] < 0.7 * tsize[i]:
            labels[i] += " <i>(compressed)</i>"

    # Left three columns stack by displayed size; right side is hand-anchored.
    xs=[0.0]*len(nodes); ys=[0.0]*len(nodes)
    for x, col in [(0.01,[0]), (0.13,[1,2,3]), (0.31,[4,5,6,8,7])]:
        cur=0.005
        for i in col:
            h=dsize[i]/Ndisp
            xs[i]=x; ys[i]=min(0.99, cur+h/2.0); cur+=h+0.012
    manual = {11:(0.47,0.21), 9:(0.47,0.50), 10:(0.55,0.71),
              12:(0.61,0.55), 13:(0.585,0.40), 14:(0.70,0.83),
              15:(0.72,0.21), 17:(0.83,0.45),
              16:(0.83,0.21), 18:(0.95,0.14), 19:(0.95,0.35)}
    for i,(x,y) in manual.items():
        xs[i]=x; ys[i]=y

    # In-node labels are blanked and re-drawn as boxed annotations for legibility.
    node_labels = [""] * len(nodes)
    side = {0:'r',1:'r',2:'r',3:'r',4:'r',5:'r',6:'r',7:'r',8:'r',9:'r',10:'r',11:'r',
            12:'r',13:'r',14:'r',15:'l',16:'l',17:'r',18:'r',19:'r'}
    dy = {0: +0.13, 11: +0.09, 14: +0.14}   # nudges so labels clear neighbours / the colour key
    dx = {}
    label_bg = {12: "rgba(254,236,209,0.95)"}
    label_bd = {12: "rgba(217,95,14,0.55)"}

    fig = go.Figure(go.Sankey(
        arrangement="fixed",
        node=dict(label=node_labels, x=xs, y=ys, color=colors, pad=NODE_PAD, thickness=NODE_THICK,
                  line=dict(color="rgba(0,0,0,0.35)", width=0.5)),
        link=dict(source=s, target=t, value=v, color=lc),
    ))
    for i in range(len(nodes)):
        r = side[i] == 'r'
        fig.add_annotation(
            x=xs[i] + (0.007 if r else -0.007) + dx.get(i, 0.0),
            y=1 - ys[i] + dy.get(i, 0.0),
            xref="paper", yref="paper", showarrow=False,
            xanchor="left" if r else "right", yanchor="middle",
            align="left" if r else "right", text=labels[i],
            font=dict(size=FS_LABEL, color="#1a1a1a", family="Helvetica, Arial, sans-serif"),
            bgcolor=label_bg.get(i, "rgba(255,255,255,0.90)"),
            bordercolor=label_bd.get(i, "rgba(0,0,0,0.18)"),
            borderwidth=1.2 if i in label_bd else 0.6, borderpad=4,
        )
    fig.add_annotation(x=0.0, y=-0.030, xref="paper", yref="paper", showarrow=False,
                       xanchor="left", yanchor="top",
                       text="<b>DA = drainage area.</b>   Blocks marked <i>(compressed)</i> "
                            "are not to scale; true counts are labelled.",
                       font=dict(size=FS_NOTE, color="#555555"),
                       bgcolor="rgba(255,255,255,0.9)", borderpad=3)

    # Colour key: single bordered column in the bottom-right corner, extending into the right margin.
    plot_w = WIDTH - MARGIN["l"] - MARGIN["r"]
    plot_h = HEIGHT - MARGIN["t"] - MARGIN["b"]
    sw_w, sw_h = 28 / plot_w, 26 / plot_h
    row_px = 40
    leg_x = 0.905
    leg_x1 = 1.198
    y_bot = 0.0 + 22 / plot_h
    row_y = [y_bot + (7 - k) * row_px / plot_h for k in range(8)]
    fig.add_shape(type="rect", xref="paper", yref="paper", layer="above",
                  x0=leg_x - 0.012, x1=leg_x1,
                  y0=row_y[-1] - 0.5 * row_px / plot_h, y1=row_y[0] + 0.5 * row_px / plot_h,
                  fillcolor="rgba(255,255,255,0.94)",
                  line=dict(color="rgba(0,0,0,0.30)", width=1.0))
    for k, (swatch, text) in enumerate(LEGEND):
        x0 = leg_x; y0 = row_y[k]
        fig.add_shape(type="rect", xref="paper", yref="paper", layer="above",
                      x0=x0, x1=x0 + sw_w, y0=y0 - sw_h / 2, y1=y0 + sw_h / 2,
                      fillcolor=swatch, line=dict(color="rgba(0,0,0,0.35)", width=0.5))
        fig.add_annotation(x=x0 + sw_w + 0.008, y=y0, xref="paper", yref="paper",
                           showarrow=False, xanchor="left", yanchor="middle", text=text,
                           font=dict(size=FS_LEG, color="#333333",
                                     family="Helvetica, Arial, sans-serif"))

    fig.update_layout(
        font=dict(size=FS_LABEL, family="Helvetica, Arial, sans-serif", color="#1a1a1a"),
        paper_bgcolor="white", plot_bgcolor="white",
        width=WIDTH, height=HEIGHT, margin=MARGIN,
    )
    return fig


def main():
    a = pd.read_parquet(ASM_PATH)
    f = compute_flows(a)
    fig = build_figure(f)
    png, svg, html = STEM.with_suffix(".png"), STEM.with_suffix(".svg"), STEM.with_suffix(".html")
    fig.write_image(str(png), scale=2); fig.write_image(str(svg)); fig.write_html(str(html))
    print(f"Wrote:\n  {png}\n  {svg}\n  {html}")


if __name__ == "__main__":
    main()
