"""Verify that the table relocation preserves every displayed measurement."""
import argparse
import hashlib
import json
import re
from pathlib import Path
from pypdf import PdfReader
from move_tpc_tables_to_appendix import OUT, BEFORE, REAL, TPC, LABELS, table_block, accuracy_groups


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def dataset_rows(block):
    return {line.split(' & ')[0]: [v.strip() for v in line.removesuffix(r' \\').split(' & ')[1:]]
        for line in block.splitlines() if any(line.startswith(label + ' & ') for label in LABELS.values())}


def prep_rows(text, width):
    result = {}
    for line in text.splitlines():
        values = [v.strip() for v in line.removesuffix(r' \\').split(' & ')]
        if len(values) == width and values[0] not in ('Method', ''):
            result[values[0]] = values[1:]
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--values-only', action='store_true')
    args = parser.parse_args()
    policy = json.loads((OUT / 'tpc_appendix_policy.json').read_text())
    for name, digest in policy['before_sources'].items():
        assert sha(BEFORE / name) == digest
    main = (OUT / 'main.tex').read_text()
    original = (BEFORE / 'main.tex').read_text()
    appendix = (OUT / 'tpc_tables.tex').read_text()
    checked = 0
    for label in ('data', 'ablation'):
        before = dataset_rows(table_block(original, 'tab:' + label))
        real = dataset_rows(table_block(main, 'tab:' + label))
        tpc = dataset_rows(table_block(appendix, 'tab:tpc-' + label))
        assert set(real) == {LABELS[ds] for ds in REAL}
        assert set(tpc) == {LABELS[ds] for ds in TPC}
        assert before == real | tpc
        checked += sum(map(len, before.values()))
    before = prep_rows((BEFORE / 'prep_tables.tex').read_text(), 15)
    real = prep_rows((OUT / 'prep_tables.tex').read_text(), 9)
    tpc = prep_rows(table_block(appendix, 'tab:tpc-prep'), 7)
    assert set(before) == set(real) == set(tpc)
    assert all(before[method] == real[method] + tpc[method] for method in before)
    checked += sum(map(len, before.values()))
    before = accuracy_groups((BEFORE / 'accuracy_tables.tex').read_text())
    after = accuracy_groups((OUT / 'accuracy_tables.tex').read_text() + '\n' + appendix)
    assert before == after
    checked += sum((len(line.removesuffix(r' \\').split(' & ')) - 1) for group in before.values() for line in group)
    assert not any(r'\label{tab:accuracy-' + ds + '}' in (OUT / 'accuracy_tables.tex').read_text() for ds in TPC)
    for name in ('e2e_tables.tex', 'cc_partition_accuracy_tables.tex', 'cc_partition_cost_tables.tex', 'references.bib'):
        assert (OUT / name).read_bytes() == (BEFORE / name).read_bytes(), name
    assert main.index(r'\input{tpc_tables.tex}') > main.index(r'\appendix')
    assert r'\clearpage' in main.split(r'\appendix')[0][-30:]
    result = dict(status='passed', verified_display_cells=checked, main_datasets=list(REAL),
        relocated_datasets=list(TPC), relocated_logical_tables=4, original_measurements_preserved=True,
        existing_appendix_tables_preserved=True, experiments_rerun=False)
    if not args.values_only:
        log = (OUT / 'main.log').read_text()
        assert not re.search(r'Overfull|Float too large|undefined references|undefined citations', log, re.I)
        aux = (OUT / 'main.aux').read_text()
        def page(label):
            match = re.search(r'\\newlabel\{' + re.escape(label) + r'\}\{\{[^}]*\}\{([^}]*)\}', aux)
            assert match, label
            return int(match.group(1))
        real_pages = {label: page('tab:' + label) for label in ('data', 'prep', 'accuracy', 'ablation')}
        tpc_pages = {label: page('tab:tpc-' + label) for label in ('data', 'prep', 'accuracy', 'ablation')}
        assert max(real_pages.values()) < page('app:proofs')
        assert min(tpc_pages.values()) >= page('app:tpc-results')
        pdf = OUT / 'main.pdf'
        reader = PdfReader(pdf)
        full_text = '\n'.join(p.extract_text() for p in reader.pages)
        assert 'TPC Workload Results' in full_text or 'TPC WORKLOAD RESULTS' in full_text
        result.update(pdf_sha256=sha(pdf), pages=len(reader.pages), main_table_pages=real_pages,
            appendix_tpc_table_pages=tpc_pages, physically_in_requested_sections=True,
            no_overfull_boxes_or_oversized_floats=True)
        (OUT / 'tpc_appendix_validation.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
