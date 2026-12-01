"""Grouped plan-agreement percentages from archived EC2 results."""
import argparse
import json
import os
import tempfile
from pathlib import Path
os.environ.setdefault('MPLCONFIGDIR', str(Path(tempfile.gettempdir()) / 'ce-tradeoff-matplotlib'))
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.ticker import PercentFormatter
from matplotlib.patches import Patch
import numpy as np

HERE = Path(__file__).resolve().parent
p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--data', type=Path, default=HERE / 'server_results.json')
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
plt.rcParams.update({'font.family': 'Linux Libertine', 'font.size': 32,
                     'pdf.fonttype': 42, 'svg.fonttype': 'none'})
data = json.loads(a.data.read_text())
rows = {(r['dataset'], r['method']): r for r in data['all_query_rows']}
changed = {(r['dataset'], r['method']): r for r in data['changed_plan_rows']}
datasets = [('stats', 'STATS-CEB', '#0072B2'), ('imdb_full', 'IMDb-JOB-light', '#E69F00'),
            ('financial', 'Financial', '#009E73'), ('skew', 'SKEW', '#CC79A7')]
methods = [('conditional', 'PP'), ('factorjoin', 'FactorJoin\n200-bin'),
           ('factorjoin_stats100', 'FactorJoin\n100-bin greedy'),
           ('factorjoin_job_sampling', 'FactorJoin\nsampling'), ('tkhist', 'TkHist'),
           ('bayescard', 'BayesCard'), ('duckdb', 'Native\nDuckDB'),
           ('postgres19', 'PostgreSQL\n19'),
           ('deepdb', 'DeepDB\nRDC'), ('deepdb_relationship', 'DeepDB\nrelationship'),
           ('price', 'PRICE'), ('wanderjoin', 'WanderJoin\n(10 ms)'),
           ('lpbound', 'LpBound'), ('oracle', 'TrueCard')]
records = []
for target in ['cc', 'truecard']:
    displayed_methods = [(method, label) for method, label in methods
                         if method != ('conditional' if target == 'cc' else 'oracle')]
    fig, ax = plt.subplots(figsize=(26, 12))
    fig.subplots_adjust(left=.12, right=.995, bottom=.42, top=.97)
    width = .19
    evaluated_by_method = {}
    for method, _ in displayed_methods:
        evaluated_by_method[method] = [index for index, (dataset, _, _) in enumerate(datasets)
                                      if (dataset, 'deepdb_python' if dataset == 'imdb_full'
                                          and method == 'deepdb' else method) in rows]
    # Keep a constant gap between groups rather than reserving four bar slots
    # for methods evaluated on only one dataset.
    group_widths = [len(evaluated_by_method[method]) * width for method, _ in displayed_methods]
    x = np.zeros(len(displayed_methods))
    for index in range(1, len(x)):
        x[index] = x[index - 1] + max(1.0, (group_widths[index - 1] + group_widths[index]) / 2 + .34)
    for di, (ds, title, color) in enumerate(datasets):
        values = []
        positions = []
        for mi, (method, label) in enumerate(displayed_methods):
            actual = 'deepdb_python' if ds == 'imdb_full' and method == 'deepdb' else method
            row = rows.get((ds, actual))
            if row is None:
                continue
            evaluated = evaluated_by_method[method]
            positions.append(x[mi] + (evaluated.index(di) - (len(evaluated) - 1) / 2) * width)
            if target == 'truecard':
                count, denominator = row['oracle_plan_matches'], row['oracle_plan_pairs']
            elif method == 'conditional':
                count = denominator = row['coverage']
            else:
                comparison = changed[ds, actual]
                denominator = comparison['available_pairs']
                count = denominator - comparison['changed_queries']
            value = 100 * count / denominator
            assert 0 <= count <= denominator
            values.append(value)
            records.append(dict(target=target, dataset=ds, method=method,
                                matches=count, evaluated_queries=denominator, percent=value))
        bars = ax.bar(positions, values, width=width, color=color,
                      edgecolor='white', linewidth=.5, label=title, zorder=3)
        # Vertical labels remain legible when four tall bars are adjacent.
        ax.bar_label(bars, labels=[f'{value:.1f}%' for value in values],
                     padding=6, fontsize=36, rotation=90, color='#222222')
    ax.set_ylim(0, 130)
    ax.set_xlim(x[0] - group_widths[0] / 2 - .22,
                x[-1] + group_widths[-1] / 2 + .22)
    ax.set_yticks(np.arange(0, 101, 20))
    ax.yaxis.set_major_formatter(PercentFormatter(100, decimals=0))
    ax.set_ylabel('Queries matching\n' + ('PP' if target == 'cc' else 'TrueCard'), fontsize=54)
    ax.set_xticks(x, [label for _, label in displayed_methods], rotation=90, ha='center', fontsize=48)
    ax.tick_params(axis='y', labelsize=52)
    ax.grid(axis='y', color='#dddddd', linewidth=.8, zorder=0)
    ax.spines[['top', 'right']].set_visible(False)
    for ext in ['pdf', 'svg', 'png']:
        fig.savefig(a.output / f'plan_agreement_with_{target}.{ext}', dpi=200,
                    bbox_inches='tight', pad_inches=.2)
    plt.close(fig)
legend_fig = plt.figure(figsize=(26, 1.5))
legend_fig.legend(handles=[Patch(facecolor=color, label=title) for _, title, color in datasets],
                  loc='center', ncol=4, frameon=False, fontsize=58,
                  handlelength=1.1, handletextpad=.5, columnspacing=1.1)
for ext in ['pdf', 'svg', 'png']:
    legend_fig.savefig(a.output / f'plan_agreement_shared_legend.{ext}', dpi=200)
plt.close(legend_fig)
(a.output / 'plan_agreement_percentages.json').write_text(json.dumps(records, indent=2) + '\n')
