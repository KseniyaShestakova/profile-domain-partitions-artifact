#pragma once
#include "profiles.hpp"

namespace cardest {
struct SpectralOptions {
    std::size_t blocks = 64, rank = 16, fit_rows = 32768, iterations = 25;
    bool preserve_degrees = true, protect_heavy = false;
};
struct SpectralModel {
    Matrix projection, centers;
    bool preserve_degrees = true;
    std::size_t heavy = 0;
    bool stable_ties = false;
    // Optional sklearn training-label decisions at floating-point ties. These
    // refer to the original ordered training rows, not to unseen domain keys.
    std::vector<std::pair<std::size_t, std::uint32_t>> label_overrides;
};
struct SpectralFit {
    SpectralModel model;
    std::vector<std::uint32_t> labels;
};
// Native fitting uses an uncentered Gram eigensystem and deterministic Lloyd
// iterations on a bounded training subset. It is a new fitting backend, not
// sklearn's randomized SVD / MiniBatchKMeans implementation.
class SpectralPartitioner final : public Partitioner {
  public:
    SpectralPartitioner() = default;
    // Profiles must outlive this strategy and follow ascending statistics keys.
    SpectralPartitioner(const Matrix &degrees, const Matrix &contexts, SpectralOptions options = {})
        : degrees_(&degrees), contexts_(&contexts), options_(options) {}
    PartitionMap build(const DomainStatistics &, const PartitionConfig &) const override;
    SpectralFit fit(const Matrix &degrees, const Matrix &contexts,
                    const SpectralOptions & = {}) const;
    // Compatibility path: execute a previously fitted sklearn projection and
    // centers, including heavy singletons and the same empty-cluster repair.
    std::vector<std::uint32_t> assign(const Matrix &degrees, const Matrix &contexts,
                                      const SpectralModel &) const;
    std::vector<std::uint32_t> raw_assign(const Matrix &, const Matrix &,
                                          const SpectralModel &) const;

  private:
    const Matrix *degrees_ = nullptr;
    const Matrix *contexts_ = nullptr;
    SpectralOptions options_;
};

} // namespace cardest
