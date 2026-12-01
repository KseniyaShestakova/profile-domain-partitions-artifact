"""Four-dataset partition-strategy q-error heatmap from saved EC2 measurements."""
import argparse
import json
import math
import os
import tempfile
from pathlib import Path
os.environ.setdefault('MPLCONFIGDIR', str(Path(tempfile.gettempdir()) / 'ce-tradeoff-matplotlib'))
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib import colors, font_manager
import numpy as np

HERE = Path(__file__).resolve().parent
p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--data', type=Path, default=HERE / 'partition_server_results.json')
p.add_argument('--output', type=Path, default=HERE / 'generated')
p.add_argument('--font-dir', type=Path)
a = p.parse_args()
a.output.mkdir(parents=True, exist_ok=True)
for folder in ([a.font_dir] if a.font_dir else []) + [Path.home() / 'Library/Fonts']:
    if folder.is_dir():
        for font in sorted(folder.rglob('*')):
            if font.suffix.lower() in ('.ttf', '.otf'):
                font_manager.fontManager.addfont(str(font))
font_manager.findfont(font_manager.FontProperties(family='Linux Libertine'), fallback_to_default=False)
plt.rcParams.update({'font.family': 'Linux Libertine', 'font.size': 24,
                     'pdf.fonttype': 42, 'svg.fonttype': 'none'})
data = json.loads(a.data.read_text())
lookup = {(r['dataset'], r['strategy']): r for r in data['rows']}
datasets = [('stats', 'STATS-CEB'), ('imdb_full', 'IMDb-JOB-light'),
            ('financial', 'Financial'), ('skew', 'SKEW')]
methods = [('degree_preserved', 'Profile-based (PP)'), ('frequency', 'Frequency'),
           ('serial_voptimal', 'Serial V-optimal'), ('end_biased', 'End-biased'),
           ('compressed', 'Compressed'), ('maxdiff', 'MaxDiff'),
           ('factorjoin_greedy', 'FactorJoin-inspired greedy'),
           ('characteristic_sets', 'Characteristic sets'), ('sumrdf_typed', 'SumRDF typed'),
           ('mhist_profile', 'MHIST-2 adaptation'), ('stholes_profile', 'STHoles adaptation')]
fields = ['q_gmean', 'q_median', 'q_p95', 'q_p99']
values = np.array([[lookup[ds, method][field] for ds, _ in datasets for field in fields]
                   for method, _ in methods])
assert values.shape == (11, 16) and np.isfinite(values).all() and (values >= 1).all()
# Same green/white/red palette as the speed-up heatmaps, oriented so green
# indicates better results: low q-error is better, whereas high speed-up is better.
cmap = colors.LinearSegmentedColormap.from_list('qerror', ['#16723d', '#ffffff', '#b2182b'])
excess = values - 1
assert (excess > 0).all(), 'Exact q-error 1 needs an explicit zero-color convention.'
norm = colors.LogNorm(vmin=.001, vmax=100000)
fig, ax = plt.subplots(figsize=(36, 11))
fig.subplots_adjust(left=.205, right=.955, bottom=.04, top=.79)
im = ax.imshow(excess, aspect='auto', cmap=cmap, norm=norm, interpolation='nearest')
ax.set_xticks(range(16), ['GM', 'Median', 'P95', 'P99'] * 4, fontsize=31)
ax.xaxis.tick_top()
ax.tick_params(axis='x', pad=15)
ax.set_yticks(range(len(methods)), [label for _, label in methods], fontsize=34)
ax.tick_params(axis='y', pad=16)
ax.get_yticklabels()[0].set_fontweight('bold')
ax.tick_params(axis='both', which='both', length=0)
ax.set_xticks(np.arange(-.5, 16, 1), minor=True)
ax.set_yticks(np.arange(-.5, len(methods), 1), minor=True)
ax.grid(which='minor', color='white', linewidth=2.3)
for spine in ax.spines.values():
    spine.set_visible(False)
for group, (ds, title) in enumerate(datasets):
    left = group * 4 - .5
    ax.text(group * 4 + 1.5, 1.16, title, transform=ax.get_xaxis_transform(),
            ha='center', va='bottom', fontsize=35, fontweight='bold', clip_on=False)
    ax.plot([left + .04, left + 3.96], [1.12, 1.12], transform=ax.get_xaxis_transform(),
            color='#20252b', lw=2, clip_on=False)
for boundary in [3.5, 7.5, 11.5]:
    ax.plot([boundary, boundary], [0, 1.215], transform=ax.get_xaxis_transform(),
            color='#20252b', lw=3.5, clip_on=False, zorder=6)
for i in range(values.shape[0]):
    for j in range(values.shape[1]):
        value = values[i, j]
        rgba = cmap(norm(value - 1))
        luma = .2126 * rgba[0] + .7152 * rgba[1] + .0722 * rgba[2]
        label = f'{value:.2f}'
        ax.text(j, i, label, ha='center', va='center', fontsize=30,
                fontweight='bold', color='white' if luma < .48 else '#111827')
cb = fig.colorbar(im, ax=ax, fraction=.018, pad=.015)
ticks = [.001, .01, .1, 1, 10, 100, 1000, 10000, 100000]
cb.set_ticks(ticks, labels=[f'{v:g}' if v < 1 else f'{v:,}' for v in ticks])
cb.minorticks_off()
cb.ax.tick_params(labelsize=29)
cb.set_label('Q-error − 1 (log scale; cells show q-error)', fontsize=33, labelpad=18)
cb.outline.set_visible(False)
for ext in ['png', 'pdf', 'svg']:
    fig.savefig(a.output / f'partition_qerrors_all_datasets.{ext}', dpi=180,
                facecolor='white', bbox_inches='tight', pad_inches=.16)
plt.close(fig)
