// Thin array/file ABI for parity tests and benchmarks. Algorithms live in the
// C++ library; the bridge never calls Python or uses expected answers to fit.
#include "cardest/advanced.hpp"
#include "cardest/numerics.hpp"
#include "cardest_native_export.h"
#include "cardest/fast_estimator.hpp"
#include "cardest/synopsis_io.hpp"
#include <algorithm>
#include <chrono>
#include <fstream>
#include <iomanip>
#include <string>
#include <sstream>
namespace {
thread_local std::string error;
template <class F> int guard(F f) {
    try {
        f();
        error.clear();
        return 0;
    } catch (const std::exception &e) {
        error = e.what();
        return 1;
    }
}
cardest::Matrix matrix(const double *p, std::size_t n, std::size_t d) {
    return {n, d, std::vector<double>(p, p + n * d)};
}
using Clock = std::chrono::steady_clock;
struct InferenceSession {
    cardest::Synopsis synopsis;
    cardest::FastEstimator engine;
    explicit InferenceSession(const char *path)
        : synopsis(cardest::SynopsisIO::load(std::filesystem::u8path(path))), engine(synopsis) {}
};
double seconds(Clock::time_point t) {
    return std::chrono::duration<double>(Clock::now() - t).count();
}
} // namespace
extern "C" {
// Persistent synopsis for online optimizer calls. Query parsing, plan construction
// and evaluation all run in C++; no Python estimates or precomputed answers.
CARDEST_NATIVE_EXPORT int ce_session_open(const char *path, void **session) {
    return guard([&] {
        if (!path || !session) throw std::invalid_argument("Null synopsis path/output handle");
        *session = nullptr;
        *session = new InferenceSession(path);
    });
}
// Untimed diagnostic: distinguish successful fallback estimates from factors
// actually served by conditional summaries. Does not cache answers or plans.
CARDEST_NATIVE_EXPORT int ce_session_summary_coverage(void *session, const char *query,
                                                      std::size_t *covered, std::size_t *atoms) {
    return guard([&] {
        if (!session || !query || !covered || !atoms) throw std::invalid_argument("Null coverage argument");
        auto &state = *static_cast<InferenceSession *>(session);
        std::istringstream input(query);
        auto plan = state.engine.prepare(cardest::read_query(input));
        *atoms = plan.query.atoms.size();
        *covered = 0;
        if (plan.dense) for (const auto &atom : plan.atoms) *covered += atom.conditional != nullptr;
    });
}
CARDEST_NATIVE_EXPORT void ce_session_close(void *session) {
    delete static_cast<InferenceSession *>(session);
}
CARDEST_NATIVE_EXPORT int ce_session_estimate(void *session, const char *query,
                                            double *estimate, std::size_t *cache_bytes) {
    return guard([&] {
        if (!session || !query || !estimate || !cache_bytes)
            throw std::invalid_argument("Null inference session/query/output");
        auto &state = *static_cast<InferenceSession *>(session);
        std::istringstream input(query);
        auto plan = state.engine.prepare(cardest::read_query(input));
        *estimate = plan.evaluate();
        *cache_bytes = state.engine.encoded_bytes();
    });
}
CARDEST_NATIVE_EXPORT const char *ce_backend() { return cardest::numerics::backend_name(); }
CARDEST_NATIVE_EXPORT const char *ce_error() {
    return error.c_str();
}
CARDEST_NATIVE_EXPORT int ce_profiles(const std::int64_t *keys, std::size_t nk, const std::int64_t *rows, std::size_t nr,
                const double *columns, std::size_t nc, double *degree, double *output,
                std::size_t *width) {
    return guard([&] {
        std::vector<double> d;
        auto p = cardest::key_profiles({keys, nk}, {rows, nr}, matrix(columns, nr, nc), d);
        std::copy(d.begin(), d.end(), degree);
        std::copy(p.values.begin(), p.values.end(), output);
        *width = p.cols;
    });
}
CARDEST_NATIVE_EXPORT int ce_context(const double *values, std::size_t n, std::size_t p, std::uint32_t *codes) {
    return guard([&] {
        auto c = cardest::context_categories(matrix(values, n, p));
        std::copy(c.begin(), c.end(), codes);
    });
}
CARDEST_NATIVE_EXPORT int ce_workload(const double *values, std::size_t n, std::size_t p, const std::size_t *columns,
                const std::size_t *ops, const double *literals, const std::size_t *offsets,
                std::size_t groups, std::uint32_t *codes) {
    return guard([&] {
        std::vector<std::vector<cardest::NumericPredicate>> predicates(groups);
        for (std::size_t g = 0; g < groups; ++g)
            for (std::size_t i = offsets[g]; i < offsets[g + 1]; ++i)
                predicates[g].push_back({columns[i], ops[i], literals[i]});
        auto c = cardest::workload_context(matrix(values, n, p), predicates);
        std::copy(c.begin(), c.end(), codes);
    });
}
CARDEST_NATIVE_EXPORT int ce_fit(const double *degrees, const double *contexts, std::size_t n, std::size_t d,
           std::size_t p, const std::size_t *options, std::uint32_t *labels, double *projection,
           double *centers) {
    return guard([&] {
        cardest::SpectralOptions o;
        o.blocks = options[0];
        o.rank = options[1];
        o.fit_rows = options[2];
        o.iterations = options[3];
        o.preserve_degrees = options[4];
        o.protect_heavy = options[5];
        auto result =
            cardest::SpectralPartitioner{}.fit(matrix(degrees, n, d), matrix(contexts, n, p), o);
        std::copy(result.labels.begin(), result.labels.end(), labels);
        std::copy(result.model.projection.values.begin(), result.model.projection.values.end(),
                  projection);
        std::copy(result.model.centers.values.begin(), result.model.centers.values.end(), centers);
    });
}
CARDEST_NATIVE_EXPORT int ce_assign(const double *degrees, const double *contexts, std::size_t n, std::size_t d,
              std::size_t p, const double *projection, std::size_t rank, const double *centers,
              std::size_t clusters, std::size_t preserve, std::size_t heavy, std::uint32_t *labels,
              std::size_t raw, const std::size_t *override_rows,
              const std::uint32_t *override_labels, std::size_t overrides) {
    return guard([&] {
        cardest::SpectralModel m{matrix(projection, p + d, rank),
                                 matrix(centers, clusters, rank + (preserve ? d : 0)),
                                 bool(preserve), heavy};
        for (std::size_t i = 0; i < overrides; ++i)
            m.label_overrides.emplace_back(override_rows[i], override_labels[i]);
        auto l = raw ? cardest::SpectralPartitioner{}.raw_assign(matrix(degrees, n, d),
                                                                 matrix(contexts, n, p), m)
                     : cardest::SpectralPartitioner{}.assign(matrix(degrees, n, d),
                                                             matrix(contexts, n, p), m);
        std::copy(l.begin(), l.end(), labels);
    });
}
CARDEST_NATIVE_EXPORT int ce_sample(const std::int32_t *blocks, std::size_t n, std::size_t p,
              const std::uint32_t *context, std::size_t budget, std::uint64_t seed,
              std::size_t uniform, std::size_t *rows, double *weights, std::size_t *labels,
              std::size_t *counts, std::size_t *take, std::size_t *groups, std::size_t *shift) {
    return guard([&] {
        cardest::SamplingPlan plan;
        if (uniform || budget >= n) {
            plan.counts = {n};
            plan.take = {std::min(budget, n)};
            plan.offsets = {0, n};
            plan.order.resize(n);
            for (std::size_t i = 0; i < n; ++i)
                plan.order[i] = i;
        } else
            plan = cardest::plan_sample({blocks, n * p}, n, p, {context, n}, budget);
        auto selected = cardest::draw_sample(plan, seed);
        std::copy(selected.rows.begin(), selected.rows.end(), rows);
        std::copy(selected.weights.begin(), selected.weights.end(), weights);
        for (std::size_t g = 0; g < plan.counts.size(); ++g)
            for (std::size_t i = plan.offsets[g]; i < plan.offsets[g + 1]; ++i)
                labels[plan.order[i]] = g;
        std::copy(plan.counts.begin(), plan.counts.end(), counts);
        std::copy(plan.take.begin(), plan.take.end(), take);
        *groups = plan.counts.size();
        *shift = plan.coarsening_shift;
    });
}
CARDEST_NATIVE_EXPORT int ce_allocate(const std::size_t *counts, std::size_t n, std::size_t budget, std::size_t policy,
                std::size_t *take) {
    return guard([&] {
        auto result = cardest::allocate_sample({counts, n}, budget,
                                               policy ? cardest::Allocation::SquareRoot
                                                      : cardest::Allocation::Proportional);
        std::copy(result.begin(), result.end(), take);
    });
}
CARDEST_NATIVE_EXPORT int ce_inference(const char *synopsis_path, const char *queries_path, std::size_t repeats,
                 double *estimates, double *times, double *setup, std::size_t *cache_bytes) {
    return guard([&] {
        auto synopsis = cardest::SynopsisIO::load(std::filesystem::u8path(synopsis_path));
        std::ifstream input(std::filesystem::u8path(queries_path));
        std::string magic;
        std::size_t count;
        if (!(input >> magic >> count) || magic != "CARDEST_QUERIES_V1")
            throw std::invalid_argument("Invalid queries");
        std::vector<cardest::PreparedQuery> queries;
        std::vector<cardest::InferenceConfig> configs;
        for (std::size_t i = 0; i < count; ++i) {
            std::string id;
            int mode;
            double expected;
            input >> std::quoted(id) >> mode >> expected;
            queries.push_back(cardest::read_query(input));
            cardest::InferenceConfig c;
            c.key_resolution =
                mode ? cardest::KeyResolution::ExactValue : cardest::KeyResolution::PartitionBlock;
            configs.push_back(c);
        }
        auto start = Clock::now();
        cardest::FastEstimator engine(synopsis);
        std::vector<cardest::FastEstimator::Plan> plans;
        for (std::size_t i = 0; i < count; ++i)
            plans.push_back(engine.prepare(queries[i], configs[i]));
        *setup = seconds(start);
        *cache_bytes = engine.encoded_bytes();
        for (int warm = 0; warm < 2; ++warm)
            for (auto &plan : plans)
                plan.evaluate();
        for (std::size_t repeat = 0; repeat < repeats; ++repeat)
            for (std::size_t i = 0; i < count; ++i) {
                start = Clock::now();
                estimates[i] = plans[i].evaluate();
                times[repeat * count + i] = seconds(start);
            }
    });
}
}
