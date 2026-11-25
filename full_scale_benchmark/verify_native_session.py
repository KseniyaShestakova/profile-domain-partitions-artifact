"""Replay saved Python block-estimator fixtures through the online C++ session."""
import ctypes as C
import json
import math
import shlex
from pathlib import Path
from common import ROOT
import native_api as native

lib=native.lib
lib.ce_session_open.argtypes=[C.c_char_p,C.POINTER(C.c_void_p)]
lib.ce_session_open.restype=C.c_int
lib.ce_session_estimate.argtypes=[C.c_void_p,C.c_char_p,C.POINTER(C.c_double),C.POINTER(C.c_size_t)]
lib.ce_session_estimate.restype=C.c_int
lib.ce_session_close.argtypes=[C.c_void_p]
results=[]
for seed in (17,29,43):
    folder=ROOT/'cpp/fixtures';handle=C.c_void_p();count=0;maximum=0.
    native.call('ce_session_open',str(folder/f'synopsis_{seed}.txt').encode(),C.byref(handle))
    try:
        lines=iter((folder/f'queries_{seed}.txt').read_text().splitlines())
        assert next(lines)=='CARDEST_QUERIES_V1'
        for _ in range(int(next(lines))):
            name,mode,expected=shlex.split(next(lines));body=[next(lines)]
            nvars,natoms=map(int,body[0].split());body.append(next(lines))
            for _ in range(natoms):
                header=next(lines);body.append(header)
                table,ncols,npreds=shlex.split(header)
                body.extend(next(lines) for _ in range(int(ncols)+int(npreds)))
            if mode!='0':continue
            estimate=C.c_double();cache=C.c_size_t()
            native.call('ce_session_estimate',handle,('\n'.join(body)+'\n').encode(),C.byref(estimate),C.byref(cache))
            expected=float(expected);value=estimate.value
            if not math.isclose(value,expected,rel_tol=1e-8,abs_tol=1e-6):raise AssertionError((seed,name,expected,value))
            maximum=max(maximum,abs(value-expected)/max(abs(expected),1.));count+=1
        results.append(dict(seed=seed,queries=count,max_relative_error=maximum,encoded_cache_bytes=cache.value))
    finally:lib.ce_session_close(handle)
output=ROOT/'full_scale_benchmark/native_session_verification.json'
output.write_text(json.dumps(dict(backend=native.backend_name(),results=results),indent=2)+'\n')
print(output);print(results)
