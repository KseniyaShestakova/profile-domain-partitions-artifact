import ast
import importlib.util
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[2]


class TransportParityTests(unittest.TestCase):
    def test_transport_helpers_are_ast_identical_to_canonical_helpers(self):
        lightweight=ast.parse((ROOT/'full_scale_benchmark/reproduction/lpbound_transport_contract.py').read_text())
        copied={node.name:node for node in lightweight.body if isinstance(node,(ast.FunctionDef,ast.ClassDef))}
        for source,names in [('common.py',('quote','sql')),('adapters/learned.py',('Names','relationships'))]:
            tree=ast.parse((ROOT/'full_scale_benchmark'/source).read_text())
            for node in tree.body:
                if getattr(node,'name',None) in names:
                    self.assertEqual(ast.dump(node),ast.dump(copied[node.name]))

    def test_worker_import_does_not_load_ml_benchmark_stack(self):
        folder=str(ROOT/'full_scale_benchmark/reproduction')
        code="import sys;sys.path.insert(0,"+repr(folder)+");import lpbound_transfer;assert not any(n in sys.modules for n in ('run_one','common','sklearn','scipy'))"
        completed=subprocess.run([sys.executable,'-c',code],capture_output=True,text=True,timeout=30)
        self.assertEqual(completed.returncode,0,completed.stdout+completed.stderr)


if __name__=='__main__':unittest.main()
