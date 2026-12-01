"""Figure 4 — Q = v·A internal-consistency validation.

Original: fig5_qva_validation.py (Jun15Export/scripts), run 2026-06-15.
Input  : DATA/dfm_v1_06102026.parquet
Outputs: FIG_DIR/fig4_qva.{png,svg}

(a) Hexbin of reported Q vs computed v·A for records with Q, v, A all non-null and non-zero,
Q > 0, v·A > 0, and 0.01 <= (v·A)/Q <= 100 (extreme ratios excluded as entry/unit errors).
(b) Relative error |Q − vA| / |Q| by USGS quality rating (US only). The printed n, median
error and within-5 % fraction are the values quoted in the manuscript
(n = 4,067,673; median 0.22 %; 96.2 % within 5 %; Poor n = 491,400).
"""
import sys
from pathlib import Path
import warnings

import numpy as np
import pandas as pd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.ticker as mticker

warnings.filterwarnings('ignore')
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from dfm_paths import DATA, FIG_DIR

FIG_DIR.mkdir(parents=True, exist_ok=True)
DFM_PATH = DATA / 'dfm_v1_06102026.parquet'

print("Loading data...")
cols = ['discharge_m3s', 'measured_velocity_ms', 'measured_area_m2', 'measured_rating_diff', 'country']
df = pd.read_parquet(DFM_PATH, columns=cols)
print(f"  Loaded {len(df):,} rows")

mask = (
    df['discharge_m3s'].notna() &
    df['measured_velocity_ms'].notna() &
    df['measured_area_m2'].notna() &
    (df['discharge_m3s'] != 0) &
    (df['measured_velocity_ms'] != 0) &
    (df['measured_area_m2'] != 0)
)
df = df[mask].copy()
print(f"  After non-null/non-zero filter: {len(df):,} rows")

n_neg = (df['discharge_m3s'] < 0).sum()
print(f"  Negative discharge: {n_neg:,} ({100*n_neg/len(df):.2f}%)")
df = df[df['discharge_m3s'] > 0]

df['q_calc'] = df['measured_velocity_ms'] * df['measured_area_m2']
df = df[df['q_calc'] > 0]

ratio = df['q_calc'] / df['discharge_m3s']
n_extreme = ((ratio > 100) | (ratio < 0.01)).sum()
print(f"  Extreme ratio records excluded: {n_extreme:,} ({100*n_extreme/len(df):.3f}%)")
df = df[(ratio >= 0.01) & (ratio <= 100)]
print(f"  After all filters: {len(df):,} rows")

df['rel_err'] = np.abs(df['q_calc'] - df['discharge_m3s']) / np.abs(df['discharge_m3s'])
median_rel_err = df['rel_err'].median() * 100
pct_within_5pct = (df['rel_err'] < 0.05).mean() * 100
print(f"  Median relative error: {median_rel_err:.2f}%")
print(f"  Within 5%: {pct_within_5pct:.1f}%")

fig = plt.figure(figsize=(13, 5.5))
ax_hex = fig.add_axes([0.07, 0.12, 0.42, 0.78])
ax_vio = fig.add_axes([0.64, 0.12, 0.34, 0.78])

# (a) hexbin
x = df['q_calc'].values
y = df['discharge_m3s'].values
log_x = np.log10(np.clip(x, 1e-4, None))
log_y = np.log10(np.clip(y, 1e-4, None))

hb = ax_hex.hexbin(log_x, log_y, gridsize=80, cmap='YlOrRd',
                   mincnt=1, bins='log', linewidths=0.1)

all_log = np.concatenate([log_x, log_y])
lim_lo = max(np.percentile(all_log, 0.1), -3)
lim_hi = min(np.percentile(all_log, 99.9), 5)
ax_hex.plot([lim_lo, lim_hi], [lim_lo, lim_hi], 'b-', lw=1.5, label='1:1', zorder=5)

cb = plt.colorbar(hb, ax=ax_hex, fraction=0.04, pad=0.02)
cb.set_label('log₁₀(count)', fontsize=10)
cb.ax.tick_params(labelsize=9)


