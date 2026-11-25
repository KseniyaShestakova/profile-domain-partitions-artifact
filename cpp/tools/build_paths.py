"""Resolve single-/multi-configuration CMake artifacts on all supported systems."""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def build_directory():
    return Path(os.environ.get('CARDEST_BUILD_DIR', ROOT / 'cpp' / 'build')).expanduser().resolve()


def _directories():
    base = build_directory()
    return [base / os.environ.get('CARDEST_BUILD_CONFIG', 'Release'), base]


def executable(name):
    filename = name + ('.exe' if os.name == 'nt' else '')
    for directory in _directories():
        path = directory / filename
        if path.is_file():
            return path
    raise FileNotFoundError(f'Build {filename} in {build_directory()} or set CARDEST_BUILD_DIR/CARDEST_BUILD_CONFIG')


def native_library():
    override = os.environ.get('CARDEST_NATIVE_LIBRARY')
    if override:
        path = Path(override).expanduser().resolve()
        if not path.is_file():
            raise FileNotFoundError(path)
        return path
    names = (['cardest_native.dll', 'libcardest_native.dll'] if os.name == 'nt' else
             ['libcardest_native.dylib'] if sys.platform == 'darwin' else ['libcardest_native.so'])
    for directory in _directories():
        for name in names:
            path = directory / name
            if path.is_file():
                return path
    raise FileNotFoundError(f'Build cardest_native in {build_directory()} or set CARDEST_NATIVE_LIBRARY')
