"""Contract tests for relocation and PRICE censoring; no benchmark data loading."""
import json
import os
from pathlib import Path
import statistics
import tempfile
import unittest
from unittest.mock import patch
import repro_paths
import reproduce
from price_policy import query_times, latency_quantiles
from price_transfer_metadata import metadata_for


class ReproductionContracts(unittest.TestCase):
    def test_price_canonical_columns_all_receive_histograms(self):
        published=dict(abbrev={'order1':'o','district':'d'},col_type={
            'o':dict(ctn=['order_id'],dsct=['k_symbol','absent'],PK=['order_id']),
            'd':dict(ctn=['district_id'],dsct=[],PK=['district_id'])})
        result,transport=metadata_for({'orders':['order_id','date','k_symbol'],'district':['A1','A11']},published,'financial')
        self.assertEqual(result['col_type']['o'],dict(ctn=['order_id','date','k_symbol'],dsct=['k_symbol'],PK=['order_id']))
        self.assertEqual(result['col_type']['d']['ctn'],['district_id','a11'])
        self.assertEqual(transport['orders']['table'],'order1')

    def test_transfer_training_flags_do_not_fall_back_to_adapters(self):
        meta=dict(track='original_schema_transfer')
        with patch.object(reproduce,'executable',return_value='python'):
            for bucket in ('fixed_start_key','greedy','naive'):
                with self.subTest(bucket=bucket):
                    command=reproduce.command_for('tpch_0.01','factorjoin',meta,dict(metrics=dict(config=bucket+'200,2-dimensional')),Path('fresh'))
                    self.assertEqual(command[:3],['env','ORIGINAL_FACTORJOIN_BUCKET='+bucket,'ORIGINAL_FACTORJOIN_BINS=200'])
                    self.assertIn('original_transfer.py',' '.join(command))
            command=reproduce.command_for('tpch_0.1','bayescard',meta,dict(metrics=dict(attribute_type_policy='explicit types')),Path('fresh'))
            self.assertEqual(command[:2],['env','ORIGINAL_BAYESCARD_EXPLICIT_TPCH_TYPES=1'])

    def test_relationship_alias_uses_original_deepdb_worker(self):
        with patch.object(reproduce,'executable',return_value='python'):
            command=reproduce.command_for('stats','deepdb_relationship',dict(track='original_relationship_transfer'),dict(metrics={}),Path('fresh'))
            self.assertEqual(Path(command[1]).name,'original_transfer.py')
            self.assertEqual(command[2:4],['stats','deepdb'])

    def test_price_transfer_retains_metadata_and_timeout(self):
        with patch.object(reproduce,'executable',return_value='python'):
            record=dict(metrics=dict(state_files={'metadata/abbrev_col_type.pkl':{}}))
            command=reproduce.command_for('tpcds','price',dict(track='original_schema_transfer'),record,Path('fresh'))
            self.assertEqual(Path(command[1]).name,'run_price_shared_duckdb.py')
            self.assertEqual(command[command.index('--query-timeout')+1],'300')
            self.assertEqual(Path(command[command.index('--column-metadata')+1]).name,'abbrev_col_type.pkl')

    def test_lpbound_transfer_uses_isolated_frontend(self):
        with patch.object(reproduce,'executable',return_value='python'):
            command=reproduce.command_for('financial','lpbound',dict(track='original_schema_transfer'),dict(metrics={}),Path('fresh'))
            self.assertEqual(Path(command[1]).name,'lpbound_transfer.py')
            self.assertNotIn('--numeric-encoding',command)
            encoded=reproduce.command_for('financial','lpbound',dict(track='original_schema_transfer'),dict(metrics=dict(numeric_encoding='rank')),Path('fresh'))
            self.assertEqual(encoded[-2:],['--numeric-encoding','rank'])

    def test_timeout_keeps_300_and_stops_repetitions(self):
        record = dict(track='original_shared_duckdb', configuration=dict(execution_repeats=3), rows=[
            dict(index=0,end_to_end=[dict(status='ok',total_seconds=2),dict(status='timeout',censored=True,timeout_seconds=300,total_seconds=304)]),
            dict(index=1,end_to_end=[dict(status='ok',total_seconds=t) for t in (1,2,3)]),
        ])
        self.assertEqual(query_times(record),{0:300.,1:2})
        self.assertEqual(statistics.mean(query_times(record).values()),151)
        record['rows'][0]['end_to_end'].append(dict(status='ok',total_seconds=1))
        with self.assertRaises(AssertionError): query_times(record)

    def test_selected_p50_and_p95_show_censoring(self):
        q = latency_quantiles({0:1.,1:300.,2:300.},{1,2})
        self.assertEqual(q['p50']['display'],'> 5min')
        self.assertEqual(q['p95']['display'],'> 5min')
        q = latency_quantiles({0:1.,1:2.,2:300.},{2})
        self.assertEqual(q['p50']['display'],'2.000000')
        self.assertEqual(q['p95']['display'],'> 5min')

    def test_legacy_absolute_source_rebases_without_changing_file(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            source = root/'full_scale_benchmark/results/old/result.json'
            source.parent.mkdir(parents=True)
            source.write_text('{"evidence": true}\n')
            with patch.object(repro_paths,'ROOT',root):
                self.assertEqual(repro_paths.artifact_path('/different/machine/full_scale_benchmark/results/old/result.json'),source)
                self.assertEqual(repro_paths.portable_path(source),'full_scale_benchmark/results/old/result.json')
            self.assertEqual(source.read_text(),'{"evidence": true}\n')

    def test_configurable_paths_and_state_provenance(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary).resolve()
            build=root/'build/result.json'
            build.parent.mkdir()
            build.write_text('{}')
            state=build.parent/'synopsis.bin'
            state.write_bytes(b'saved-state')
            measured=root/'measured.json'
            measured.write_text(json.dumps(dict(preprocessing_source_result=str(build))))
            conf=root/'config.json'
            conf.write_text(json.dumps(dict(paths=dict(shared_price='new-price'))))
            with patch.object(repro_paths,'ROOT',root), patch.dict(os.environ,{'CARDEST_REPRO_CONFIG':str(conf)}):
                self.assertEqual(repro_paths.location('shared_price'),root/'new-price')
                self.assertEqual(repro_paths.inference_state_path(measured,packed=True),state)


if __name__=='__main__':
    unittest.main()
