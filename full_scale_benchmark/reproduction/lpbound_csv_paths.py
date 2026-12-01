"""Canonical lowercase CSV aliases for LpBound's unchanged upstream loader."""
import hashlib
from pathlib import Path


def stage_csv_directory(source, destination):
    source, destination = Path(source).resolve(strict=True), Path(destination)
    files = sorted(p for p in source.iterdir() if p.suffix.lower()=='.csv')
    if not files:
        raise ValueError('No LpBound input CSVs: '+str(source))
    names = {}
    for path in files:
        name=path.name.lower()
        if name in names:
            raise ValueError('Ambiguous case-folded CSV name: '+name)
        names[name]=path.resolve(strict=True)
    destination.mkdir(parents=True,exist_ok=False)
    aliases=[]
    for name,path in names.items():
        alias=destination/name
        alias.symlink_to(path)
        assert alias.resolve(strict=True)==path
        aliases.append(dict(loader_name=name,source=str(path),bytes=path.stat().st_size))
    return dict(policy='Lowercase filesystem aliases only; input bytes and upstream loader unchanged',aliases=aliases)
