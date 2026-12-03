"""Check the complete paper sources and compile the technical report with Tectonic."""
import argparse
import datetime
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'docs/latex'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, value):
    path.write_text(json.dumps(value, indent=2) + '\n')


def check_sources():
    # Follow active TeX inputs only; commented-out supplemental tables are shipped
    # but do not form part of this technical report.
    seen = set()
    def require(name, suffix):
        path = SOURCE / name
        if not path.suffix:
            path = path.with_suffix(suffix)
        if not path.resolve().is_relative_to(SOURCE.resolve()) or not path.is_file():
            raise FileNotFoundError('Missing paper dependency: ' + str(path))
        return path
    def visit(path):
        if path in seen:
            return
        seen.add(path)
        text = re.sub(r'(?<!\\)%[^\n]*', '', path.read_text())
        for name in re.findall(r'\\(?:input|include)\s*\{([^}]+)\}', text):
            visit(require(name, '.tex'))
        for name in re.findall(r'\\includegraphics(?:\[[^]]*\])?\s*\{([^}]+)\}', text):
            seen.add(require(name, '.pdf'))
        for name in re.findall(r'\\bibliography\s*\{([^}]+)\}', text):
            for bib in name.split(','):
                seen.add(require(bib, '.bib'))
        for name in re.findall(r'\\bibliographystyle\s*\{([^}]+)\}', text):
            seen.add(require(name, '.bst'))
    visit(require('main.tex', '.tex'))
    for name in ('acmart.cls', 'pvldb.sty'):
        seen.add(require(name, ''))
    print('Verified', len(seen), 'local paper dependencies; none missing.')
    return seen


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--check', action='store_true', help='check local source dependencies without compiling')
    p.add_argument('--install', action='store_true', help='replace the technical report and update paper/release metadata')
    p.add_argument('--outdir', type=Path, default=ROOT / '.paper-build')
    a = p.parse_args()
    sources = check_sources()
    if a.check:
        return
    engine = shutil.which('tectonic')
    if engine is None:
        p.error('Install Tectonic and make it available on PATH.')
    output = a.outdir.resolve()
    output.mkdir(parents=True, exist_ok=True)
    command = [engine, '--untrusted', '--keep-logs', '--keep-intermediates',
               '--makefile-rules', str(output / 'dependencies.d'), '--outdir', str(output), 'main.tex']
    if sys.platform == 'darwin':
        command = ['/usr/bin/caffeinate', '-is', *command]
    with (output / 'compile.log').open('w') as log:
        result = subprocess.run(command, cwd=SOURCE, stdout=log, stderr=subprocess.STDOUT)
    if result.returncode:
        raise RuntimeError('Compilation failed; inspect ' + str(output / 'compile.log'))
    log = (output / 'main.log').read_text()
    blg = (output / 'main.blg').read_text()
    if re.search(r'(undefined references|undefined citations|Citation .+ undefined|Reference .+ undefined|Missing character:|LaTeX Error:|I couldn.t open)', log + '\n' + blg, re.I):
        raise RuntimeError('Unresolved dependency, character or reference in build logs.')
    pages = int(re.search(r'Output written on main\.xdv \((\d+) pages', log).group(1))
    receipt = dict(engine=subprocess.check_output([engine, '--version'], text=True).strip(),
                   pages=pages, pdf_sha256=sha(output / 'main.pdf'),
                   sources={str(s.relative_to(ROOT)): sha(s) for s in sorted(sources)},
                   missing_local_dependencies=[], unresolved_references=False)
    save(output / 'verification.json', receipt)
    if a.install:
        shutil.copy2(output / 'main.pdf', ROOT / 'docs/technical_report.pdf')
        path = ROOT / 'review/current_paper.json'
        paper = json.loads(path.read_text())
        if paper['sha256'] != receipt['pdf_sha256']:
            paper['previous_paper_sha256'] = paper['sha256']
        paper.update(sha256=receipt['pdf_sha256'], pages=pages,
                     checked=datetime.date.today().isoformat(),
                     source=str((SOURCE / 'main.tex').relative_to(ROOT)),
                     build_command='python3 scripts/build_paper.py --install')
        aux = (output / 'main.aux').read_text()
        proof_start = re.search(r'\\newlabel\{app:proofs\}\{\{A\}\{(\d+)\}', aux)
        references = re.search(r'\\contentsline \{section\}\{References\}\{(\d+)\}', aux)
        if proof_start and references:
            paper['proofs']['pages'] = list(range(int(proof_start.group(1)), int(references.group(1))))
        save(path, paper)
        save(ROOT / 'review/paper_build.json', receipt)
        manifest_path = ROOT / 'review/release_manifest.json'
        manifest = json.loads(manifest_path.read_text())
        names = {r['path'] for r in manifest['files']}
        names.update(str(p.relative_to(ROOT)) for p in SOURCE.rglob('*') if p.is_file())
        names.update(('scripts/build_paper.py', 'review/paper_build.json', 'review/paper_source.json'))
        manifest['files'] = [dict(path=name, bytes=(ROOT / name).stat().st_size, sha256=sha(ROOT / name))
                             for name in sorted(names) if (ROOT / name).is_file()]
        save(manifest_path, manifest)
    print('Compiled', pages, 'pages with no missing source files or unresolved references:', output / 'main.pdf')


if __name__ == '__main__':
    main()
