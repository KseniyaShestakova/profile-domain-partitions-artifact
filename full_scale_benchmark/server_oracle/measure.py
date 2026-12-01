"""Unprofiled prepared execution with independent, untimed runtime-plan checks."""
import json
import threading
import time
import traceback

from contracts import join_tree,shape


def profile_plan(profile):
    return [dict(name=n['operator_name'],extra_info=n.get('extra_info',{}),children=profile_plan(n)) for n in profile.get('children',[])]


def sample(db,statement,values,truth,timeout=120,profile_path=None):
    from native_optimizer import verify_plan,verify_injection_trace
    db.query('PRAGMA disable_profiling')
    db.install(values)
    physical=json.loads(db.query('EXPLAIN (FORMAT JSON) '+statement)[0][1]);checks=verify_plan(physical,values)
    empty=any(contains_empty(n) for n in physical)
    record=dict(status='preparing',physical_plan=physical,physical_estimates_verified=checks,
        injected_estimates=[dict(tables=list(k),estimate=v) for k,v in values.items()],native_engine=db.metadata,
        result_count=None,truth_verified=False,timed_out=False)
    if profile_path:
        db.query("SET profiling_output='"+str(profile_path).replace("'","''")+"'; SET enable_profiling=json")
    db.install(values);prepared=None;timer=threading.Timer(timeout,db.interrupt);timer.start();tick=time.perf_counter()
    try:
        prepared=db.prepare(statement);record['native_planning_seconds']=time.perf_counter()-tick
        trace=db.trace();record['prepare_trace']=trace
        record['prepare_reads_verified']=verify_injection_trace(trace,values,allow_empty=empty)
        # Clearing the bridge before execution prevents an estimator callback
        # during execution from supplying data-dependent cardinalities.
        db.install({});tick=time.perf_counter();record['execution_started']=True
        count=int(db.execute_prepared(prepared)[0][0]);record['execution_seconds']=time.perf_counter()-tick
        if count!=truth:raise AssertionError(('Wrong native result',count,truth))
        if db.trace():raise AssertionError('Unexpected execution-time cardinality reads')
        record.update(status='ok',result_count=count,truth_verified=True,runtime_injection_reads=0,
            planning_execution_seconds=record['native_planning_seconds']+record['execution_seconds'])
    except Exception as error:
        record.update(status='failed_or_timeout',error=traceback.format_exc(),timed_out='INTERRUPT Error: Interrupted' in str(error) or isinstance(error,TimeoutError))
    finally:
        timer.cancel();timer.join()
        if prepared:db.destroy_prepared(prepared)
        db.install({})
        if profile_path:db.query('PRAGMA disable_profiling')
    if profile_path and record['status']=='ok':
        profile=json.loads(profile_path.read_text());actual=profile_plan(profile)
        record['runtime_profile']=str(profile_path);record['executed_physical_estimates_verified']=verify_plan(actual,values)
        expected_tree=[join_tree(n) for n in physical];actual_tree=[join_tree(n) for n in actual]
        if actual_tree!=expected_tree:raise AssertionError(('Runtime join tree differs from selected plan',expected_tree,actual_tree))
        record['executed_join_tree_verified']=True
        record['executed_plan']=actual
    return record


def contains_empty(node):return node['name'].strip()=='EMPTY_RESULT' or any(contains_empty(n) for n in node.get('children',[]))
