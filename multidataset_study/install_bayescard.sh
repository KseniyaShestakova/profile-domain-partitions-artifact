#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
FJ_PYTHON=${FJ_PYTHON:-"$PWD/certification_50pct/fj-env/bin/python"}
BC_ENV=${BC_ENV:-"$PWD/multidataset_study/bc-env"}
if [[ ! -d multidataset_study/BayesCard ]]; then
 git clone https://github.com/wuziniu/BayesCard multidataset_study/BayesCard
fi
git -C multidataset_study/BayesCard checkout a6ca7e2c1450930ab17e40269d149e7abeb3fd52
uv venv --python "$FJ_PYTHON" "$BC_ENV"
fj_site=$("$FJ_PYTHON" -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')
bc_site=$("$BC_ENV/bin/python" -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')
printf '%s\n' "$fj_site" > "$bc_site/shared_fj.pth"
# Requires a C/C++ compiler. Reuse the pinned CPU-only FactorJoin dependencies.
uv pip install --python "$BC_ENV/bin/python" --no-deps numpy==1.23.5 Cython==0.29.37 setuptools==82.0.1 wheel==0.48.0 packaging==26.3 spflow==0.0.40 tables==3.8.0 numexpr==2.8.7 blosc2==2.0.0 py-cpuinfo==9.0.0 msgpack==1.0.8 PyYAML==6.0.3
uv pip install --python "$BC_ENV/bin/python" --no-deps --no-build-isolation pomegranate==0.14.9
"$BC_ENV/bin/python" -c 'import pomegranate,tables; assert pomegranate.__version__=="0.14.9"; print("BayesCard dependencies ready")'
