"""Package and verify SKEW-2 after timed estimation has finished."""
import hashlib
import json
from pathlib import Path
import zipfile

import data
from validate_dataset import validate


def main():
    root=Path(__file__).resolve().parents[1]
    campaign=root/'skew2_study/results_20261126'
    audit=json.loads((campaign/'validation.json').read_text())
    assert audit['status']=='passed' and audit['models']==336
    assert json.loads((campaign/'statistics.json').read_text())['final']
    live_pidfiles=list(campaign.glob('seed*/*/attempt*/*_pgdata/postmaster.pid'))
    assert not live_pidfiles,live_pidfiles
    package=root/'datasets/SKEW-2'
    validate(package)
    result_path=root/'datasets/SKEW-2.validation.json'
    result=json.loads(result_path.read_text())
    archive=root/'datasets/SKEW-2.zip'
    with zipfile.ZipFile(archive,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as z:
        for p in sorted(package.rglob('*')):
            if p.is_file():z.write(p,p.relative_to(package.parent))
    with zipfile.ZipFile(archive) as z:
        assert z.testzip() is None
        for member in z.infolist():
            expected=package.parent/member.filename
            assert hashlib.sha256(z.read(member)).hexdigest()==data.sha(expected),member.filename
    result.update(archive_integrity='passed; all members match saved package',
                  archive_bytes=archive.stat().st_size,archive_sha256=data.sha(archive))
    data.save(result_path,result)
    # Read-only regression guard: preserve the previously frozen SKEW-1 package.
    old=root/'datasets/SKEW-1';checks=0
    for line in (old/'SHA256SUMS').read_text().splitlines():
        expected,name=line.split('  ',1)
        assert data.sha(old/name)==expected,name
        checks+=1
    old_validation=json.loads((root/'datasets/SKEW-1.validation.json').read_text())
    assert data.sha(old/'manifest.json')==old_validation['manifest_sha256']
    assert data.sha(root/'datasets/SKEW-1.zip')==old_validation['archive_sha256']
    data.save(campaign/'package_validation.json',dict(status='passed',skew2_validation=str(result_path),
        skew2_archive=str(archive),skew1_unchanged_checksum_files=checks,
        skew1_manifest_and_archive_unchanged=True,all_private_database_pidfiles_removed=True))
    print('PACKAGE_VALIDATED',json.dumps(result),flush=True)


if __name__=='__main__':main()
