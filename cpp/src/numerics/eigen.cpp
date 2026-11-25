#include "cardest/numerics.hpp"
#include <Eigen/Core>
#include <Eigen/Eigenvalues>
#include <algorithm>
#include <climits>
#include <stdexcept>

static_assert(EIGEN_VERSION_AT_LEAST(3, 4, 0), "Eigen 3.4 or newer is required");
namespace cardest::numerics {
using RowMatrix = Eigen::Matrix<double, Eigen::Dynamic, Eigen::Dynamic, Eigen::RowMajor>;
using Input = Eigen::Map<const RowMatrix, Eigen::Unaligned, Eigen::OuterStride<>>;
using Output = Eigen::Map<RowMatrix, Eigen::Unaligned, Eigen::OuterStride<>>;
const char *backend_name() {
    return "Eigen";
}
void multiply(bool ta, bool tb, std::size_t m, std::size_t n, std::size_t k, double alpha,
              const double *a, std::size_t lda, const double *b, std::size_t ldb, double *c,
              std::size_t ldc) {
    if (m > INT_MAX || n > INT_MAX || k > INT_MAX || lda > INT_MAX || ldb > INT_MAX ||
        ldc > INT_MAX)
        throw std::length_error("Matrix exceeds supported integer dimensions");
    if (!m || !n)
        return;
    Input left(a, ta ? k : m, ta ? m : k, Eigen::OuterStride<>(lda));
    Input right(b, tb ? n : k, tb ? k : n, Eigen::OuterStride<>(ldb));
    Output output(c, m, n, Eigen::OuterStride<>(ldc));
    if (ta && tb)
        output.noalias() = alpha * left.transpose() * right.transpose();
    else if (ta)
        output.noalias() = alpha * left.transpose() * right;
    else if (tb)
        output.noalias() = alpha * left * right.transpose();
    else
        output.noalias() = alpha * left * right;
}
void symmetric_eigen(std::span<double> matrix, std::size_t n, std::span<double> values) {
    if (!n || n > INT_MAX || n > matrix.size() / n || matrix.size() != n * n || values.size() != n)
        throw std::invalid_argument("Invalid eigensystem dimensions");
    Eigen::Map<const RowMatrix> input(matrix.data(), n, n);
    // Materialize before overwriting input; do not assume an eigenvector basis
    // or signs are identical to another LAPACK/compiler implementation.
    Eigen::SelfAdjointEigenSolver<Eigen::MatrixXd> solver;
    solver.compute(input); // SelfAdjointEigenSolver reads only the lower triangle.
    if (solver.info() != Eigen::Success)
        throw std::runtime_error("Spectral eigensolver failed");
    std::copy_n(solver.eigenvalues().data(), n, values.data());
    std::copy_n(solver.eigenvectors().data(), matrix.size(), matrix.data());
}
double minimum(std::span<const double> values) {
    if (values.empty())
        throw std::invalid_argument("Empty minimum reduction");
    return Eigen::Map<const Eigen::VectorXd>(values.data(), values.size()).minCoeff();
}
} // namespace cardest::numerics
