import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from protocol import sha
from timeout_retry import load_retry, timeout_indices, validate_retry_merge


class TimeoutRetryTests(unittest.TestCase):
    def test_only_recorded_timeouts_are_selected_and_retained_rows_are_immutable(self):
        rows = [dict(index=i, sql=str(i), truth=i, warmups=[], end_to_end=[])
                for i in range(3)]
        rows[0]['end_to_end'] = [dict(status='failed_or_timeout', error='RuntimeError: INTERRUPT Error: Interrupted!')]
        rows[1]['end_to_end'] = [dict(status='failed_or_timeout', error='Unsupported query')]
        rows[2]['end_to_end'] = [dict(status='ok')]
        self.assertEqual(timeout_indices(dict(rows=rows)), [0])
        with tempfile.TemporaryDirectory() as folder:
            source, spec_path = Path(folder)/'source.json', Path(folder)/'spec.json'
            source.write_text(json.dumps(dict(dataset='stats', method='conditional', rows=rows)))
            spec = dict(source=str(source), source_sha256=sha(source), indices=[0], timeout_seconds=120)
            spec_path.write_text(json.dumps(spec))
            identities = [{k:r[k] for k in ('index','sql','truth')} for r in rows]
            _, old = load_retry(spec_path, identities, dict(dataset='stats',method='conditional'))
            old[2]['truth'] = -1
            self.assertEqual(rows[2]['truth'], 2)
            merged = dict(timeout_retry=spec, rows=copy.deepcopy(rows))
            merged['rows'][0].update(query_timeout_seconds=120,
                supersedes=dict(source=str(source), source_sha256=spec['source_sha256'], index=0))
            validate_retry_merge(merged)
            merged['rows'][2]['truth'] = -1
            with self.assertRaisesRegex(ValueError, 'unselected'):
                validate_retry_merge(merged)
            spec['indices'] = [1]
            spec_path.write_text(json.dumps(spec))
            with self.assertRaisesRegex(ValueError, 'selection'):
                load_retry(spec_path, identities, dict(dataset='stats',method='conditional'))
            source.write_text(source.read_text()+' ')
            with self.assertRaisesRegex(ValueError, 'changed'):
                validate_retry_merge(merged)


if __name__ == '__main__':
    unittest.main()
