"""Figure 3 — Temporal coverage of DFM.v1.

Original: fig2_temporal_coverage_07222026.py, run 2026-07-28.
Input  : DATA/dfm_v1_06102026.parquet
Outputs: FIG_DIR/fig3_temporal.{png,svg}

Stacked bars of measurements per year (USA, Brazil) with an inset of cumulative unique
stations. Plot starts at the first year with >= 10 measurements and ends at 2025 (partial
2026 excluded).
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
df = pd.read_parquet(DFM_PATH, columns=['country', 'site_no', 'measurement_datetime_utc'])
print(f"  Loaded {len(df):,} rows")


def extract_year(s):
    try:
        return int(str(s)[:4])
    except Exception:
        return np.nan


df['year'] = df['measurement_datetime_utc'].map(extract_year)
bad = df['year'].isna().sum()
print(f"  Could not parse year: {bad} rows ({100*bad/len(df):.2f}%)")
df = df.dropna(subset=['year'])
df['year'] = df['year'].astype(int)
print(f"  Year range: {df['year'].min()} – {df['year'].max()}")

usa = df[df['country'] == 'USA']
bra = df[df['country'] == 'BRA']

all_years = np.arange(df['year'].min(), df['year'].max() + 1)
usa_counts = usa.groupby('year').size().reindex(all_years, fill_value=0)
bra_counts = bra.groupby('year').size().reindex(all_years, fill_value=0)

# Cumulative unique stations: a station counts from the year of its first measurement.
usa_station_year = usa.groupby('site_no')['year'].min()
bra_station_year = bra.groupby('site_no')['year'].min()

usa_cumul = pd.Series(0, index=all_years, dtype=int)
for yr in all_years:
    usa_cumul[yr] = (usa_station_year <= yr).sum()

bra_cumul = pd.Series(0, index=all_years, dtype=int)
for yr in all_years:
    bra_cumul[yr] = (bra_station_year <= yr).sum()

total_counts = usa_counts + bra_counts
start_yr = int(all_years[(total_counts >= 10).values][0])
end_yr = 2025

mask = (all_years >= start_yr) & (all_years <= end_yr)
plot_years = all_years[mask]
usa_plot = usa_counts[mask].values
bra_plot = bra_counts[mask].values
usa_cumul_plot = usa_cumul[mask].values
bra_cumul_plot = bra_cumul[mask].values

print(f"  Plot range: {start_yr}–{end_yr} ({len(plot_years)} years)")
print(f"  Total USA measurements in range: {usa_plot.sum():,}")
print(f"  Total BRA measurements in range: {bra_plot.sum():,}")
print(f"  Final unique stations: USA={usa_cumul_plot[-1]:,}, BRA={bra_cumul_plot[-1]:,}")

fig = plt.figure(figsize=(12, 5))
AX_LEFT, AX_BOT, AX_W, AX_H = 0.07, 0.09, 0.88, 0.88
ax_main = fig.add_axes([AX_LEFT, AX_BOT, AX_W, AX_H])
y_ax_max = (usa_plot + bra_plot).max() * 1.05


def data_y_to_fig(y):
    return AX_BOT + AX_H * (y / y_ax_max)


# Inset sits on the left between the 20k and 60k measurement lines.
ins_x      = AX_LEFT + 0.01
ins_width  = 0.26
ins_bottom = data_y_to_fig(20_000)
ins_top    = data_y_to_fig(60_000)
ax_ins = fig.add_axes([ins_x, ins_bottom, ins_width, ins_top - ins_bottom])

USA_COLOR = '#2166AC'
BRA_COLOR = '#D6604D'

ax_main.bar(plot_years, usa_plot, color=USA_COLOR, label=f'USA (n={usa_plot.sum():,})',
            width=1.0, linewidth=0)
ax_main.bar(plot_years, bra_plot, bottom=usa_plot, color=BRA_COLOR,
            label=f'Brazil (n={bra_plot.sum():,})', width=1.0, linewidth=0)

ax_main.set_xlim(start_yr - 1, end_yr + 1)
ax_main.set_ylim(0, y_ax_max)
ax_main.set_ylabel('Total DFMs per year', fontsize=13)
ax_main.tick_params(labelsize=11)
ax_main.yaxis.set_major_formatter(mticker.FuncFormatter(lambda x, _: f'{x/1000:.0f}k' if x >= 1000 else f'{x:.0f}'))

for ref_y in (20_000, 60_000):
    ax_main.axhline(ref_y, color='gray', lw=0.9, ls='--', alpha=0.65, zorder=0)

ax_main.legend(fontsize=11, loc='upper left', framealpha=0.85,
               bbox_to_anchor=(0.30, 0.98), bbox_transform=ax_main.transAxes)

n_early = int((total_counts[all_years < start_yr]).sum())
if n_early > 0:
    ax_main.text(0.01, 0.99, f'{n_early} measurements before {start_yr} not shown',
                 transform=ax_main.transAxes, fontsize=8, color='gray',
                 va='top', ha='left')

ax_ins.fill_between(plot_years, usa_cumul_plot, color=USA_COLOR, alpha=0.7,
                    label=f'USA (n={usa_cumul_plot[-1]:,})')
ax_ins.fill_between(plot_years, usa_cumul_plot + bra_cumul_plot, usa_cumul_plot,
                    color=BRA_COLOR, alpha=0.7, label=f'Brazil (n={bra_cumul_plot[-1]:,})')
ax_ins.set_title('Cumulative stations', fontsize=9, pad=3)
ax_ins.set_xlim(start_yr, end_yr)
ax_ins.yaxis.set_major_formatter(mticker.FuncFormatter(lambda x, _: f'{x/1000:.1f}k' if x >= 1000 else f'{x:.0f}'))
ax_ins.tick_params(axis='y', direction='in', pad=-28, labelsize=8)
ax_ins.tick_params(axis='x', labelsize=8)
for lbl in ax_ins.yaxis.get_ticklabels():
    lbl.set_horizontalalignment('left')
ax_ins.legend(fontsize=7.5, loc='lower right', framealpha=0.85)

png_path = FIG_DIR / 'fig3_temporal.png'
svg_path = FIG_DIR / 'fig3_temporal.svg'
fig.savefig(png_path, dpi=300, bbox_inches='tight')
fig.savefig(svg_path, bbox_inches='tight')
plt.close(fig)
print(f"Saved: {png_path}")
print(f"  Data points plotted: {(usa_plot + bra_plot).sum():,} measurements across {len(plot_years)} years")
