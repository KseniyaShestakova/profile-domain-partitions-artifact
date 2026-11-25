"""Move the reduced IMDb panels to an appendix without changing measurements."""
from pathlib import Path
import re, shutil, json
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'output/pdf/profile_partitions_clean_source'
def apply():
 main=(OUT/'main.tex').read_text()
 if r'\input{imdb_pilot_appendix.tex}' in main: return
 back=OUT/'before_imdb_appendix_20261125'
 if not back.exists():
  back.mkdir()
  for p in OUT.iterdir():
   if p.is_file() and p.suffix in ('.tex','.json','.md'): shutil.copy2(p,back/p.name)
  shutil.copy2(OUT.parent/'profile_partitions_clean.pdf',back/'paper.pdf')
 def write(n,t): (OUT/n).write_text(t)
 def table(cap,label,cols,hdr,rows):
  return '\n'.join([r'\begin{table*}[!ht]\centering\small',r'\caption{'+cap+r'}\label{'+label+'}',r'\fitwidth{\textwidth}{\begin{tabular}{'+cols+r'}\toprule',hdr,*rows,r'\bottomrule\end{tabular}}\end{table*}'])+'\n'
 app=[r'\section{Reduced-Scale IMDb Diagnostic}\label{app:imdb-pilot}',r'We retain IMDb 1\% as a reduced-scale diagnostic rather than an independent benchmark dataset. It uses a deterministic movie-key subset, retaining the corresponding rows in all six projected tables. The same 70 JOB-light queries are evaluated with cardinalities recomputed on this subset; 1\% denotes the snapshot rather than an exact row-count ratio. All measurements below are unchanged. Full-scale IMDb results appear in the main evaluation.']
 data=next(l for l in main.splitlines() if l.startswith(r'IMDb 1\% &'))
 main=main.replace(data+'\n','')
 app.append(table('Reduced-scale IMDb projection; payload follows Table~\\ref{tab:data}.','tab:imdb-pilot-data','lrrrrl',r'Dataset & Tables & Rows & Payload (MiB) & Queries & Predicate operators \\\midrule',[data]))
 text=(OUT/'prep_tables.tex').read_text(); kept=[]; moved=[]
 for line in text.splitlines():
  cells=line.removesuffix(r' \\').split(' & ')
  if line.startswith(' & Prep.'):
   line=r' & Prep. & MiB & Prep. & MiB & Prep. & MiB \\\midrule'
  elif len(cells)==9 and cells[0]!='Method':
   moved.append(' & '.join([cells[0],*cells[3:5]])+r' \\')
   line=' & '.join(cells[:3]+cells[5:])+r' \\'
  kept.append(line.replace('{lrrrrrrrr}','{lrrrrrr}').replace(r' & \multicolumn{2}{c}{IMDb 1\%}',''))
 write('prep_tables.tex','\n'.join(kept)+'\n')
 app.append(table('IMDb 1\\% preprocessing and state, with the conventions of Table~\\ref{tab:prep}.','tab:imdb-pilot-prep','lrr',r'Method & Prep. (s) & State (MiB) \\\midrule',moved))
 text=(OUT/'accuracy_tables.tex').read_text(); groups={}
 for ds in ['stats','imdb_1pct','imdb_full','financial']:
  groups[ds]=[]
  for line in text.split(r'\label{tab:accuracy-'+ds+'}',1)[1].splitlines():
   if line.startswith((r'\midrule',r'\bottomrule')): break
   if ' & ' in line: groups[ds].append(line)
 cap=re.search(r'\\caption\{(.*?)\}\\label',text).group(1)
 hdr=r' & \multicolumn{2}{c}{CE (ms)} & \multicolumn{3}{c}{q-error}\\'+'\n'+r'Method & Mean & Median & P50 & P95 & P99\\\midrule'
 rows=[]
 for ds,label in [('stats','STATS-CEB'),('imdb_full','Full IMDb'),('financial','Financial')]:
  if rows: rows.append(r'\midrule')
  rows.extend([r'\multicolumn{6}{l}{\textbf{'+label+r'}}\\*',r'\midrule',r'\label{tab:accuracy-'+ds+'}',*groups[ds]])
 write('accuracy_tables.tex',table(cap,'tab:accuracy','lrrrrr',hdr,rows).replace('[!ht]','[p]'))
 app.append(table('IMDb 1\\% full-query CE and q-error, with the conventions of Table~\\ref{tab:accuracy}.','tab:imdb-pilot-accuracy','lrrrrr',hdr,[r'\label{tab:accuracy-imdb_1pct}',*groups['imdb_1pct']]))
 app.append(r'\clearpage')
 for name,label,cap in [
  ('cc_partition_accuracy_tables.tex','tab:imdb-pilot-partition-accuracy','IMDb 1\\% partition comparison; conventions follow Table~\\ref{tab:cc-partition-accuracy}.'),
  ('cc_partition_cost_tables.tex','tab:imdb-pilot-partition-cost','IMDb 1\\% construction and state; conventions follow Table~\\ref{tab:cc-partition-cost}.'),
  ('filtered_frequency_tables.tex','tab:imdb-pilot-frequency','IMDb 1\\% filtered frequency strategies, averaged over ten runs using the protocol of Table~\\ref{tab:filtered-frequency}.')]:
  text=(OUT/name).read_text()
  start=text.rfind(r'\multicolumn',0,text.index(r'\textbf{IMDb 1\%'))
  end=text.rfind(r'\multicolumn',0,text.index(r'\textbf{Full IMDb'))
  panel=text[start:end]
  assert 'IMDb 1' in panel and 'Full IMDb' not in panel
  write(name,text[:start]+text[end:])
  tabstart=text.index(r'\begin{tabular}')
  hdrend=text.rfind(r'\multicolumn',0,text.index(r'\textbf{STATS-CEB'))
  prefix=text[tabstart:hdrend]
  cols=re.search(r'\\begin\{tabular\}\{([^}]+)\}',prefix).group(1)
  header=prefix.split(r'\toprule',1)[1].strip()
  app.append(table(cap,label,cols,header,panel.removesuffix('\\midrule\n').splitlines()))
 discussion=next(l for l in main.splitlines() if l.startswith(r'On IMDb 1\%,'))
 app.append(discussion.split(' STATS-CEB remains mixed,',1)[0]+' These averages illustrate that increasing the sample budget does not guarantee improved realized mean or tail q-error; summary coverage and rare-filter behavior also matter.')
 main=main.replace(discussion,'STATS-CEB remains mixed, while Financial shows small accuracy differences. Thus the 10-run averages support workload-dependent benefits: summary coverage and rare-filter behavior matter alongside occupied space.')
 for a,b in {
 'four real-data configurations':'three real-data configurations',
 r'IMDb uses six projected JOB-light tables at the retained 1\% snapshot and full scale~\cite{leis}; 1\% is the snapshot designation rather than an exact count ratio.':r'IMDb uses six projected JOB-light tables at full scale~\cite{leis}.',
 r'IMDb 1\% 70/70 CE and 70/70 E2E; ':'',
 'seven-workload':'six-workload','All seven datasets':'All six reported datasets',
 'all 618 queries':'all 548 reported queries','all 618 query instances':'all 548 reported query instances','618/618':'548/548',
 'fresh seven-dataset measurement cohort':'fresh measurement cohort covering the six reported datasets',
 'other six TKHist datasets':'other five reported TKHist datasets',
 'four real-data workloads (44 runs, 4,312 estimates)':'three real-data workloads (33 runs, 3,542 estimates)',
 'each of 12 configurations: 120 measured synopses and 11,760 full-query estimates':'each of nine configurations: 90 measured synopses and 9,660 full-query estimates'
 }.items(): main=main.replace(a,b)
 main=main.replace('% TPC_APPENDIX_TABLES_START',r'\clearpage'+'\n'+r'\onecolumn'+'\n'+r'\input{imdb_pilot_appendix.tex}'+'\n'+r'\clearpage'+'\n'+r'\twocolumn'+'\n\n% TPC_APPENDIX_TABLES_START')
 write('main.tex',main); write('imdb_pilot_appendix.tex','\n\n'.join(app)+'\n')
 write('imdb_appendix_policy.json',json.dumps({'dataset':'imdb_1pct','location':'appendix only','raw_results_changed':False,'backup':str(back)},indent=2)+'\n')
 with (OUT/'README.md').open('a') as f:
  f.write('\n## Reduced-scale IMDb appendix\n\nThe main evaluation now reports three real datasets. All five main-body IMDb 1% table portions and their discussion are preserved in `imdb_pilot_appendix.tex`; existing appendix results are unchanged. Main counts exclude this configuration. Raw evidence is unchanged. After earlier regeneration, run `full_scale_benchmark/move_imdb_pilot_to_appendix.py` last, then rebuild with `tectonic --keep-logs --keep-intermediates main.tex`. Backups: `before_imdb_appendix_20261125/`.\n')
if __name__=='__main__': apply()
