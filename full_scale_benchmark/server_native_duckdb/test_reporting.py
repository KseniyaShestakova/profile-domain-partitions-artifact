import copy
import unittest
from reporting import phase_median,timing_rows,censored,is_timeout


class CappedTimingTests(unittest.TestCase):
    def row(self):
        return dict(index=0,warmups=[dict(status='ok')],end_to_end=[
            dict(status='ok',execution_seconds=x,total_seconds=x+1,native_planning_seconds=.1)
            for x in (10.,20.,30.)])

    def test_timeout_uses_cap_without_rewriting_raw_or_fabricating_phases(self):
        row=self.row();row['end_to_end']=[dict(status='failed_or_timeout',timed_out=True) for _ in range(3)]
        original=copy.deepcopy(row)
        self.assertEqual(phase_median(row,'execution_seconds'),120)
        self.assertEqual(phase_median(row,'total_seconds'),120)
        self.assertIsNone(phase_median(row,'native_planning_seconds'))
        self.assertEqual(len(timing_rows(dict(rows=[row]))),1)
        self.assertTrue(censored(row));self.assertEqual(row,original)

    def test_partial_timeout_is_capped_before_median_and_other_errors_excluded(self):
        row=self.row();row['end_to_end'][0]=dict(status='failed_or_timeout',error='RuntimeError: INTERRUPT Error: Interrupted!')
        self.assertEqual(phase_median(row,'execution_seconds'),30)
        row['end_to_end'][0]=dict(status='failed_or_timeout',error='Unsupported query')
        self.assertIsNone(phase_median(row,'execution_seconds'))
        self.assertFalse(is_timeout(row['end_to_end'][0]))
