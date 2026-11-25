#include "cardest/profiles.hpp"
#include "cardest/sample.hpp"
#include <algorithm>
#include <cmath>
#include <limits>
#include <numeric>
#include <stdexcept>
#include <unordered_map>

namespace cardest {
std::vector<double> quantile_edges(std::span<const double> values) {
    std::vector<double> sorted;
    for (auto x : values)
        if (std::isfinite(x))
            sorted.push_back(x);
    if (sorted.empty())
        return {};
    std::vector<std::size_t> ranks;
    for (int j = 1; j < 8; ++j) {
        auto a = (std::size_t)((sorted.size() - 1) * (j / 8.));
        ranks.push_back(a);
        ranks.push_back(std::min(a + 1, sorted.size() - 1));
    }
    std::sort(ranks.begin(), ranks.end());
    ranks.erase(std::unique(ranks.begin(), ranks.end()), ranks.end());
    std::size_t begin = 0;
    for (auto rank : ranks) {
        std::nth_element(sorted.begin() + begin, sorted.begin() + rank, sorted.end());
        begin = rank + 1;
    }
    std::vector<double> edges;
    for (int j = 1; j < 8; ++j) {
        double position = (sorted.size() - 1) * (j / 8.);
        auto a = (std::size_t)position;
        double t = position - a;
        double e = sorted[a] + (sorted[std::min(a + 1, sorted.size() - 1)] - sorted[a]) * t;
        if (edges.empty() || edges.back() != e)
            edges.push_back(e);
    }
    return edges;
}
std::vector<std::uint32_t> context_categories(const Matrix &columns, std::size_t limit) {
    std::vector<double> chosen;
    std::size_t chosen_count = 0;
    bool chosen_small = false;
    for (std::size_t j = 0; j < columns.cols; ++j) {
        std::vector<double> values(columns.rows);
        for (std::size_t i = 0; i < columns.rows; ++i)
            values[i] = columns(i, j);
        std::vector<double> distinct;
        for (double v : values)
            if (std::isfinite(v))
                distinct.push_back(v);
        std::sort(distinct.begin(), distinct.end());
        distinct.erase(std::unique(distinct.begin(), distinct.end()), distinct.end());
        auto count = distinct.size();
        bool small = count <= limit;
        if (count > 1 && (chosen.empty() || (small && !chosen_small) ||
                          (small == chosen_small && count >= chosen_count))) {
            chosen = std::move(values);
            chosen_count = count;
            chosen_small = small;
        }
    }
    std::vector<std::uint32_t> codes(columns.rows);
    if (chosen.empty())
        return codes;
    auto edges = chosen_small ? std::vector<double>{} : quantile_edges(chosen);
    if (chosen_small) {
        for (double v : chosen)
            if (std::isfinite(v))
                edges.push_back(v);
        std::sort(edges.begin(), edges.end());
        edges.erase(std::unique(edges.begin(), edges.end()), edges.end());
    }
    for (std::size_t i = 0; i < chosen.size(); ++i)
        codes[i] = std::isfinite(chosen[i])
                       ? (std::uint32_t)(std::lower_bound(edges.begin(), edges.end(), chosen[i]) -
                                         edges.begin())
                       : (std::uint32_t)(edges.size() + (chosen_small ? 0 : 1));
    return codes;
}
std::vector<std::uint32_t>
workload_context(const Matrix &columns,
                 const std::vector<std::vector<NumericPredicate>> &conjunctions) {
    if (conjunctions.size() > 24)
        throw std::invalid_argument("At most 24 training conjunctions");
    std::vector<std::uint32_t> codes(columns.rows);
    for (std::size_t j = 0; j < conjunctions.size(); ++j) {
        for (auto p : conjunctions[j])
            if (p.column >= columns.cols || p.comparison > 5 || !std::isfinite(p.value))
                throw std::invalid_argument("Invalid training predicate");
        for (std::size_t i = 0; i < columns.rows; ++i) {
            bool pass = true;
            for (auto p : conjunctions[j]) {
                double v = columns(i, p.column);
                bool match = false;
                if (std::isfinite(v))
                    switch (p.comparison) {
                    case 0:
                        match = v == p.value;
                        break;
                    case 1:
                        match = v != p.value;
                        break;
                    case 2:
                        match = v < p.value;
                        break;
                    case 3:
                        match = v <= p.value;
                        break;
                    case 4:
                        match = v > p.value;
                        break;
                    case 5:
                        match = v >= p.value;
                        break;
                    }
                if (!match) {
                    pass = false;
                    break;
                }
            }
            if (pass)
                codes[i] |= std::uint32_t(1) << j;
        }
    }
    compress_codes(codes);
    return codes;
}
void compress_codes(std::vector<std::uint32_t> &codes) {
    if (codes.empty())
        return;
    auto maximum = *std::max_element(codes.begin(), codes.end());
    constexpr auto missing = std::numeric_limits<std::uint32_t>::max();
    if (maximum < (1u << 20)) {
        std::vector<std::uint32_t> labels(std::size_t(maximum) + 1, missing);
        for (auto code : codes)
            labels[code] = 0;
        std::uint32_t next = 0;
        for (auto &label : labels)
            if (label != missing)
                label = next++;
        for (auto &code : codes)
            code = labels[code];
    } else {
        std::unordered_map<std::uint32_t, std::uint32_t> labels;
        for (auto code : codes)
            labels.try_emplace(code, 0);
        std::vector<std::uint32_t> distinct;
        distinct.reserve(labels.size());
        for (auto [code, label] : labels)
            distinct.push_back(code);
        std::sort(distinct.begin(), distinct.end());
        for (std::size_t i = 0; i < distinct.size(); ++i)
            labels[distinct[i]] = static_cast<std::uint32_t>(i);
        for (auto &code : codes)
            code = labels.at(code);
    }
}

Matrix key_profiles(std::span<const Key> keys, std::span<const Key> rows, const Matrix &columns,
                    std::vector<double> &degree) {
    if (columns.rows != rows.size())
        throw std::invalid_argument("Source length mismatch");
    degree.assign(keys.size(), 0);
    std::vector<std::size_t> index(rows.size());
    for (std::size_t i = 0; i < rows.size(); ++i) {
        auto it = std::lower_bound(keys.begin(), keys.end(), rows[i]);
        if (it == keys.end() || *it != rows[i])
            throw std::invalid_argument("Unknown key");
        index[i] = it - keys.begin();
        ++degree[index[i]];
    }
    std::vector<std::vector<double>> edges(columns.cols);
    std::vector<std::size_t> offsets{0};
    for (std::size_t j = 0; j < columns.cols; ++j) {
        std::vector<double> v(rows.size());
        for (std::size_t i = 0; i < rows.size(); ++i)
            v[i] = columns(i, j);
        edges[j] = quantile_edges(v);
        offsets.push_back(offsets.back() + edges[j].size() + 2);
    }
    Matrix p{keys.size(), offsets.back(), std::vector<double>(keys.size() * offsets.back())};
    for (std::size_t i = 0; i < rows.size(); ++i)
        for (std::size_t j = 0; j < columns.cols; ++j) {
            auto &e = edges[j];
            double v = columns(i, j);
            auto code = std::isfinite(v)
                            ? (std::size_t)(std::lower_bound(e.begin(), e.end(), v) - e.begin())
                            : e.size() + 1;
            ++p(index[i], offsets[j] + code);
        }
    return p;
}

// Read typed source columns directly. Quantile selection and histogram filling
// share a single scratch column; no full row-major source-context copy is made.
Matrix column_profiles(std::span<const std::uint32_t> indices, std::span<const std::size_t> rows,
                       std::span<const Column *const> attributes, std::size_t key_count) {
    if (indices.size() != rows.size())
        throw std::invalid_argument("Profile index mismatch");
    if (!indices.empty() && *std::max_element(indices.begin(), indices.end()) >= key_count)
        throw std::invalid_argument("Profile key index out of range");
    const auto last_row = rows.empty() ? 0 : *std::max_element(rows.begin(), rows.end());
    for (auto column : attributes)
        if ((!rows.empty() && last_row >= column->size()) || column->valid.size() != column->size())
            throw std::invalid_argument("Profile source row out of range");
    std::vector<std::vector<double>> edges;
    std::vector<std::size_t> offsets{0};
    std::vector<double> values(rows.size());
    for (auto column : attributes) {
        std::visit(
            [&](const auto &source) {
                for (std::size_t i = 0; i < rows.size(); ++i)
                    values[i] = column->valid[rows[i]] ? double(source[rows[i]]) : NAN;
            },
            column->values);
        edges.push_back(quantile_edges(values));
        offsets.push_back(offsets.back() + edges.back().size() + 2);
    }
    Matrix result{key_count, offsets.back(), std::vector<double>(key_count * offsets.back())};
    for (std::size_t j = 0; j < attributes.size(); ++j) {
        auto column = attributes[j];
        const auto &e = edges[j];
        std::visit(
            [&](const auto &source) {
                for (std::size_t i = 0; i < rows.size(); ++i) {
                    auto row = rows[i];
                    auto v = column->valid[row] ? double(source[row]) : NAN;
                    auto code =
                        std::isfinite(v)
                            ? std::size_t(std::lower_bound(e.begin(), e.end(), v) - e.begin())
                            : e.size() + 1;
                    ++result(indices[i], offsets[j] + code);
                }
            },
            column->values);
    }
    return result;
}

} // namespace cardest
