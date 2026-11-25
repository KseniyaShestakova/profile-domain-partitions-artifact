"""Release upstream import-time pools after measurements, without source patches."""
import sys

def close_training_pools():
    for name in ('rspn.learning.structure_learning',
                 'aqp_spn.custom_spflow.custom_structure_learning'):
        module = sys.modules.get(name)
        pool = getattr(module, 'pool', None)
        if pool is not None:
            pool.terminate()
            pool.join()
