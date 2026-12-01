"""Exercise the actual upstream small-domain branch that greedy200 reaches."""
import importlib.util
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from protocol import ROOT
from factorjoin_compat import equal_frequency_tuple_interface


@unittest.skipUnless(all(importlib.util.find_spec(x) for x in ('numpy', 'scipy', 'jenkspy')), 'Requires benchmark dependencies')
class FactorJoinInterfaceTests(unittest.TestCase):
    def test_greedy_small_domain_keeps_original_bins_and_means(self):
        import numpy as np
        source = ROOT / 'certification_50pct/FactorJoin/Join_scheme/binning.py'
        spec = importlib.util.spec_from_file_location('upstream_binning_interface_test', source)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        original = module.equal_freq_binning
        values = (np.array([1, 2, 3]), np.array([4, 2, 1]))
        raw = original('key', values, 200, 7, False)
        self.assertIsInstance(raw, module.Bucket)
        audit = []
        with equal_frequency_tuple_interface(module, audit):
            bins, means = module.equal_freq_binning('key', values, 200, 7, False)
            self.assertEqual(bins, raw.bins)
            self.assertEqual(means, raw.bin_means)
            self.assertIsInstance(module.equal_freq_binning('key', values, 200, 7, True), module.Bucket)
        self.assertIs(module.equal_freq_binning, original)
        self.assertEqual(len(audit), 1)


if __name__ == '__main__':
    unittest.main()
