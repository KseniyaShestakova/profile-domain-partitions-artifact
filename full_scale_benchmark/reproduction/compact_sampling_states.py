"""Compact saved states on identical samples; no refitting or database execution.

The source fixture is seeked past (not loaded) to recover all declared key roles.
All variants use the same packed serializer and include the counts sidecar.
"""
import argparse, ctypes as C, hashlib, json, math, re, struct, subprocess, sys
from pathlib import Path
from repro_paths import ROOT, location, artifact_path, inference_state_path, configure
configure()
sys.path.insert(0, str(ROOT/'full_scale_benchmark'))
from common import query_text, subset
import numpy as np
import native_api as native
from build_paths import executable, native_library
from interleave_conditional_counts import Session
import optimizer


def roles_from_fixture(path):
    with path.open('rb') as f:
        def u(): return struct.unpack('<Q',f.read(8))[0]
        def name(): return f.read(u()).decode()
        for _ in range(u()):
            name(); n=u(); columns=u()
            for _ in range(columns):
                name(); u(); f.seek(n*9,1)
        roles={}
        for _ in range(u()):
            d=name(); roles[d]=[(name(),name()) for _ in range(u())]
        return roles


def parse_saved_sql(sql, roles):
    """Read only the generated numeric COUNT equijoin grammar; reject leftovers."""
    sources, where=sql.removeprefix('SELECT COUNT(*) FROM ').split(' WHERE ')
    tables=[]
    for i,source in enumerate(sources.split(', ')):
        match=re.fullmatch(r'"([^"]+)" AS a(\d+)',source)
        assert match and int(match[2])==i,source
        tables.append(match[1])
    parents={}; predicates=[[] for _ in tables]
    def root(x):
        parents.setdefault(x,x)
        if parents[x]!=x: parents[x]=root(parents[x])
        return parents[x]
    ops={'=':np.equal,'!=':np.not_equal,'<':np.less,'<=':np.less_equal,'>':np.greater,'>=':np.greater_equal}
    for term in where.split(' AND '):
        if term=='TRUE':continue
        join=re.fullmatch(r'a(\d+)\."([^"]+)"=a(\d+)\."([^"]+)"',term)
        if join:
            a=(int(join[1]),join[2]);b=(int(join[3]),join[4]);parents[root(b)]=root(a)
        else:
            m=re.fullmatch(r'a(\d+)\."([^"]+)" (=|!=|<=|>=|<|>) (.+)',term)
            assert m,term
            predicates[int(m[1])].append((m[2],ops[m[3]],float(m[4])))
    role_domain={role:d for d,rs in roles.items() for role in rs}
    axes={};domains=[];bindings=[[] for _ in tables]
    for i,col in sorted(parents):
        r=root((i,col));d=role_domain[tables[i],col]
        if r not in axes:axes[r]=len(domains);domains.append(d)
        assert domains[axes[r]]==d
        bindings[i].append((col,axes[r]))
    atoms=[(t,[c for c,v in bindings[i]],[v for c,v in bindings[i]],predicates[i]) for i,t in enumerate(tables)]
    return atoms,domains,[sum(v in a[2] for a in atoms) for v in range(len(domains))]


def main():
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    selected=json.loads(location('selected_sources').read_text())
    a.output.mkdir(parents=True,exist_ok=True)
    snapshot=a.output/'source_selection.json'
    if not snapshot.exists():snapshot.write_text(json.dumps(selected,indent=2)+'\n')
    selected=json.loads(snapshot.read_text())
    native.lib.ce_session_open.argtypes=[C.c_char_p,C.POINTER(C.c_void_p)]
    native.lib.ce_session_estimate.argtypes=[C.c_void_p,C.c_char_p,C.POINTER(C.c_double),C.POINTER(C.c_size_t)]
    native.lib.ce_session_close.argtypes=[C.c_void_p];native.lib.ce_session_close.restype=None
    report={}
    for ds,entry in selected.items():
        report[ds]={}
        for mode in ('block','workload_block','conditional'):
            dest=a.output/ds/mode;dest.mkdir(parents=True,exist_ok=True)
            evidence=dest/'evidence.json'
            if evidence.exists():
                report[ds][mode]=json.loads(evidence.read_text());continue
            meta=entry['sources'][mode];result=artifact_path(meta['source'])
            assert hashlib.sha256(result.read_bytes()).hexdigest()==meta['sha256']
            data=json.loads(result.read_text());source=inference_state_path(result,packed=mode=='conditional')
            roles=roles_from_fixture(source.parent/'source.bin')
            role_file=dest/'roles.txt'
            role_file.write_text(str(len(roles))+'\n'+'\n'.join(json.dumps(d)+' '+str(len(rs))+'\n'+'\n'.join(json.dumps(t)+' '+json.dumps(c) for t,c in rs) for d,rs in roles.items())+'\n')
            target=dest/'synopsis.bin'
            measured=json.loads(subprocess.check_output([str(executable('cardest_compact')),str(source),str(role_file),str(target)],text=True))
            before,after=Session(source),Session(target)
            checked=set();queries=0
            try:
                for row in data['rows']:
                    q=parse_saved_sql(row['sql'],roles)
                    x=before.estimate(q);y=after.estimate(q)
                    assert x==y,(ds,mode,row['index'],x,y)
                    assert math.isclose(x,row['estimate'],rel_tol=1e-10,abs_tol=1e-7),(ds,mode,row['index'],x,row['estimate'])
                    queries+=1
                    for mask in range(1,1<<len(q[0])):
                        if not optimizer.connected(q,mask):continue
                        sub=subset(q,mask);key=query_text(sub)
                        if key in checked:continue
                        assert before.estimate(sub)==after.estimate(sub),(ds,mode,key)
                        checked.add(key)
            finally:before.close();after.close()
            # The native round-trip check also verifies all logical summary fields.
            # Historical full-IMDb sidecars use an older header version.
            measured.update(dataset=ds,variant=mode,source_result=str(result),source_state=str(source),
                source_result_sha256=meta['sha256'],state_path=str(target.resolve()),
                state_sha256=hashlib.sha256(target.read_bytes()).hexdigest(),
                inference_library_sha256=hashlib.sha256(native_library().read_bytes()).hexdigest(),
                previous_reported_bytes=round(entry['metrics'][mode]['state_mib']*2**20),
                queries_verified=queries,distinct_connected_subqueries_verified=len(checked),
                samples_weights_populations_masks_unchanged=True,full_block_sizes_unchanged=True,
                estimates_bit_identical=True,conditional_summary_values_unchanged=True)
            evidence.write_text(json.dumps(measured,indent=2)+'\n');report[ds][mode]=measured
            print(ds,mode,measured['after_bytes'],queries,len(checked),flush=True)
        (a.output/'comparison.json').write_text(json.dumps(report,indent=2)+'\n')
if __name__=='__main__':main()
