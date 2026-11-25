// Diagnostic bridge: evaluate exact block factors with the existing evaluator.
// No partition fitting, predicate evaluation or sampling takes place here.
#include "cardest/factor.hpp"
#include <algorithm>
#include <exception>
#include <string>
#include <memory>
namespace {
thread_local std::string error;
struct State {std::vector<cardest::Factor> factors;};
}
extern "C" {
const char *exact_error() {return error.c_str();}
int exact_prepare(std::size_t n, const std::size_t *scopes, const std::size_t *variables,
                  const std::size_t *entries, const std::size_t *key_offsets,
                  const cardest::Key *keys, const double *values, void **output) {
    try {
        auto state=std::make_unique<State>();
        for(std::size_t f=0;f<n;++f) {
            cardest::Factor factor;
            factor.variables.assign(variables+scopes[f],variables+scopes[f+1]);
            const auto d=factor.variables.size();
            for(auto e=entries[f];e<entries[f+1];++e) {
                auto start=keys+key_offsets[f]+(e-entries[f])*d;
                factor.entries.emplace(std::vector<cardest::Key>(start,start+d),values[e]);
            }
            state->factors.push_back(std::move(factor));
        }
        *output=state.release();return 0;
    } catch(const std::exception &e) {error=e.what();return 1;}
}
int exact_evaluate(void *handle,double *output) {
    try {
        cardest::InferenceConfig config;config.max_factor_entries=1000000;
        *output=cardest::FactorEvaluator{}.evaluate(static_cast<State*>(handle)->factors,config);
        return 0;
    } catch(const std::exception &e) {error=e.what();return 1;}
}
void exact_close(void *handle) {delete static_cast<State*>(handle);}
}
