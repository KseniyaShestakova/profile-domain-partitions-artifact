"""Evaluate fixed, untuned diagnostic rules against original-query errors."""
from partition_metric_audit import *
from scipy.stats import spearmanr


def main():
    baseline=pd.read_csv(OUT/'spectral_refinements/query_certificates.csv')
    metrics=pd.concat([pd.read_csv(DEST/f'{name}_metrics.csv') for name in ['stats','imdb','financial']])
    data=baseline.merge(metrics,on=['dataset','query','K','method','atoms','variables'],validate='one_to_one')
    summaries=[];comparisons=[];mechanisms=[]
    for (dataset,K,method),s in data[(data.method!='frequency')&(data.atoms>=3)].groupby(['dataset','K','method']):
        s=s.set_index('query');f=data[(data.dataset==dataset)&(data.K==K)&(data.method=='frequency')].set_index('query').loc[s.index]
        tol=1e-8*np.maximum.reduce([np.ones(len(s)),s.truth.to_numpy(),s.estimate.to_numpy(),f.estimate.to_numpy()])
        for target in ['census_absolute','sample_absolute','census_qerror']:
            if target=='census_absolute':ys=s.absolute_error.to_numpy();yf=f.absolute_error.to_numpy();ytol=tol
            elif target=='sample_absolute':ys=np.abs(s.sample_estimate-s.truth).to_numpy();yf=np.abs(f.sample_estimate-f.truth).to_numpy();ytol=tol
            else:
                def qe(g):
                    t=np.maximum(1,g.truth.to_numpy());e=np.maximum(1,g.estimate.to_numpy())
                    return np.maximum(t/e,e/t)
                ys=qe(s);yf=qe(f);ytol=np.full(len(s),1e-8)
            valid=np.abs(ys-yf)>ytol;actual=ys<yf;y=np.log((ys+ytol)/(yf+ytol))
            for metric in ['second_order_score','second_order_absolute','bound_variance','bound_boundary','bound_refined']:
                a=s[metric].to_numpy();b=f[metric].to_numpy();mtol=1e-8*np.maximum.reduce([np.ones(len(s)),a,b])
                resolved=valid&(np.abs(a-b)>mtol);pred=a<b;x=np.log((a+tol)/(b+tol))
                nr=int(resolved.sum());correct=int((pred[resolved]==actual[resolved]).sum())
                tp=int((resolved&pred&actual).sum());tn=int((resolved&~pred&~actual).sum())
                ap=int((resolved&actual).sum());an=int((resolved&~actual).sum())
                ba=(tp/ap+tn/an)/2 if ap and an else None
                summaries.append(dict(dataset=dataset,K=int(K),method=method,target=target,metric=metric,
                    original_queries=len(s),true_nonties=int(valid.sum()),resolved=nr,correct=correct,
                    agreement=correct/nr if nr else None,balanced_accuracy=ba,
                    actual_spectral_wins=int(actual[valid].sum()),predicted_spectral_wins=int(pred[resolved].sum()),
                    true_positive=tp,true_negative=tn,spectral_win_precision=tp/int(pred[resolved].sum()) if pred[resolved].any() else None,
                    always_spectral_accuracy=float(actual[valid].mean()),
                    spearman_log_ratios=float(spearmanr(x[valid],y[valid]).statistic)))
                if target=='census_absolute':
                    for j,q in enumerate(s.index):
                        comparisons.append(dict(dataset=dataset,K=int(K),method=method,query=int(q),atoms=int(s.loc[q,'atoms']),variables=int(s.loc[q,'variables']),
                            metric=metric,score_spectral=float(a[j]),score_frequency=float(b[j]),
                            error_spectral=float(ys[j]),error_frequency=float(yf[j]),
                            actual_win=bool(actual[j]),predicted_win=bool(pred[j]),resolved=bool(resolved[j]),
                            signed_correction_spectral=float(s.loc[q,'second_order_signed']),signed_correction_frequency=float(f.loc[q,'second_order_signed'])))
    for (dataset,K,method),g in data[data.atoms>=3].groupby(['dataset','K','method']):
        error=(g.truth-g.estimate).to_numpy();c=g.second_order_signed.to_numpy()
        active=np.abs(error)>1e-8*np.maximum.reduce([np.ones(len(g)),g.truth.to_numpy(),g.estimate.to_numpy()])
        mechanisms.append(dict(dataset=dataset,K=int(K),method=method,nonzero_errors=int(active.sum()),
            median_score_over_actual_error=float(np.median(np.abs(c[active])/np.abs(error[active]))),
            median_higher_order_remainder_over_error=float(np.median(np.abs(error[active]-c[active])/np.abs(error[active]))),
            correction_sign_agreement=float(np.mean(np.sign(c[active])==np.sign(error[active])))))
    pd.DataFrame(summaries).to_csv(DEST/'evaluation.csv',index=False)
    pd.DataFrame(comparisons).to_csv(DEST/'comparisons.csv',index=False)
    pd.DataFrame(mechanisms).to_csv(DEST/'expansion_diagnostics.csv',index=False)
    data.to_csv(DEST/'query_metrics.csv',index=False)
    method=dict(metric='Absolute signed second-order term of the block-centered product expansion',
        definition='M2(pi)=abs(sum_b N_b sum_{i<j} Cov_b(f_i,f_j) prod_{k not in {i,j}} mu_k)',
        inputs='Exact local filtered counts, saved partitions, pair moments only; no full query cardinality in metric computation',
        prediction='Predict spectral wins iff M2(spectral)<M2(frequency); no fitted threshold',
        alternatives='Absolute sum of pair terms and earlier variance, boundary, refined certificates are reported for comparison',
        population='Original queries with >=3 atoms; exclude two-atom queries because metric then equals exact error',
        validation='Both block budgets and both spectral variants; retrospective exploratory analysis, no independent held-out workload claim',
        ties='Exclude actual ties at 1e-8 times maximum of one, truth, and the two census estimates. Abstain on score ties at 1e-8 times maximum of one and both scores.',
        correlation='Spearman correlation between log spectral/frequency score and error ratios; add the numerical count tolerance to avoid zero divisions',
        limit='Not a certificate: three-way and higher interactions may dominate or cancel pair terms',
        costs='Offline diagnostic using exact filtered counts and lower-order products, not available from deployed block-total synopsis alone')
    (DEST/'methodology.json').write_text(json.dumps(method,indent=2))
    print('Wrote evaluations',len(summaries),'comparison records',len(comparisons))


if __name__=='__main__':main()
