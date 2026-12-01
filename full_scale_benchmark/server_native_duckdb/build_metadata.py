"""Record current Linux binary and exact shipped injection source hashes."""
import json
import platform
import subprocess
from protocol import ROOT, HERE, sha, save, audit


if __name__ == '__main__':
    manifest = json.loads((HERE / 'manifest.json').read_text())
    audit(manifest)
    library = ROOT / '.server/duckdb-build/src/libduckdb.so'
    save(library.parent / 'build_manifest.json', dict(duckdb_version='v1.4.5',
        library_sha256=sha(library), source_archive=manifest['duckdb_source'],
        integration_sources=manifest['integration_sources'], platform=platform.platform(),
        compiler=subprocess.check_output(['c++', '--version'], text=True),
        standalone_postgres_version=subprocess.check_output([str(ROOT / '.server/postgres16/bin/postgres'), '--version'], text=True),
        standalone_postgres_binary_sha256=sha(ROOT / '.server/postgres16/bin/postgres'),
        standalone_postgres_source_checksum_file=(ROOT / '.server/postgres16-download/postgresql-16.15.tar.bz2.sha256').read_text(),
        additional_postgres_version=subprocess.check_output([str(ROOT / '.server/postgres19/bin/postgres'), '--version'], text=True),
        additional_postgres_binary_sha256=sha(ROOT / '.server/postgres19/bin/postgres'),
        additional_postgres_source_checksum_file=(ROOT / '.server/postgres19-download/postgresql-19.0.tar.bz2.sha256').read_text(),
        flags='Release -O2 -DNDEBUG; patched native optimizer; all regular optimizer passes enabled'))
