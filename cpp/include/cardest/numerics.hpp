#pragma once
#include <cstddef>
#include <span>

namespace cardest::numerics {
const char *backend_name();
// Row-major matrices with explicit row strides, including padded output rows.
// C = alpha * op(A) * op(B). Dimensions/strides must fit the backend's int ABI.
void multiply(bool transpose_a, bool transpose_b, std::size_t m, std::size_t n, std::size_t k,
              double alpha, const double *a, std::size_t lda, const double *b, std::size_t ldb,
              double *c, std::size_t ldc);
// Lower triangle of a row-major symmetric matrix is input. On return, vectors
// overwrite the buffer in COLUMN-major order; eigenvalues are ascending.
void symmetric_eigen(std::span<double> matrix, std::size_t n, std::span<double> eigenvalues);
double minimum(std::span<const double> values);
} // namespace cardest::numerics
