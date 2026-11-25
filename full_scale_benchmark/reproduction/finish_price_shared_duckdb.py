"""Audit PRICE and regenerate the selected manuscript. Run under the machine lock."""
import argparse
import subprocess
from repro_paths import ROOT, executable, location, configure


def main():
    configure()
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--skip-pdf', action='store_true', help='Generate tables and audits only')
    args = p.parse_args()
    rep = ROOT / 'full_scale_benchmark/reproduction'
    for script in ('audit_price_shared_parity.py', 'report_price_shared_duckdb.py', 'write_conditional_paper.py'):
        subprocess.run([executable('python'), str(rep / script)], cwd=ROOT, check=True)
    if args.skip_pdf:
        return
    location('qa_output').mkdir(parents=True, exist_ok=True)
    with (location('qa_output') / 'price_shared_duckdb_build.log').open('w') as log:
        subprocess.run([executable('tectonic'), '--keep-logs', '-o', str(location('paper_output')),
                        str(location('paper_output') / 'block_point_estimation.tex')],
                       cwd=ROOT, stdout=log, stderr=log, check=True)
    subprocess.run([executable('pdf_python'), str(rep / 'verify_cc_writeup.py')], cwd=ROOT, check=True)


if __name__ == '__main__':
    main()
