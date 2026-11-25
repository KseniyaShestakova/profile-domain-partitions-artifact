"""ctypes adapter: no fitting or inference logic; all kernels execute in C++."""
import ctypes as C
import os
from build_paths import native_library
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
LIBRARY_PATH = native_library()
# Keep directory handles alive: Windows does not use Unix rpaths for DLL dependencies.
_dll_directories = []
if os.name == 'nt':
    for directory in [str(LIBRARY_PATH.parent)] + os.environ.get('CARDEST_DLL_DIRS', '').split(os.pathsep):
        if directory:
            _dll_directories.append(os.add_dll_directory(directory))
lib = C.CDLL(str(LIBRARY_PATH))
if C.sizeof(C.c_size_t) != 8:
    raise RuntimeError('The native NumPy bridge requires a 64-bit Python process')
if hasattr(lib, 'ce_backend'):
    lib.ce_backend.restype = C.c_char_p
    lib.ce_backend.argtypes = []


def backend_name():
    return lib.ce_backend().decode() if hasattr(lib, 'ce_backend') else 'legacy'

P, S, U = C.c_void_p, C.c_size_t, C.c_uint64
lib.ce_error.restype = C.c_char_p
signatures = {
    'ce_fit': [P,P,S,S,S,P,P,P,P],
    'ce_assign': [P,P,S,S,S,P,S,P,S,S,S,P,S,P,P,S],
    'ce_profiles': [P,S,P,S,P,S,P,P,P],
    'ce_context': [P,S,S,P],
    'ce_workload': [P,S,S,P,P,P,P,S,P],
    'ce_sample': [P,S,S,P,S,U,S,P,P,P,P,P,P,P],
    'ce_allocate': [P,S,S,S,P],
    'ce_inference': [C.c_char_p,C.c_char_p,S,P,P,P,P],
}
for name, types in signatures.items():
    getattr(lib,name).argtypes=types
    getattr(lib,name).restype=C.c_int


def ptr(a):
    assert a.flags.c_contiguous
    return a.ctypes.data_as(P)


def call(name, *args):
    status=getattr(lib,name)(*args)
    if status:
        raise RuntimeError(lib.ce_error().decode())


def fit(D,P_,K=64,rank=16,fit_rows=32768,iterations=25,preserve=True,protect=False):
    D=np.ascontiguousarray(D,dtype=np.float64);P_=np.ascontiguousarray(P_,dtype=np.float64)
    n,d=D.shape;p=P_.shape[1];K=min(K,n);r=min(rank,d+p,n);h=K//4 if protect else 0
    labels=np.empty(n,np.uint32);projection=np.empty((d+p,r));centers=np.empty((K-h,r+(d if preserve else 0)))
    options=np.array([K,rank,fit_rows,iterations,preserve,protect],dtype=np.uint64)
    call('ce_fit',ptr(D),ptr(P_),n,d,p,ptr(options),ptr(labels),ptr(projection),ptr(centers))
    return labels,projection,centers


def assign(D,P_,projection,centers,preserve=True,heavy=0,raw=False,overrides=None):
    D,P_,projection,centers=[np.ascontiguousarray(a,dtype=np.float64) for a in (D,P_,projection,centers)]
    labels=np.empty(len(D),np.uint32)
    if overrides is None:overrides=([],[])
    rows=np.array(overrides[0],np.uint64);values=np.array(overrides[1],np.uint32)
    call('ce_assign',ptr(D),ptr(P_),len(D),D.shape[1],P_.shape[1],ptr(projection),projection.shape[1],ptr(centers),len(centers),preserve,heavy,ptr(labels),raw,ptr(rows),ptr(values),len(rows))
    return labels


def profiles(keys,rows,columns):
    keys=np.ascontiguousarray(keys,dtype=np.int64);rows=np.ascontiguousarray(rows,dtype=np.int64);columns=np.ascontiguousarray(columns,dtype=np.float64)
    degree=np.empty(len(keys));output=np.empty(len(keys)*9*columns.shape[1]);width=S()
    call('ce_profiles',ptr(keys),len(keys),ptr(rows),len(rows),ptr(columns),columns.shape[1],ptr(degree),ptr(output),C.byref(width))
    return degree,output[:len(keys)*width.value].reshape(len(keys),width.value)


def context(columns):
    columns=np.ascontiguousarray(columns,dtype=np.float64);codes=np.empty(len(columns),np.uint32)
    call('ce_context',ptr(columns),len(columns),columns.shape[1],ptr(codes))
    return codes


def sample(blocks,context,budget,seed=17,uniform=False):
    blocks=np.ascontiguousarray(blocks,dtype=np.int32);context=np.ascontiguousarray(context,dtype=np.uint32)
    n=len(context);budget=min(n,budget)
    rows=np.empty(budget,np.uint64);weights=np.empty(budget);labels=np.empty(n,np.uint64)
    counts=np.empty(max(budget,1),np.uint64);take=np.empty_like(counts);groups=S();shift=S()
    call('ce_sample',ptr(blocks),n,blocks.shape[1],ptr(context),budget,seed,uniform,ptr(rows),ptr(weights),ptr(labels),ptr(counts),ptr(take),C.byref(groups),C.byref(shift))
    return rows,weights,labels,counts[:groups.value],take[:groups.value],shift.value


def workload(columns,conjunctions):
    columns=np.ascontiguousarray(columns,dtype=np.float64)
    flat=[p for group in conjunctions for p in group]
    col=np.array([p[0] for p in flat],np.uint64);ops=np.array([p[1] for p in flat],np.uint64);values=np.array([p[2] for p in flat],float)
    offsets=np.array([0]+list(np.cumsum([len(g) for g in conjunctions])),np.uint64);codes=np.empty(len(columns),np.uint32)
    call('ce_workload',ptr(columns),len(columns),columns.shape[1],ptr(col),ptr(ops),ptr(values),ptr(offsets),len(conjunctions),ptr(codes))
    return codes


def inference(synopsis,queries,count,repeats=7):
    estimates=np.empty(count);times=np.empty((repeats,count));setup=C.c_double();cache=S()
    call('ce_inference',str(synopsis).encode(),str(queries).encode(),repeats,ptr(estimates),ptr(times),C.byref(setup),C.byref(cache))
    return estimates,times,setup.value,cache.value
