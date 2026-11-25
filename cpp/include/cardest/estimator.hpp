#pragma once
#include "factor.hpp"
namespace cardest {
class Estimator {
public:
    // Synopsis validation belongs at construction/load time, not per query.
    double estimate(const PreparedQuery&, const Synopsis&,
                    const InferenceConfig& = {}) const;
};
}
