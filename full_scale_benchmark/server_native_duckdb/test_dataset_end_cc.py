import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from dataset_end_cc import finished_datasets, run_pending


class DatasetEndTests(unittest.TestCase):
    def test_only_complete_dataset_is_ready_including_the_finishing_worker(self):
        manifest=dict(jobs=[dict(id='a_cc',dataset='a'),dict(id='a_other',dataset='a'),
                            dict(id='b_cc',dataset='b')])
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);(root/'a_cc').mkdir()
            (root/'a_cc/status.json').write_text(json.dumps(dict(status='complete')))
            self.assertEqual(finished_datasets(manifest,root),[])
            self.assertEqual(finished_datasets(manifest,root,'a_other'),['a'])
            (root/'a_other').mkdir()
            (root/'a_other/status.json').write_text(json.dumps(dict(status='failed')))
            self.assertEqual(finished_datasets(manifest,root),['a'])

    def test_smoke_and_nested_controls_cannot_spawn_controls(self):
        with patch('dataset_end_cc.subprocess.run') as command:
            run_pending({},Path('/tmp/smoke'))
            with patch.dict('os.environ',{'CARDEST_DATASET_END_CC_ACTIVE':'1'}):
                run_pending({},Path('/tmp/full'))
            command.assert_not_called()


if __name__=='__main__':
    unittest.main()
