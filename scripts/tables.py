"""Generate current-paper LaTeX tables from selected EC2 summaries (stdlib only)."""
import argparse
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
DATA=ROOT/'full_scale_benchmark/figures/e2e_heatmaps'
DS=[('stats','STATS-CEB'),('imdb_full','IMDb-JOB-light'),('financial','Financial'),('skew','SKEW')]
METHODS=[('conditional','PP'),('factorjoin','FactorJoin 200-bin'),('factorjoin_stats100','FactorJoin 100-bin greedy'),('factorjoin_job_sampling','FactorJoin sampling'),('tkhist','TkHist'),('bayescard','BayesCard'),('duckdb','Native DuckDB'),('postgres19','PostgreSQL 19'),('deepdb','DeepDB RDC'),('deepdb_relationship','DeepDB relationship'),('price','PRICE'),('wanderjoin','WanderJoin (10 ms)'),('lpbound','LpBound')]
STRATEGIES=[('degree_preserved','Profile-based (PP)'),('frequency','Frequency + heavy keys'),('serial_voptimal','Serial V-optimal'),('end_biased','End-biased'),('compressed','Compressed'),('maxdiff','MaxDiff'),('factorjoin_greedy','FactorJoin-inspired greedy'),('characteristic_sets','Characteristic Sets'),('sumrdf_typed','SumRDF typed'),('mhist_profile','MHIST-2 profile'),('stholes_profile','STHoles profile')]
def load(p):return json.loads(p.read_text())
def key(ds,m):return (ds,'deepdb_python' if ds=='imdb_full' and m=='deepdb' else m)
def fmt(x):return '--' if x is None else f'{x:.4g}'
def write(out,name,caption,label,subcolumns,rows):
 n=len(subcolumns);spec='l|'+'|'.join(['r'*n]*4)
 lines=[r'\begin{table*}[t]',r'\centering\footnotesize',r'\setlength{\tabcolsep}{3pt}',r'\caption{'+caption+'}',r'\label{'+label+'}',r'\resizebox{\textwidth}{!}{%',r'\begin{tabular}{'+spec+'}',r'\toprule']
 lines.append(' & '+' & '.join(r'\multicolumn{'+str(n)+'}{c'+('|' if i<3 else '')+'}{'+ds+'}' for i,(_,ds) in enumerate(DS))+r' \\')
 lines.append('Method & '+' & '.join(subcolumns*4)+r' \\\midrule')
 lines += [label+' & '+' & '.join(values)+r' \\' for label,values in rows]
 lines += [r'\bottomrule',r'\end{tabular}}',r'\end{table*}']
 (out/name).write_text('\n'.join(lines)+'\n')
def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,default=ROOT/'output/paper_tables');a=p.parse_args();a.output.mkdir(parents=True,exist_ok=True)
 new=load(ROOT/'output/server/wanderjoin-final/wanderjoin_budgets-summary.json')['rows']
 resources={(r['dataset'],r['method']):r for r in load(ROOT/'output/server/ec2-validation/preprocessing-table-server-audit.json')['sources']}
 for r in new:
  if r['budget_ms']==10:resources[r['dataset'],'wanderjoin']=dict(preprocessing_seconds=r['preprocessing_seconds'],state_mib=r['state_mib'])
 rows=[]
 for method,label in METHODS:
  values=[]
  for ds,_ in DS:
   r=resources.get(key(ds,method));values+=['n/e']*2 if r is None else [fmt(r['preprocessing_seconds']),fmt(r['state_mib'])]
  rows.append((label,values))
 write(a.output,'preprocessing_table.tex','Preprocessing time and serialized inference-state size. --: unavailable; n/e: not evaluated. PostgreSQL reports ANALYZE only; PRICE excludes checkpoint pretraining. WanderJoin includes retained tables/indexes.','tab:prep',['Prep. (s)','State (MiB)'],rows)
 data=load(DATA/'server_results.json');allrows={(r['dataset'],r['method']):r for r in data['all_query_rows']};changed={(r['dataset'],r['method']):r for r in data['changed_plan_rows']}
 rows=[];agreement=[]
 for method,label in METHODS+[('oracle','TrueCard')]:
  values=[];plans=[]
  for ds,_ in DS:
   r=allrows.get(key(ds,method))
   if r is None:values+=['n/e']*4;plans+=['n/e']*2;continue
   for metric in ('e2e_ms','execution_ms'):
    values+=['n/a']*2 if r[metric] is None else [fmt(r[metric][s]) for s in ('mean','median')]
   c=changed.get(key(ds,method));match=r['coverage'] if method=='conditional' else (c['available_pairs']-c['changed_queries'])
   plans += [str(r['oracle_plan_matches']),str(match)]
  rows.append((label,values));agreement.append((label,plans))
 write(a.output,'runtime_comparison_table.tex','Mean and median times (ms), computed from per-query medians of three timed runs after warm-up. E2E includes CE/transport, planning and execution. Timed-out samples contribute 120 s. TrueCard has offline preparation and no comparable E2E time; its execution cohort is separate. IMDb FactorJoin sampling covers 69/70 queries.','tab:runtime-comparison',['E2E mean','E2E median','Exec. mean','Exec. median'],rows)
 write(a.output,'plan_agreement_table.tex','Numbers of physical plans matching TrueCard and PP; cardinality annotations ignored. n/e: not evaluated; available plan coverage is recorded in input JSON.','tab:plan-agreement',['TrueCard','PP'],agreement)
 part={(r['dataset'],r['strategy']):r for r in load(DATA/'partition_server_results.json')['rows']};rows=[]
 for method,label in STRATEGIES:
  values=[]
  for ds,_ in DS:
   r=part[ds,method];values += [fmt(r['preprocessing_s']),fmt(r['state_mib']),fmt(r['latency_mean_ms'])]
  rows.append((label,values))
 write(a.output,'partition_cost_latency_table.tex','Partition strategies: median preprocessing over three constructions, serialized state, and mean CE latency of per-query medians of seven calls after two warm-ups.','tab:partition-cost-latency',['Prep. (s)','State (MiB)','CE (ms)'],rows)
 ablation=load(ROOT/'output/server/ec2-validation/paper-tables-final-summary.json')['table6']
 lines=[r'\begin{table*}[t]\centering\footnotesize',r'\caption{Conditional summaries versus sampling, averaged over ten paired seeds. Quantiles are averages of per-seed quantiles.}',r'\label{tab:sampling-cc}',r'\setlength{\tabcolsep}{3pt}',r'\begin{tabular}{ll|rrr|rrrr}\toprule',r'Dataset & Configuration & Prep. (s) & State (MiB) & CE (ms) & Mean q & Median q & P95 q & P99 q \\\midrule']
 for ds,title in DS:
  for m,label in [('conditional','Conditional + fallback'),('block','Sampling (8,192 rows/table)'),('block_matched','Sampling (storage matched)')]:
   r=next(r for r in ablation if (r['dataset'],r['method'])==(ds,m));values=[fmt(r[k]) for k in ('build_seconds','state_mib','mean_ce_ms','q_mean','q_median','q_p95','q_p99')]
   lines.append((title if m=='conditional' else '')+' & '+label+' & '+' & '.join(values)+r' \\')
  lines.append(r'\midrule')
 lines[-1]=r'\bottomrule';lines += [r'\end{tabular}',r'\end{table*}'];(a.output/'conditional_sampling_table.tex').write_text('\n'.join(lines)+'\n')
 print(a.output)
if __name__=='__main__':main()
