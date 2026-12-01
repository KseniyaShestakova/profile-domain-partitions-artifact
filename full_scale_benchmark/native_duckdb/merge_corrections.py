"""Select a separately recorded adapter-correction cohort; preserve every attempt."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from run_matrix import report


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input', type=Path, required=True)
    p.add_argument('--corrections', type=Path, required=True)
    a = p.parse_args()
    primary_path, correction_path = a.input / 'campaign.json', a.corrections / 'campaign.json'
    primary, correction = json.loads(primary_path.read_text()), json.loads(correction_path.read_text())
    if primary['status'] == 'running' or correction['status'] == 'running':
        raise RuntimeError('Do not change selection while a campaign is running')
    if primary['library_sha256'] != correction['library_sha256']:
        raise ValueError('Correction uses a different native engine')
    backup = a.input / ('campaign.before_' + a.corrections.name + '.json')
    if not backup.exists():
        backup.write_bytes(primary_path.read_bytes())
    corrections = {(j['dataset'], j['method']): j for j in correction['jobs']}
    changed = []
    for i, old in enumerate(primary['jobs']):
        key = old['dataset'], old['method']
        if key not in corrections:
            continue
        new = dict(corrections[key])
        if Path(old['result']).resolve() == Path(new['result']).resolve():
            continue
        new['previous_attempts'] = [*old.get('previous_attempts', []),
            dict(result=old['result'], result_sha256=sha(old['result']), status=old['status'])]
        new['selection_reason'] = 'Declared adapter correction: equivalent unfiltered PK bridge after verified complete FK inclusion and PK uniqueness; all corrected attempts selected independently of timing'
        primary['jobs'][i] = new
        changed.append(key)
    if changed:
        primary.setdefault('correction_cohorts', []).append(dict(source=str(correction_path.resolve()),
            sha256=sha(correction_path), selected=changed, selection_rule='Adapter correctness; no speed-based selection'))
    primary['status'] = 'complete_with_explicit_coverage'
    primary_path.write_text(json.dumps(primary, indent=2) + '\n')
    report(a.input)
    print('Selected corrected rows:', changed)


if __name__ == '__main__':
    main()
