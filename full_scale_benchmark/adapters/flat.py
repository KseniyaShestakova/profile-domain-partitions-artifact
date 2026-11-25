"""Capability gate for the authors' public FSPN artifact."""
from common import ROOT

class Estimator:
    def __init__(self,*args):
        path=ROOT/'full_scale_benchmark/vendor/FLAT'
        if not (path/'Structure/model.py').exists():raise FileNotFoundError('Run setup.py to acquire the authors FSPN artifact')
        raise NotImplementedError(
            'The public wuziniu/FSPN artifact supplies FSPN learning/inference but not '
            'the FLAT relational join ensemble, fanout correction and SQL pipeline. '
            'We have not substituted a new join model or archived FLAT predictions. '
            'A validated multi-table FLAT implementation is required for these workloads.')
