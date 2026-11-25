from pathlib import Path
import json,html,csv,statistics as st
R=Path(__file__).resolve().parent
s=json.loads((R/'results.json').read_text());fj=json.loads((R/'factorjoin_results.json').read_text())
fp={r['query']:r for r in fj['rows']}
cfg=s['configs'][-1]; rows=cfg['rows']
for r in rows:
 p=fp[r['query']]['estimate'];L=r['lower'];U=r['upper'];z=r['truth']
 r['metrics']['factorjoin']={'estimate':p,'empirical_50pct':p is not None and abs(p-z)<=.5*z,'certified_50pct':p is not None and L>0 and .5*U<=p<=1.5*L}
common=[r for r in rows if all(m in r['metrics'] for m in ['bayescard','deepdb','flat','neurocard'])]
names={'block':'Block estimator (fresh)','factorjoin':'FactorJoin (fresh, greedy/200)','duckdb_fresh':'DuckDB (fresh)','bayescard':'BayesCard (archived)','deepdb':'DeepDB (archived)','flat':'FLAT (archived)','neurocard':'NeuroCard (archived)'}
summary={'common_queries':len(common),'comparison':[],'partitions':[],'factorjoin_training_seconds':fj['training_seconds'],'factorjoin_model_bytes':fj['model_bytes'],'factorjoin_failures':sum(r['estimate'] is None for r in fj['rows'])}
for m,name in names.items():
 valid=[r for r in common if r['metrics'][m]['estimate'] is not None]
 q=[max(max(1,r['metrics'][m]['estimate'])/r['truth'],r['truth']/max(1,r['metrics'][m]['estimate'])) for r in valid]
 summary['comparison'].append(dict(method=name,available=len(valid),observed_50pct=sum(r['metrics'][m]['empirical_50pct'] for r in valid),certified_50pct=sum(r['metrics'][m]['certified_50pct'] for r in valid),median_qerror=st.median(q) if q else None))
for c in s['configs']:
 rr=c['rows'];summary['partitions'].append(dict(K=c['K'],head=c['head'],certified=sum(r['metrics']['block']['certified_50pct'] for r in rr),work={e:st.mean(r['replay']['clipped_'+e]['fraction'] for r in rr) for e in ['0.1','0.5','1.0']}))
for r in rows:
 for m,v in r['metrics'].items():
  assert not v['certified_50pct'] or v['empirical_50pct'],(r['query'],m)
(R/'summary.json').write_text(json.dumps(summary,indent=2))
with (R/'common_per_query.csv').open('w') as f:
 w=csv.writer(f);w.writerow(['query','truth','method','estimate','observed_50pct','certified_50pct_using_our_interval','lower','upper'])
 for r in common:
  for m in names:
   v=r['metrics'][m];w.writerow([r['query'],r['truth'],m,v['estimate'],v['empirical_50pct'],v['certified_50pct'],r['lower'],r['upper']])
def table(head,rr):return '<table><tr>'+''.join('<th>'+html.escape(str(x))+'</th>' for x in head)+'</tr>'+''.join('<tr>'+''.join('<td>'+html.escape(str(x))+'</td>' for x in r)+'</tr>' for r in rr)+'</table>'
body='''<h1>Cardinality estimation at 50% relative error</h1>
<p>Fresh fixed-partition certificate experiment and upstream FactorJoin reproduction.</p>
<p><b>Criterion:</b> |p−Z|/Z ≤ 0.5, or 0.5Z ≤ p ≤ 1.5Z. This is not factor-two accuracy. For a fixed prediction p and a valid positive interval [L,U], the certificate requires 0.5U ≤ p ≤ 1.5L. True cardinalities are used for evaluation and implementation checks, not certificate decisions.</p>
<h2>Results on the matched workload</h2><p>All methods use the same 67 unique positive-count STATS single-key stars that have predictions from all four archived baselines. “Certified” always means certified using <b>our additional exact-factor block interval</b>, not the external estimator's own guarantee. Its construction costs must be charged separately.</p>'''
body+=table(['Estimator','Available /67','Observed within 50%','Certified within 50%','Median q-error'],[[r['method'],r['available'],r['observed_50pct'],r['certified_50pct'],f"{r['median_qerror']:.2f}" if r['median_qerror'] is not None else 'n/a'] for r in summary['comparison']])
body+='''<h2>Certificate refinement: all 89 stars</h2><p>Degree partitions retain heavy singleton classes and split the remaining degree-ranked domain into balanced groups. The table uses the original point prediction, without recentering. Refinement reveals exact block contributions in decreasing certificate/error-work ratio order. The percentage is selected nonzero filtered factor entries divided by all filtered factor entries.</p>'''
body+=table(['Class cap','Heavy singletons','Initially certified /89','Mean work at 10%','Mean work at 50%','Mean work at 100%'],[[r['K'],r['head'],r['certified']]+[f"{100*r['work'][e]:.2f}%" for e in ['0.1','0.5','1.0']] for r in summary['partitions']])
body+='''<p>These are offline replay work fractions, not measured speedups or avoided physical reads: this driver extracts every exact conditional-count factor first. It excludes that preparation and certificate-construction work from the refinement fraction. The minimum telescoping certificate is computed by subset dynamic programming over atom orders; block intervals are clipped at zero before summation. All recorded intervals and replay states are checked against exact truth with floating-point tolerance.</p>
<h2>FactorJoin experiment</h2><p>Upstream code: <a href="https://github.com/wuziniu/FactorJoin">wuziniu/FactorJoin</a>, commit b1ba71475c5e505dc2ca80681a529a539f2eda9f. Fresh training uses greedy binning, 200 bins, two-dimensional distributions, seed 0, and default maximum-frequency statistics. Dates are converted to seconds since 2010-07-19 in a separate data copy. SQL and true cardinalities are the same as the existing benchmark. This is actual FactorJoin model inference, not the MFV formula-only proxy from the earlier comparison.</p>'''
body+=f"<p>Recorded training duration: {fj['training_seconds']:.2f} seconds; serialized model: {fj['model_bytes']:,} bytes. Inference attempted on {len(fj['rows'])} queries; failures: {summary['factorjoin_failures']}. Raw per-query timings and failures are retained. One seed/configuration is tested; no matched-budget or comprehensive tuning claim is made.</p>"
body+='''<h2>Scope and limitations</h2><p>Our certificates cover 89 unique single-key stars from the 146-query workload, not the remaining multi-key queries. The later learned-partition artifacts are unavailable in this workspace; these are fixed degree partitions, not reruns of those learned partitions. BayesCard, DeepDB, FLAT and NeuroCard predictions are archived and rematched by normalized SQL signature, not newly trained or timed. DuckDB and our factors are freshly computed. FactorJoin uses a learned synopsis whereas our certificate driver accesses full exact factors; the table is an accuracy comparison, not evidence of superior online efficiency. Zero-result behavior is not assessed. Q-error floors predictions at one; relative error uses unfloored predictions.</p>
<p>The package includes experiment scripts, raw results, source snapshots for our driver, environment versions, and input hashes. Original dataset CSVs and the upstream git checkout are not duplicated.</p>'''
(R/'report.html').write_text('<!doctype html><html><meta charset="utf-8"><title>50% cardinality certification</title><style>body{max-width:1100px;margin:40px auto;font:17px/1.55 system-ui;color:#223247;padding:20px}table{border-collapse:collapse;width:100%;font-size:14px}th,td{padding:10px;text-align:left;border-bottom:1px solid #ddd}th{background:#eef3f8}</style>'+body+'</html>')
print(json.dumps(summary,indent=2))
