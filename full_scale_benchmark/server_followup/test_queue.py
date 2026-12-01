import json
from pathlib import Path
import tempfile
import unittest

from campaign import predecessor_finished


class QueueTests(unittest.TestCase):
    def test_waits_for_exit_and_all_jobs_and_accepts_terminal_failures(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);jobs=[{'id':'a'},{'id':'b'}]
            for job in jobs:
                (root/job['id']).mkdir()
                (root/job['id']/'status.json').write_text(json.dumps({'status':'complete'}))
            self.assertFalse(predecessor_finished({'phase':'full','status':'running'},root,jobs))
            self.assertTrue(predecessor_finished({'phase':'full','status':'complete'},root,jobs))
            (root/'b/status.json').write_text(json.dumps({'status':'running'}))
            self.assertFalse(predecessor_finished({'phase':'full','status':'failed'},root,jobs))
            (root/'b/status.json').write_text(json.dumps({'status':'failed'}))
            self.assertTrue(predecessor_finished({'phase':'full','status':'failed'},root,jobs))
            self.assertFalse(predecessor_finished({'phase':'setup','status':'complete'},root,jobs))


if __name__=='__main__':
    unittest.main()
