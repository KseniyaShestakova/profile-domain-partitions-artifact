#include "cardest/spectral_partition.hpp"
#include "cardest/numerics.hpp"
#include <climits>
#include <algorithm>
#include <cmath>
#include <limits>
#include <numeric>
#include <stdexcept>
#include <unordered_map>

namespace cardest {
namespace {
Matrix zeros(std::size_t n, std::size_t p) {
    return {n, p, std::vector<double>(n * p)};
}
void check(const Matrix &a) {
    if (!a.cols || a.rows > std::numeric_limits<std::size_t>::max() / a.cols ||
        a.values.size() != a.rows * a.cols || a.rows > INT_MAX || a.cols > INT_MAX)
        throw std::invalid_argument("Invalid matrix shape");
    for (double x : a.values)
        if (!std::isfinite(x) || x < 0)
            throw std::invalid_argument("Invalid source counts");
}
Matrix features(const Matrix &d, const Matrix &p) {
    check(d);
    check(p);
    if (d.rows != p.rows)
        throw std::invalid_argument("Profile row mismatch");
    auto x = zeros(d.rows, d.cols + p.cols);
    for (std::size_t i = 0; i < p.rows; ++i) {
        double sum = 0;
        for (std::size_t j = 0; j < p.cols; ++j)
            sum += p(i, j);
        for (std::size_t j = 0; j < p.cols; ++j)
            x(i, j) = std::sqrt(p(i, j) / std::max(1., sum));
    }
    for (std::size_t j = 0; j < d.cols; ++j) {
        double sum = 0;
        for (std::size_t i = 0; i < d.rows; ++i) {
            double v = std::log1p(d(i, j));
            x(i, p.cols + j) = v;
            sum += v * v;
        }
        const double scale = std::max(1., std::sqrt(sum / std::max<std::size_t>(1, d.rows)));
        for (std::size_t i = 0; i < d.rows; ++i)
            x(i, p.cols + j) /= scale;
    }
    return x;
}
Matrix embed(const Matrix &x, const Matrix &d, const SpectralModel &model) {
    if (model.projection.rows != x.cols || !model.projection.cols)
        throw std::invalid_argument("Invalid projection");
    auto z = zeros(x.rows, model.projection.cols + (model.preserve_degrees ? d.cols : 0));
    numerics::multiply(false, false, x.rows, model.projection.cols, x.cols, 1,
                       x.values.data(), x.cols, model.projection.values.data(),
                       model.projection.cols, z.values.data(), z.cols);
    if (model.preserve_degrees)
        for (std::size_t j = 0; j < d.cols; ++j) {
            double sum = 0;
            for (std::size_t i = 0; i < d.rows; ++i)
                sum += d(i, j) * d(i, j);
            const double scale = std::max(1., std::sqrt(sum / std::max<std::size_t>(1, d.rows)));
            for (std::size_t i = 0; i < d.rows; ++i)
                z(i, model.projection.cols + j) = d(i, j) / scale;
        }
    return z;
}
std::vector<std::size_t> key_order(const Matrix &d, bool heavy) {
    std::vector<std::size_t> order(d.rows);
    std::iota(order.begin(), order.end(), 0);
    if (heavy) {
        std::vector<double> mass(d.rows);
        for (std::size_t i = 0; i < d.rows; ++i)
            for (std::size_t j = 0; j < d.cols; ++j)
                mass[i] += d(i, j);
        std::stable_sort(order.begin(), order.end(),
                         [&](auto a, auto b) { return mass[a] > mass[b]; });
    }
    return order;
}
std::vector<std::uint32_t> nearest(const Matrix &z, const Matrix &centers, bool stable = false) {
    if (!centers.rows || z.cols != centers.cols)
        throw std::invalid_argument("Invalid centers");
    std::vector<double> norms(centers.rows);
    for (std::size_t b = 0; b < centers.rows; ++b)
        for (std::size_t j = 0; j < z.cols; ++j)
            norms[b] += centers(b, j) * centers(b, j);
    std::vector<std::uint32_t> labels(z.rows);
    constexpr std::size_t batch = 4096;
    std::vector<double> scores(batch * centers.rows);
    for (std::size_t start = 0; start < z.rows; start += batch) {
        auto n = std::min(batch, z.rows - start);
        numerics::multiply(false, true, n, centers.rows, z.cols, -2,
                           z.values.data() + start * z.cols, z.cols, centers.values.data(),
                           centers.cols, scores.data(), centers.rows);
        for (std::size_t i = 0; i < n; ++i) {
            auto *row = scores.data() + i * centers.rows;
            // Add norms once, then use the backend vector reduction. The old
            // argmin loop repeatedly loaded the current best score and inhibited
            // SIMD. A separate first-match scan retains deterministic ties.
            for (std::size_t b = 0; b < centers.rows; ++b)
                row[b] += norms[b];
            double minimum;
            minimum = numerics::minimum({row, centers.rows});
            const double tolerance = stable ? 1e-10 * std::max(1., std::abs(minimum)) : 0.;
            std::size_t best = 0;
            while (best + 1 < centers.rows && row[best] > minimum + tolerance)
                ++best;
            labels[start + i] = (std::uint32_t)best;
        }
    }
    return labels;
}
void repair(std::vector<std::uint32_t> &labels, std::size_t k) {
    std::vector<std::size_t> counts(k);
    for (auto b : labels)
        ++counts.at(b);
    for (std::size_t b = 0; b < k; ++b)
        if (!counts[b]) {
            auto donor = std::max_element(counts.begin(), counts.end()) - counts.begin();
            auto it = std::find(labels.rbegin(), labels.rend(), donor);
            if (it == labels.rend())
                throw std::invalid_argument("More clusters than keys");
            *it = (std::uint32_t)b;
            --counts[donor];
            ++counts[b];
        }
}
std::vector<std::uint32_t> finish(const Matrix &z, const Matrix &d, const SpectralModel &model,
                                  bool stable = false) {
    auto labels = nearest(z, model.centers, stable);
    for (auto [row, label] : model.label_overrides) {
        if (label >= model.centers.rows)
            throw std::invalid_argument("Invalid replay label");
        labels.at(row) = label;
    }
    auto order = key_order(d, model.heavy > 0);
    if (model.heavy > order.size())
        throw std::invalid_argument("Invalid singleton budget");
    std::vector<std::uint32_t> tail;
    for (std::size_t i = model.heavy; i < order.size(); ++i)
        tail.push_back(labels[order[i]]);
    repair(tail, model.centers.rows);
    for (std::size_t i = 0; i < model.heavy; ++i)
        labels[order[i]] = (std::uint32_t)i;
    for (std::size_t i = model.heavy; i < order.size(); ++i)
        labels[order[i]] = tail[i - model.heavy] + (std::uint32_t)model.heavy;
    return labels;
}
} // namespace

std::vector<std::uint32_t> SpectralPartitioner::assign(const Matrix &d, const Matrix &p,
                                                       const SpectralModel &model) const {
    return finish(embed(features(d, p), d, model), d, model, model.stable_ties);
}
std::vector<std::uint32_t> SpectralPartitioner::raw_assign(const Matrix &d, const Matrix &p,
                                                           const SpectralModel &model) const {
    return nearest(embed(features(d, p), d, model), model.centers, model.stable_ties);
}
PartitionMap SpectralPartitioner::build(const DomainStatistics &stats,
                                        const PartitionConfig &config) const {
    if (!degrees_ || !contexts_ || stats.frequencies.size() != degrees_->rows)
        throw std::invalid_argument("Spectral strategy needs aligned source profiles");
    auto options = options_;
    options.blocks = config.blocks;
    auto result = fit(*degrees_, *contexts_, options);
    PartitionMap partition;
    partition.block_sizes.resize(std::min(config.blocks, degrees_->rows));
    partition.keys.reserve(stats.frequencies.size());
    partition.labels = std::move(result.labels);
    std::size_t i = 0;
    for (auto [key, frequency] : stats.frequencies) {
        if (!frequency)
            throw std::invalid_argument("Zero domain frequency");
        auto label = partition.labels[i++];
        partition.keys.push_back(key);
        ++partition.block_sizes[label];
    }
    partition.validate();
    return partition;
}
SpectralFit SpectralPartitioner::fit(const Matrix &d, const Matrix &p,
                                     const SpectralOptions &options) const {
    if (!d.rows || !options.blocks || !options.rank || !options.iterations)
        throw std::invalid_argument("Empty spectral fit");
    auto x = features(d, p);
    SpectralFit result;
    auto &model = result.model;
    model.stable_ties = true;
    model.preserve_degrees = options.preserve_degrees;
    const auto k = std::min(options.blocks, d.rows);
    model.heavy = options.protect_heavy ? k / 4 : 0;
    // Symmetric Gram matrix is small (feature-count squared). LAPACK returns
    // eigenvectors in columns; canonical signs simplify cross-language tests.
    const auto r = std::min({options.rank, x.cols, d.rows});
    auto gram = zeros(x.cols, x.cols);
    numerics::multiply(true, false, x.cols, x.cols, x.rows, 1,
                       x.values.data(), x.cols, x.values.data(), x.cols,
                       gram.values.data(), x.cols);
    std::vector<double> eigenvalues(x.cols);
    numerics::symmetric_eigen(gram.values, x.cols, eigenvalues);
    model.projection = zeros(x.cols, r);
    for (std::size_t j = 0; j < r; ++j) {
        auto column = x.cols - 1 - j;
        std::size_t pivot = 0;
        for (std::size_t a = 1; a < x.cols; ++a)
            if (std::abs(gram.values[column * x.cols + a]) >
                std::abs(gram.values[column * x.cols + pivot]))
                pivot = a;
        auto sign = gram.values[column * x.cols + pivot] < 0 ? -1. : 1.;
        for (std::size_t a = 0; a < x.cols; ++a)
            model.projection(a, j) = sign * gram.values[column * x.cols + a];
    }
    auto z = embed(x, d, model);
    auto order = key_order(d, model.heavy > 0);
    const auto tail = order.size() - model.heavy;
    const auto m = std::min(tail, std::max(options.fit_rows, k - model.heavy));
    auto train = zeros(m, z.cols);
    for (std::size_t i = 0; i < m; ++i)
        std::copy_n(z.values.data() + order[model.heavy + i * tail / m] * z.cols, z.cols,
                    train.values.data() + i * z.cols);
    model.centers = zeros(k - model.heavy, z.cols);
    // Deterministic farthest-first initialization; ties choose the first row.
    std::vector<double> distance(m, std::numeric_limits<double>::infinity());
    std::size_t selected = 0;
    for (std::size_t b = 0; b < model.centers.rows; ++b) {
        std::copy_n(train.values.data() + selected * z.cols, z.cols,
                    model.centers.values.data() + b * z.cols);
        for (std::size_t i = 0; i < m; ++i) {
            double v = 0;
            for (std::size_t j = 0; j < z.cols; ++j) {
                double a = train(i, j) - train(selected, j);
                v += a * a;
            }
            distance[i] = std::min(distance[i], v);
        }
        selected = std::max_element(distance.begin(), distance.end()) - distance.begin();
        const double maximum = distance[selected], tolerance = 1e-10 * std::max(1., maximum);
        for (std::size_t i = 0; i < selected; ++i)
            if (distance[i] >= maximum - tolerance) {
                selected = i;
                break;
            }
    }
    std::vector<std::uint32_t> previous;
    for (std::size_t iteration = 0; iteration < options.iterations; ++iteration) {
        auto labels = nearest(train, model.centers, true);
        repair(labels, model.centers.rows);
        if (labels == previous)
            break;
        previous = labels;
        std::fill(model.centers.values.begin(), model.centers.values.end(), 0);
        std::vector<std::size_t> counts(model.centers.rows);
        for (std::size_t i = 0; i < m; ++i) {
            ++counts[labels[i]];
            for (std::size_t j = 0; j < z.cols; ++j)
                model.centers(labels[i], j) += train(i, j);
        }
        for (std::size_t b = 0; b < counts.size(); ++b)
            for (std::size_t j = 0; j < z.cols; ++j)
                model.centers(b, j) /= counts[b];
    }
    result.labels = finish(z, d, model, true);
    return result;
}

} // namespace cardest