def log_formatter(x, pos):
    val = 10**float(x)
    if val >= 1000:
        return f'{val/1000:.0f}k'
    elif val >= 1:
        return f'{val:.0f}'
    elif val >= 0.1:
        return f'{val:.1f}'
    else:
        return f'{val:.2f}'


ax_hex.xaxis.set_major_formatter(mticker.FuncFormatter(log_formatter))
ax_hex.yaxis.set_major_formatter(mticker.FuncFormatter(log_formatter))
ax_hex.set_xlim(lim_lo, lim_hi)
ax_hex.set_ylim(lim_lo, lim_hi)

tick_vals = [-3, -2, -1, 0, 1, 2, 3, 4, 5]
tick_vals = [v for v in tick_vals if lim_lo <= v <= lim_hi]
ax_hex.set_xticks(tick_vals)
ax_hex.set_yticks(tick_vals)

ax_hex.set_xlabel('Computed Q = v × A (m³/s)', fontsize=12)
ax_hex.set_ylabel('Reported discharge Q (m³/s)', fontsize=12)
ax_hex.tick_params(labelsize=10)
ax_hex.legend(fontsize=10, loc='upper left', framealpha=0.85)
ax_hex.set_title('(a) Q = v × A consistency check', fontsize=12, fontweight='bold', pad=5)

ax_hex.text(0.97, 0.04,
            f'n = {len(df):,}\nmedian |err| = {median_rel_err:.2f}%\nwithin 5% = {pct_within_5pct:.1f}%',
            transform=ax_hex.transAxes, fontsize=9.5, va='bottom', ha='right',
            bbox=dict(fc='white', ec='gainsboro', alpha=0.9, boxstyle='round,pad=0.3'))

# (b) relative error by quality rating (US only; Brazil carries no rating)
quality_order = ['Excellent', 'Good', 'Fair', 'Poor']
quality_colors = {
    'Excellent': '#1a9850',
    'Good':      '#91cf60',
    'Fair':      '#fee08b',
    'Poor':      '#d73027',
}

us = df[df['country'] == 'USA'].copy()
us_rated = us[us['measured_rating_diff'].isin(quality_order)]
print(f"  US rated records: {len(us_rated):,}")

groups = [us_rated.loc[us_rated['measured_rating_diff'] == q, 'rel_err'].values for q in quality_order]
ns     = [len(g) for g in groups]
groups_log = [np.log10(np.clip(g, 1e-5, 10)) for g in groups]

parts = ax_vio.violinplot(groups_log, positions=range(len(quality_order)),
                          showmedians=True, showextrema=False, widths=0.7)

for i, (body, q) in enumerate(zip(parts['bodies'], quality_order)):
    body.set_facecolor(quality_colors[q])
    body.set_edgecolor('gray')
    body.set_alpha(0.85)
parts['cmedians'].set_color('black')
parts['cmedians'].set_linewidth(2)

y_ticks = [-4, -3, -2, -1, 0, 1]
y_labels = ['0.01%', '0.1%', '1%', '10%', '100%', '1000%']
ax_vio.set_yticks(y_ticks)
ax_vio.set_yticklabels(y_labels, fontsize=10)
ax_vio.set_ylim(-5, 1.2)

ax_vio.set_xticks(range(len(quality_order)))
ax_vio.set_xticklabels([f'{q}\n(n={n:,})' for q, n in zip(quality_order, ns)], fontsize=10)
ax_vio.set_ylabel('Relative error |Q − vA| / |Q|', fontsize=12)
ax_vio.tick_params(axis='x', labelsize=10)

ax_vio.axhline(np.log10(0.05), color='steelblue', lw=1.2, ls='--', alpha=0.7, label='5% error')
ax_vio.legend(fontsize=10, framealpha=0.85)
ax_vio.set_title('(b) Relative error by quality rating\n(US measurements only)', fontsize=12, fontweight='bold', pad=5)

png_path = FIG_DIR / 'fig4_qva.png'
svg_path = FIG_DIR / 'fig4_qva.svg'
fig.savefig(png_path, dpi=300, bbox_inches='tight')
fig.savefig(svg_path, bbox_inches='tight')
plt.close(fig)
print(f"Saved: {png_path}")
print(f"  Data points in hexbin: {len(df):,}")
print(f"  Data points in violin: {len(us_rated):,}")
