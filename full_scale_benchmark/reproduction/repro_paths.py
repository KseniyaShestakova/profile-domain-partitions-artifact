"""Portable reproduction configuration; importing this module performs no work."""
import json
import hashlib
import os
from pathlib import Path
import shutil
import sys

ROOT = Path(os.environ.get('CARDEST_REPO_ROOT', Path(__file__).resolve().parents[2])).resolve()
DEFAULT_CONFIG = Path(__file__).with_name('reproduction.json')


def configure():
    """Allow --config on existing entry points without changing their other CLIs."""
    if '--config' in sys.argv:
        i = sys.argv.index('--config')
        if i + 1 == len(sys.argv):
            raise ValueError('--config requires a JSON path')
        os.environ['CARDEST_REPRO_CONFIG'] = str(Path(sys.argv[i + 1]).resolve())
        del sys.argv[i:i + 2]
    return Path(os.environ.get('CARDEST_REPRO_CONFIG', DEFAULT_CONFIG))


def settings():
    return json.loads(configure().read_text())


def resolve(value):
    path = Path(value).expanduser()
    return path if path.is_absolute() else ROOT / path


def artifact_path(value):
    """Relocate historical absolute artifact references without editing evidence.

    Source JSON bytes and their hashes stay intact. Only lookup is rebased onto
    the current checkout; callers must still check the recorded SHA-256.
    """
    path = Path(value)
    if path.is_absolute():
        for marker in ('full_scale_benchmark', 'cpp', 'certification_study'):
            if marker in path.parts:
                candidate = ROOT.joinpath(*path.parts[path.parts.index(marker):])
                if candidate.exists():
                    return candidate
    return resolve(value)


def location(key):
    return resolve(settings()['paths'][key])


def portable_path(value):
    path = Path(value).resolve()
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return str(path)


def inference_state_path(result_path, packed=False):
    """Follow measured-build provenance when an interleaved result has no state copy."""
    visited = set()
    path = artifact_path(result_path)
    while str(path) not in visited:
        visited.add(str(path))
        data = json.loads(path.read_text())
        explicit = data.get('inference_state_path')
        candidates = ([artifact_path(explicit)] if explicit else []) + [path.parent/('synopsis.bin' if packed else 'synopsis.txt')]
        for candidate in candidates:
            if candidate.is_file():
                return candidate
        previous = data.get('preprocessing_source_result')
        if not previous:
            break
        path = artifact_path(previous)
        expected = data.get('preprocessing_source_sha256')
        if expected and hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError(f'Changed preprocessing source: {path}')
    raise FileNotFoundError(f'No inference state in provenance of {result_path}')


def executable(key):
    value = os.environ.get('CARDEST_' + key.upper(), settings()['tools'].get(key, key))
    candidate = resolve(value)
    found = str(candidate) if candidate.is_file() else shutil.which(value)
    if not found:
        raise FileNotFoundError(f'{key}: configure tools.{key}, CARDEST_{key.upper()}, or PATH (requested {value})')
    return found
