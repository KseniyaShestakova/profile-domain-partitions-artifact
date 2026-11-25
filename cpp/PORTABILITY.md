# Portable numerical backend

The library requires a 64-bit C++20 toolchain. Eigen provides CPU matrix products,
symmetric eigendecomposition and vector reductions without an external BLAS or
Apple dependency. Accelerate is also a CPU numerical library, not a GPU requirement.
The Accelerate backend has been removed. All builds now use Eigen directly.

To use Eigen on macOS, Linux or Windows, install Eigen >=3.4 or explicitly allow
CMake to download pinned Eigen 3.4.0:

```sh
cmake -S cpp -B cpp/build-portable -DCMAKE_BUILD_TYPE=Release -DCARDEST_FETCH_EIGEN=ON
cmake --build cpp/build-portable --config Release --parallel 2
ctest --test-dir cpp/build-portable -C Release --output-on-failure
```

On Windows use a 64-bit Visual Studio developer shell. Set CARDEST_BUILD_DIR to
cpp/build-portable for Python checks, then run `python cpp/tools/test_advanced.py`
with NumPy installed. The bridge finds Release executables and .dll, .so or .dylib
libraries. CARDEST_NATIVE_LIBRARY overrides the library path; CARDEST_DLL_DIRS
adds Windows dependency directories separated by semicolons.

For offline builds, CARDEST_EIGEN_INCLUDE_DIR can point to the directory containing
Eigen/Core. No external BLAS is linked. Eigen internal parallelism is disabled
so embedding applications do not acquire a hidden thread pool.
CARDEST_NATIVE_ARCH=ON enables local CPU tuning with GCC/Clang; MSVC users can set
CARDEST_MSVC_ARCH=AVX2 on suitable x64 CPUs. Such binaries are not universally
redistributable. Fast-math is not enabled.

## Validation and performance scope

Eigen on the local Mac passes all three native tests and the existing advanced
NumPy parity checks. CI is configured for macOS, Linux and Windows, but those remote
jobs have not yet been run. Native Linux/Windows performance has not been measured.

The [full dataset comparison](benchmarks/eigen_full/report.md) measures the Eigen-only
build against Python, including estimation quality.

Before removing Accelerate, a local synthetic spectral-fitting check (seed 71, 3 degree columns, K=64,
rank=16, five timed repetitions after warmup, thread environment limits of one)
gave these medians with existing Release builds:

| Keys | Context profile columns | Accelerate | Eigen | Eigen / Accelerate |
| --- | --- | --- | --- | --- |
| 10,000 | 27 | 21.45 ms | 26.60 ms | 1.24 |
| 100,000 | 54 | 84.88 ms | 115.42 ms | 1.36 |

These are preliminary synthetic partition-fitting times, not full preprocessing
or inference measurements. Profile construction, sampling and inference do not
call this backend. Their algorithms remain unchanged.

Different eigensolvers and floating-point reduction orders need not produce
bit-identical fitted partitions on every input, particularly with repeated
eigenvalues or near-tied assignments. Existing parity checks pass, but this is not
a universal guarantee. Reusing the same partitions and samples avoids this source
of variation when comparing inference across platforms.
