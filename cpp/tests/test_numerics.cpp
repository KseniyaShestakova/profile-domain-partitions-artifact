#include "cardest/numerics.hpp"
#include <algorithm>
#include <cmath>
#include <iostream>
#include <stdexcept>
#include <vector>
using namespace cardest;
void close(double a, double b) {
    if (std::abs(a - b) > 1e-11 * std::max({1., std::abs(a), std::abs(b)}))
        throw std::runtime_error("Numerical backend mismatch");
}
int main() {
    try {
        for (bool ta : {false, true})
            for (bool tb : {false, true}) {
                const std::size_t m = 3, n = 5, k = 4;
                auto ar = ta ? k : m, ac = ta ? m : k, br = tb ? n : k, bc = tb ? k : n;
                auto lda = ac + 2, ldb = bc + 3, ldc = n + 4;
                std::vector<double> a(ar * lda), b(br * ldb), c(m * ldc, -777.);
                for (std::size_t i = 0; i < a.size(); ++i)
                    a[i] = double(int(i % 11) - 5) / 3;
                for (std::size_t i = 0; i < b.size(); ++i)
                    b[i] = double(int(i % 7) - 3) / 2;
                numerics::multiply(ta, tb, m, n, k, -2, a.data(), lda, b.data(), ldb, c.data(),
                                   ldc);
                for (std::size_t i = 0; i < m; ++i) {
                    for (std::size_t j = 0; j < n; ++j) {
                        double expected = 0;
                        for (std::size_t p = 0; p < k; ++p)
                            expected += -2 * (ta ? a[p * lda + i] : a[i * lda + p]) *
                                        (tb ? b[j * ldb + p] : b[p * ldb + j]);
                        close(c[i * ldc + j], expected);
                    }
                    for (std::size_t j = n; j < ldc; ++j)
                        close(c[i * ldc + j], -777.);
                }
            }
        // Upper triangle deliberately disagrees; only the lower triangle is input.
        std::vector<double> a{2, 900, 900, -1, 2, 900, 0, -1, 2},
            original{2, -1, 0, -1, 2, -1, 0, -1, 2}, values(3);
        numerics::symmetric_eigen(a, 3, values);
        if (!std::is_sorted(values.begin(), values.end()))
            throw std::runtime_error("Eigenvalue order");
        for (std::size_t b = 0; b < 3; ++b) {
            for (std::size_t i = 0; i < 3; ++i) {
                double product = 0;
                for (std::size_t j = 0; j < 3; ++j)
                    product += original[i * 3 + j] * a[b * 3 + j];
                close(product, values[b] * a[b * 3 + i]);
            }
            for (std::size_t c = 0; c < 3; ++c) {
                double dot = 0;
                for (std::size_t i = 0; i < 3; ++i)
                    dot += a[b * 3 + i] * a[c * 3 + i];
                close(dot, b == c ? 1 : 0);
            }
        }
        for (std::size_t n : {1, 3, 8, 65}) {
            std::vector<double> v(n, 3.);
            v[n / 2] = -5.;
            close(numerics::minimum(v), -5.);
        }
        std::cout << numerics::backend_name() << ": numerical backend tests passed\n";
    } catch (const std::exception &e) {
        std::cerr << e.what() << '\n';
        return 1;
    }
}
