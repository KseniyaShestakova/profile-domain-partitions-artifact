"""Check numeric SQL transport against the common executor's bag/NULL semantics."""
import unittest

import duckdb
import numpy as np

from common import sql
from adapters.postgres import postgres_sql


class Transport(unittest.TestCase):
    def test_all_comparisons_integer_fractional_null_and_duplicates(self):
        db = duckdb.connect()
        db.execute('CREATE TABLE r(k BIGINT, v DOUBLE); INSERT INTO r VALUES (1, .01), (1, .02), (2, .03), (NULL, .04), (-2, NULL)')
        db.execute('CREATE TABLE s(k BIGINT); INSERT INTO s VALUES (1), (1), (2), (NULL)')
        for operator in (np.equal, np.not_equal, np.less, np.less_equal, np.greater, np.greater_equal):
            for column, values in (('k', [-2., 0., 1., 1.5, 2.]), ('v', [.01, .02, 1.])):
                for value in values:
                    query = ([('r', ['k'], [0], [(column, operator, value)]), ('s', ['k'], [0], [])], ['key'], [2])
                    canonical, transported = sql(query), postgres_sql(query)
                    self.assertEqual(db.execute(canonical).fetchone(), db.execute(transported).fetchone(), (canonical, transported))
                    if float(value).is_integer():
                        self.assertNotIn(' ' + repr(float(value)), transported)
                    else:
                        self.assertIn(repr(value), transported)
        db.close()


if __name__ == '__main__':
    unittest.main()
