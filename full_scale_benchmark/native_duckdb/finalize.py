"""Wait for the authorized serial runs, merge corrections, and audit evidence."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import sys
import time


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input', type=Path, required=True)
    p.add_argument('--corrections', type=Path, required=True)
    a = p.parse_args()
    a.input, a.corrections = a.input.resolve(), a.corrections.resolve()
    for root in (a.input, a.corrections):
        while True:
            try:
                manifest = json.loads((root / 'campaign.json').read_text())
                if manifest['status'] != 'running':
                    break
            except (FileNotFoundError, json.JSONDecodeError):
                pass
            time.sleep(5)
    here = Path(__file__).resolve().parent
    jobs = []
    for script, arguments in [('merge_corrections.py', ['--input', str(a.input), '--corrections', str(a.corrections)]),
                              ('audit_matrix.py', ['--input', str(a.input)])]:
        command = [sys.executable, str(here / script), *arguments]
        with (a.input / (script + '.log')).open('w') as log:
            result = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT)
        jobs.append(dict(command=command, exit_code=result.returncode))
        if result.returncode:
            break
    record = dict(status='passed' if all(j['exit_code'] == 0 for j in jobs) else 'needs_attention',
                  completed_utc=datetime.now(timezone.utc).isoformat(), jobs=jobs)
    (a.input / 'finalization.json').write_text(json.dumps(record, indent=2) + '\n')
    print(record['status'], flush=True)
    raise SystemExit(record['status'] != 'passed')


if __name__ == '__main__':
    main()
