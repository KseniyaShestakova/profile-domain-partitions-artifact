"""Publish the saved, storage-only compaction audit; never rerun benchmarks."""
import json
from repro_paths import ROOT, location, configure
configure()

def main():
    source=location('mapping_compaction');results=json.loads(source.read_text())
    names={'stats':'STATS-CEB','imdb_1pct':r'IMDb 1\%','imdb_full':'Full IMDb / JOB-light','financial':'Financial','tpch_0.01':'TPC-H SF 0.01','tpch_0.1':'TPC-H SF 0.1','tpcds':'TPC-DS SF 1'}
    lines=[r'\clearpage',r'\subsection{Equal-Representation Synopsis Storage}',r'\label{sec:compact-storage}',
        r'All three variants now retain only sampled-key assignments and use the same packed serializer. The state size includes both the sample/partition file and the counts sidecar (including an empty sidecar header for sampling-only states). No partitions were refitted, no rows resampled, and no conditional summaries reselected. Full-domain distinct-key block sizes are preserved.',
        r'\begin{table}[ht]\centering\small',r'\caption{Serialized synopsis sizes before and after equalizing representation, in MiB. Old values are those previously reported; compact values replace them in the main five-metric tables.}',r'\label{tab:compact-storage}',r'\begin{tabular}{lrrrrrr}\toprule',
        r' & \multicolumn{3}{c}{Previously reported} & \multicolumn{3}{c}{Common compact representation} \\',
        r'Dataset & Block & WA & CC & Block & WA & CC \\\midrule']
    report=['# Common mapping compaction, 2026-11-17','','Sizes include the packed synopsis and counts sidecar; no benchmark timing was rerun. Historical CC allocation caps remain unchanged.','','| Dataset | Old Block MiB | Old WA MiB | Old CC MiB | Compact Block MiB | Compact WA MiB | Compact CC MiB |','|---|---:|---:|---:|---:|---:|---:|']
    for ds,rows in results.items():
        values=[rows[m][k]/2**20 for k in ('previous_reported_bytes','after_bytes') for m in ('block','workload_block','conditional')]
        lines.append(names[ds]+' & '+' & '.join(f'{v:.3f}' for v in values)+r' \\')
        report.append('| '+names[ds].replace('\\%','%')+' | '+' | '.join(f'{v:.3f}' for v in values)+' |')
    lines += [r'\bottomrule\end{tabular}\end{table}',r'CC exceeds compact Block on all seven datasets. Full IMDb has the largest difference: the sample-only map shrinks substantially, whereas the retained joint count dictionaries still consume space. Its CC size also decreases slightly because the earlier text deployment is now packed. The six newer CC states already used packed serialization.',
        r'The historical cap remains the old Block size, not the new compact Block size. Therefore these are fixed-state storage comparisons, not accuracy comparisons after retuning CC to a smaller memory cap. All samples, weights, populations, validity masks, sampled-key assignments, full block sizes, and logical count-summary fields are verified across serialization.',
        r'All 618 full-workload queries were checked for each of the three variants (1,854 checks), together with 13,956 distinct connected-subquery checks across the dataset/variant pairs. Before/after estimates were bit-identical. Historical accuracy, coverage, inference latency, E2E times and speed-ups are retained. Preprocessing columns retain measured construction times and exclude this offline conversion.',
        r'\begin{table}[ht]\centering\small',r'\caption{One observed mapping-compaction pass, milliseconds. These are conversion costs on saved states, excluding loading, serialization and verification; they are not repeated preprocessing benchmarks.}',r'\begin{tabular}{lrrr}\toprule Dataset & Block & WA & CC \\\midrule']
    for ds,rows in results.items():lines.append(names[ds]+' & '+' & '.join(f"{rows[m]['compaction_seconds']*1000:.3f}" for m in ('block','workload_block','conditional'))+r' \\')
    lines += [r'\bottomrule\end{tabular}\end{table}']
    lines = [line + r'\par' if line.startswith(('All three variants', 'CC exceeds', 'The historical cap', 'All 618')) else line for line in lines]
    (location('paper_output')/'block_point_mapping_compaction.tex').write_text('\n'.join(lines)+'\n')
    report += ['','Validation: 1,854 full-query checks; 13,956 distinct connected-subquery checks; estimates bit-identical. Samples, populations, weights, masks, normalizers and logical count fields preserved.','', 'C++ conversion tool: `cardest_compact`; reusable API: `compact_sample_mappings`. Detailed byte counts, source hashes, conversion times and validation counts are in comparison.json and per-state evidence.json.']
    (source.parent/'REPORT.md').write_text('\n'.join(report)+'\n')
if __name__=='__main__':main()
