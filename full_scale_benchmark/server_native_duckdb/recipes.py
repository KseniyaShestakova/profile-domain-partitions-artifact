"""Reuse fresh upstream training recipes, replacing only the online harness."""
import importlib.util
from protocol import ROOT, HERE


def stages(job, attempt):
    py = ROOT / '.server/legacy/bin/python'
    if job.get('direct') or job['dataset'] == 'skew':
        return [[str(py), str(HERE / 'direct.py'), job['dataset'], job['method']]], {}
    spec = importlib.util.spec_from_file_location('fresh_server_recipes', ROOT / 'full_scale_benchmark/server/recipes.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    adapted = dict(job)
    if job['method'] == 'deepdb_python':
        adapted['method'] = 'deepdb_interpreted'
    return module.recipe(ROOT, adapted, attempt)
