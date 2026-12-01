#!/usr/bin/env bash
# Ordinary user, fresh Ubuntu x86_64. This builds tools, not benchmark models.
set -euo pipefail
cd "$(dirname "$0")/../.."
TASK_ROOT="$PWD"
if [[ "$(uname -s)" != Linux || "$(uname -m)" != x86_64 ]]; then
  echo 'Ubuntu Linux x86_64 is required.' >&2; exit 1
fi
mkdir -p .server cpp/benchmarks cpp/fixtures
exec > >(tee -a .server/native-setup.log) 2>&1
python3 full_scale_benchmark/server_native_duckdb/runner.py audit
sudo apt-get update
sudo apt-get install -y build-essential cmake ninja-build git curl bison flex libreadline-dev zlib1g-dev libssl-dev libhdf5-dev libffi-dev libbz2-dev liblzma-dev libsqlite3-dev python3-venv python3-dev pkg-config libopenblas-dev liblapack-dev tmux
dpkg-query -W > .server/installed-os-packages.txt
python3 -m venv .server/bootstrap
.server/bootstrap/bin/pip install 'uv==0.9.5'
TASK_UV="$TASK_ROOT/.server/bootstrap/bin/uv"
"$TASK_UV" python install 3.9.23 3.12.11
if [[ ! -x .server/legacy/bin/python ]]; then "$TASK_UV" venv --python 3.9.23 .server/legacy; fi
if [[ ! -x .server/statistics/bin/python ]]; then "$TASK_UV" venv --python 3.12.11 .server/statistics; fi
# pomegranate's metadata compilation cimports SciPy's BLAS declarations.
# Install the same locked SciPy before resolving its source build.
"$TASK_UV" pip install --python .server/legacy/bin/python 'pip==25.2' 'setuptools==75.8.0' 'wheel==0.45.1' 'Cython==0.29.37' 'numpy==1.23.5' 'scipy==1.10.1'
# SPFlow 0.0.40's old metadata pins SciPy 1.2 and unused GUI packages. The
# preserved working environment uses the explicit lock's SciPy/scikit-learn.
python3 - <<'PY'
from pathlib import Path
source=Path('full_scale_benchmark/server/locks/legacy.txt').read_text().splitlines()
Path('.server/legacy-without-spflow.txt').write_text('\n'.join(x for x in source if x != 'spflow==0.0.40')+'\n')
PY
"$TASK_UV" pip install --python .server/legacy/bin/python --no-build-isolation -r .server/legacy-without-spflow.txt
"$TASK_UV" pip install --python .server/legacy/bin/python --no-deps 'spflow==0.0.40'
"$TASK_UV" pip install --python .server/statistics/bin/python -r full_scale_benchmark/server/locks/statistics.txt
"$TASK_UV" pip install --python .server/legacy/bin/python --target full_scale_benchmark/reproduction/deps_factorjoin --no-deps 'pomegranate==1.1.2' 'apricot-select==0.6.1'
.server/legacy/bin/python full_scale_benchmark/server/setup_sources.py
# PRICE retains its pinned PilotScope PostgreSQL 13.1 fork. The standalone
# native PostgreSQL estimator and JOB sample transport use the paper's 16.15.
if [[ ! -x .server/postgres16/bin/postgres ]]; then
  mkdir -p .server/postgres16-download
  (
    cd .server/postgres16-download
    curl --fail --location --proto '=https' --retry 3 -O https://ftp.postgresql.org/pub/source/v16.15/postgresql-16.15.tar.bz2
    curl --fail --location --proto '=https' --retry 3 -O https://ftp.postgresql.org/pub/source/v16.15/postgresql-16.15.tar.bz2.sha256
    sha256sum -c postgresql-16.15.tar.bz2.sha256
    tar -xjf postgresql-16.15.tar.bz2
    cd postgresql-16.15
    ./configure --prefix="$TASK_ROOT/.server/postgres16" --without-readline --without-zlib --without-icu
    make -j8
    make install
  )
fi
.server/postgres16/bin/postgres --version | tee .server/postgres16-version.txt
grep -q '16.15' .server/postgres16-version.txt
if [[ ! -x .server/postgres19/bin/postgres ]]; then
  mkdir -p .server/postgres19-download
  (
    cd .server/postgres19-download
    curl --fail --location --proto '=https' --retry 3 -O https://ftp.postgresql.org/pub/source/v19.0/postgresql-19.0.tar.bz2
    curl --fail --location --proto '=https' --retry 3 -O https://ftp.postgresql.org/pub/source/v19.0/postgresql-19.0.tar.bz2.sha256
    sha256sum -c postgresql-19.0.tar.bz2.sha256
    tar -xjf postgresql-19.0.tar.bz2
    cd postgresql-19.0
    ./configure --prefix="$TASK_ROOT/.server/postgres19" --without-readline --without-zlib --without-icu
    make -j8
    make install
  )
fi
.server/postgres19/bin/postgres --version | tee .server/postgres19-version.txt
grep -q '19.0' .server/postgres19-version.txt
cmake -S cpp -B .server/build -DCMAKE_BUILD_TYPE=Release -DCARDEST_NATIVE_ARCH=OFF -DCARDEST_FETCH_EIGEN=OFF -DCMAKE_DISABLE_FIND_PACKAGE_Eigen3=ON -DCARDEST_EIGEN_INCLUDE_DIR="$TASK_ROOT/cpp/dependencies/eigen-3.4.0"
cmake --build .server/build --parallel 8
ctest --test-dir .server/build --output-on-failure
if [[ ! -e .server/duckdb-source ]]; then
  mkdir .server/duckdb-source
  tar -xzf full_scale_benchmark/server_native_duckdb/sources/duckdb-v1.4.5.tar.gz -C .server/duckdb-source --strip-components=1
  # Apply the shipped immutable patch; do not regenerate or overwrite its bytes.
  git -C .server/duckdb-source apply "$TASK_ROOT/full_scale_benchmark/native_duckdb/duckdb-v1.4.5.patch"
fi
cmake -S .server/duckdb-source -B .server/duckdb-build -G Ninja -DCMAKE_BUILD_TYPE=Release -DBUILD_UNITTESTS=OFF -DBUILD_SHELL=OFF -DSKIP_EXTENSIONS=parquet -DOVERRIDE_GIT_DESCRIBE=v1.4.5 -DCMAKE_CXX_FLAGS_RELEASE='-O2 -DNDEBUG'
cmake --build .server/duckdb-build --target duckdb --parallel 8
export CARDEST_BUILD_DIR="$TASK_ROOT/.server/build"
export CARDEST_REPRO_CONFIG="$TASK_ROOT/.server/reproduction.json"
export CARDEST_NATIVE_DUCKDB_LIBRARY="$TASK_ROOT/.server/duckdb-build/src/libduckdb.so"
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMBA_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1 PYTHONHASHSEED=0
.server/legacy/bin/python full_scale_benchmark/native_duckdb/test_injection.py
.server/legacy/bin/python full_scale_benchmark/native_duckdb/test_indexed_executor.py
.server/legacy/bin/python -m unittest discover -s full_scale_benchmark/server_native_duckdb -p 'test_*.py' -v
"$TASK_UV" pip freeze --python .server/legacy/bin/python > .server/installed-legacy.txt
"$TASK_UV" pip freeze --python .server/statistics/bin/python > .server/installed-statistics.txt
.server/legacy/bin/python full_scale_benchmark/server_native_duckdb/build_metadata.py
.server/legacy/bin/python full_scale_benchmark/server_native_duckdb/runner.py audit
echo 'Setup and tiny integration checks finished. Run smoke.sh, then run.sh.'
