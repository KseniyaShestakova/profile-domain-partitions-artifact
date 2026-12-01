import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'reproduction'))
from lpbound_csv_paths import stage_csv_directory


class CsvCaseTests(unittest.TestCase):
    def test_upstream_lowercase_copy_path_imports_identical_mixed_case_input(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);source=root/'source';source.mkdir()
            path=source/'postLinks.csv';path.write_bytes(b'1\n2\n')
            metadata=stage_csv_directory(source,root/'staged')
            alias=root/'staged/postlinks.csv'
            self.assertTrue(alias.is_file());self.assertEqual(alias.read_bytes(),path.read_bytes())
            self.assertEqual(metadata['aliases'][0]['loader_name'],'postlinks.csv')
            if importlib.util.find_spec('duckdb'):
                import duckdb
                with duckdb.connect() as db:
                    db.execute('CREATE TABLE postLinks(id INTEGER)')
                    db.execute("COPY postLinks FROM '"+str(alias)+"' (FORMAT CSV)")
                    self.assertEqual(db.execute('SELECT sum(id) FROM postLinks').fetchone()[0],3)
