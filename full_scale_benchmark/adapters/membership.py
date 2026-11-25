"""Exact bounded-domain membership acceleration for upstream FactorJoin binning."""
import numpy as np


def isin(elements, test_elements, assume_unique=False, invert=False):
    values = np.asarray(elements)
    tests = np.asarray(test_elements)
    # The fast path is only for the one-dimensional numeric join-key arrays.
    if values.ndim != 1 or tests.ndim != 1 or not len(values) or not len(tests):
        return np.isin(elements, test_elements, assume_unique=assume_unique, invert=invert)
    if values.dtype.kind not in 'if' or tests.dtype.kind not in 'if':
        return np.isin(elements, test_elements, assume_unique=assume_unique, invert=invert)
    lower = min(values.min(), tests.min())
    upper = max(values.max(), tests.max())
    if not np.isfinite(lower) or not np.isfinite(upper) or abs(lower) >= 2**53 or abs(upper) >= 2**53 or upper-lower > 16_000_000:
        return np.isin(elements, test_elements, assume_unique=assume_unique, invert=invert)
    if (values.dtype.kind == 'f' and not np.all(values == np.floor(values))) or (tests.dtype.kind == 'f' and not np.all(tests == np.floor(tests))):
        return np.isin(elements, test_elements, assume_unique=assume_unique, invert=invert)
    lower = int(lower)
    present = np.zeros(int(upper)-lower+1, dtype=bool)
    present[tests.astype(np.int64, copy=False)-lower] = True
    result = present[values.astype(np.int64, copy=False)-lower]
    return ~result if invert else result


class NumpyMembership:
    """Only the binning module's membership implementation is replaced."""
    isin = staticmethod(isin)

    def __getattr__(self, name):
        return getattr(np, name)
