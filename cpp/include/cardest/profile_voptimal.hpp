#pragma once
#include "profiles.hpp"

namespace cardest {
// Features match the main spectral partitioner's normalization, before rank
// reduction: [H,L,A], or [L,A] for the degree-only ablation. See experiment
// protocol for the candidate-boundary approximation at large domain sizes.
Matrix voptimal_features(const Matrix &degrees, const Matrix &profiles, bool include_profiles);
// Exact vector-SSE segmentation for the supplied order and candidate cuts.
// If rows <= max_atoms, every cut is considered. No Monge assumption is made.
std::vector<std::uint32_t> vector_voptimal(const Matrix &, std::span<const std::size_t> order,
                                          std::size_t blocks, std::size_t max_atoms = 512);
std::vector<std::uint32_t> fit_profile_voptimal(const Matrix &degrees, const Matrix &profiles,
                                               std::span<const std::uint64_t> frequencies,
                                               std::size_t blocks, bool include_profiles,
                                               bool pca_order = false);
} // namespace cardest
