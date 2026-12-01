"""Common left-deep DP optimizer; no ground truth used for plan selection."""
import time
import json
import math
import threading
from common import subset, sql


def connected(query, mask):
    atoms=query[0]
    members=[i for i in range(len(atoms)) if mask & (1<<i)]
    reached={members[0]}
    while True:
        old=len(reached)
        for i in members:
            if any(set(atoms[i][2]) & set(atoms[j][2]) for j in reached): reached.add(i)
        if len(reached)==old: return len(reached)==len(members)


def choose(query, estimate):
    n=len(query[0]); costs={}; orders={}; calls=0; unavailable=[]
    # Batch preparation belongs inside the caller's planning timer. Estimators
    # without this optional interface keep the historical per-subquery path.
    owner=getattr(estimate,'__self__',None)
    masks=sorted(range(1,1<<n),key=lambda x:(bin(x).count('1'),x))
    batch=owner.estimate_subplans(query,[m for m in masks if connected(query,m)]) if hasattr(owner,'estimate_subplans') else None
    for mask in masks:
        if not connected(query,mask): continue
        calls+=1
        try:card=float(batch[mask] if batch is not None else estimate(subset(query,mask)))
        except (NotImplementedError,AssertionError) as error:
            if isinstance(error,AssertionError) and str(error)!='Relationship unknown':raise
            unavailable.append(dict(mask=mask,error=str(error)));continue
        if not math.isfinite(card) or card<0:raise ValueError(('Invalid subplan estimate',mask,card))
        card=max(1.,card)
        if mask & (mask-1)==0:
            costs[mask]=card;orders[mask]=[mask.bit_length()-1];continue
        options=[]
        for i in range(n):
            previous=mask & ~(1<<i)
            if previous in costs and previous!=mask:
                # Shared simple cumulative-intermediate-cardinality objective.
                options.append((costs[previous]+card,orders[previous]+[i]))
        if options: costs[mask],orders[mask]=min(options)
    if (1<<n)-1 not in orders: raise NotImplementedError('No connected left-deep plan with supported cardinality estimates')
    return orders[(1<<n)-1],calls,unavailable


def execute(db, query, estimator, truth, timeout_seconds):
    import os
    if os.environ.get('CARDEST_NATIVE_DUCKDB_LIBRARY'):
        import native_optimizer
        return native_optimizer.execute(db,query,estimator,truth,timeout_seconds)
    start=time.perf_counter();order,calls,unavailable=choose(query,estimator.estimate)
    planning=time.perf_counter()-start
    db.execute("SET disabled_optimizers='join_order,build_side_probe_side'")
    statement=sql(query,order)
    # Parenthesized left-deep joins prevent FROM-list flattening from choosing
    # an alternative order. CROSS JOIN + WHERE is optimized without reordering.
    atoms=query[0];sources=[f'"{atoms[i][0]}" AS a{i}' for i in order]
    tree=sources[0]
    for source in sources[1:]: tree='('+tree+' CROSS JOIN '+source+')'
    statement='SELECT COUNT(*) FROM '+tree+' WHERE '+statement.split(' WHERE ',1)[1]
    # Verification is outside reported online timings; retain the physical
    # plan so imposed orders can be audited independently of result counts.
    try:physical=json.loads(db.execute('EXPLAIN (FORMAT JSON) '+statement).fetchone()[1])
    except Exception:
        db.execute("SET disabled_optimizers=''");raise
    def scans(node):
        table=node.get('extra_info',{}).get('Table')
        return [table] if table else [t for child in node.get('children',[]) for t in scans(child)]
    actual=[t for node in physical for t in scans(node)]
    expected=[atoms[i][0] for i in order]
    # Empty-result simplification may remove scans without changing join order.
    remaining=iter(expected)
    verification=all(any(table==candidate for candidate in remaining) for table in actual) if actual else None
    if actual and not verification:
        db.execute("SET disabled_optimizers=''")
        raise AssertionError(('Physical scan order changed',actual,expected))
    timer=threading.Timer(timeout_seconds,db.interrupt)
    tick=time.perf_counter();timer.start()
    try:
        count=db.execute(statement).fetchone()[0]
        elapsed=time.perf_counter()-tick
        if int(count)!=int(truth): raise AssertionError(('Wrong query result',count,truth))
        result=dict(status='ok',planning_and_estimation_seconds=planning,execution_seconds=elapsed,
                    total_seconds=planning+elapsed,estimator_calls=calls,unsupported_subplans=unavailable,order=order,sql=statement,physical_plan=physical,physical_order_verified=verification)
        if hasattr(estimator,'last_subplan_trace'):
            result['progressive_estimation']=estimator.last_subplan_trace
        return result
    finally:
        timer.cancel();timer.join();db.execute("SET disabled_optimizers=''")
