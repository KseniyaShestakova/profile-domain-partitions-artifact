#!/usr/bin/env bash
# Run as an ordinary user on a fresh Ubuntu x86-64 checkout. No benchmarks run.
set -euo pipefail
cd "$(dirname "$0")/../.."
ROOT="$PWD"
if [[ "$(uname -s)" != Linux || "$(uname -m)" != x86_64 ]]; then
  echo 'This installer targets Ubuntu Linux x86-64.' >&2; exit 1
fi
mkdir -p .server
exec > >(tee -a .server/setup.log) 2>&1
sudo apt-get update
sudo apt-get install -y build-essential cmake git curl bison flex libreadline-dev zlib1g-dev libssl-dev libhdf5-dev libffi-dev libbz2-dev liblzma-dev libsqlite3-dev python3-venv python3-dev pkg-config libopenblas-dev liblapack-dev libeigen3-dev
dpkg-query -W > .server/installed-os-packages.txt
python3 -m venv .server/bootstrap
.server/bootstrap/bin/pip install 'uv==0.9.5'
UV="$ROOT/.server/bootstrap/bin/uv"
"$UV" python install 3.9.23 3.12.11
"$UV" venv --python 3.9.23 .server/legacy
"$UV" venv --python 3.12.11 .server/statistics
# Separate dependency environments retain incompatible DuckDB/pandas/pomegranate versions.
"$UV" pip install --python .server/legacy/bin/python 'pip==25.2' 'setuptools==75.8.0' 'wheel==0.45.1' 'Cython==0.29.37' 'numpy==1.23.5'
"$UV" pip install --python .server/legacy/bin/python --no-build-isolation -r full_scale_benchmark/server/locks/legacy.txt
"$UV" pip install --python .server/statistics/bin/python -r full_scale_benchmark/server/locks/statistics.txt
"$UV" pip install --python .server/legacy/bin/python --target full_scale_benchmark/reproduction/deps_factorjoin --no-deps 'pomegranate==1.1.2' 'apricot-select==0.6.1'
# Never copy macOS site-packages, virtualenvs or built binaries onto this host.
.server/legacy/bin/python full_scale_benchmark/server/setup_sources.py
.server/legacy/bin/python full_scale_benchmark/reproduction/validate_tkhist.py --parity-only --output .server/tkhist-validation
cmake -S cpp -B .server/build -DCMAKE_BUILD_TYPE=Release -DCARDEST_NATIVE_ARCH=OFF -DCARDEST_FETCH_EIGEN=OFF -DCMAKE_DISABLE_FIND_PACKAGE_Eigen3=ON -DCARDEST_EIGEN_INCLUDE_DIR="$ROOT/cpp/dependencies/eigen-3.4.0"
cmake --build .server/build --parallel 4
ctest --test-dir .server/build --output-on-failure
"$UV" pip freeze --python .server/legacy/bin/python > .server/installed-legacy.txt
"$UV" pip freeze --python .server/statistics/bin/python > .server/installed-statistics.txt
.server/legacy/bin/python full_scale_benchmark/server/runner.py audit
printf '%s\n' 'Setup finished. No experiments have been started.'
