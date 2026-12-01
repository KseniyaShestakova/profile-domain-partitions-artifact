"""Return-shape compatibility for the pinned FactorJoin greedy API."""
from contextlib import contextmanager


@contextmanager
def equal_frequency_tuple_interface(binning, audit):
    # Upstream's <=budget early return ignores return_bucket=False. Unwrap
    # the existing bins/means for its caller; never recompute either value.
    original = binning.equal_freq_binning
    def compatible(name, data, n_bins, data_len, return_bucket=True, return_bin_means=False):
        result = original(name, data, n_bins, data_len, return_bucket, return_bin_means)
        if not return_bucket and isinstance(result, binning.Bucket):
            audit.append(dict(key=name, requested_bins=int(n_bins), bins=len(result.bins),
                              adaptation='Return original Bucket.bins and Bucket.bin_means as the requested tuple'))
            return result.bins, result.bin_means
        return result
    binning.equal_freq_binning = compatible
    try:
        yield
    finally:
        binning.equal_freq_binning = original
