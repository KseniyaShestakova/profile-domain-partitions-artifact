#!/usr/bin/env bash
# Copy the completed oracle campaign after starting the instance, if necessary.
set -euo pipefail
if [[ $# -lt 1 ]]; then echo 'Usage: bash download.sh PUBLIC_IP [DESTINATION]' >&2; exit 2; fi
host="$1"; destination="${2:-output/server/oracle-downloads}"
[[ "$host" =~ ^[A-Za-z0-9.:-]+$ ]] || { echo 'Invalid host' >&2; exit 2; }
key="$HOME/.ssh/cardinality-stockholm.pem"
opts=(-i "$key" -o BatchMode=yes -o StrictHostKeyChecking=accept-new -o ConnectTimeout=15)
mkdir -p "$destination"
scp "${opts[@]}" "ubuntu@$host:/home/ubuntu/ce-control/oracle-results-ready.json" "$destination/"
name="$(python3 - "$destination/oracle-results-ready.json" <<'PY'
import json,sys,re
r=json.load(open(sys.argv[1]));n=r['name']
assert re.fullmatch(r'cardinality-[A-Za-z0-9_-]+-results\.tar\.gz',n),n
assert re.fullmatch(r'[0-9a-f]{64}',r['sha256'])
print(n)
PY
)"
scp "${opts[@]}" "ubuntu@$host:/home/ubuntu/$name.sha256" "$destination/"
printf -v transport '%q ' ssh "${opts[@]}"
rsync -a --partial --inplace --progress --timeout=120 -e "$transport" "ubuntu@$host:/home/ubuntu/$name" "$destination/"
python3 - "$destination/oracle-results-ready.json" "$destination/$name" <<'PY'
import hashlib,json,sys,pathlib
r=json.load(open(sys.argv[1]));p=pathlib.Path(sys.argv[2]);h=hashlib.sha256()
with p.open('rb') as stream:
 for block in iter(lambda:stream.read(8<<20),b''):h.update(block)
assert h.hexdigest()==r['sha256'],'Checksum mismatch; keep server originals and retry the copy'
assert p.stat().st_size==r['bytes']
p.with_name('VERIFIED-oracle.sha256').write_text(h.hexdigest()+'\n')
print('Verified oracle archive:',p.resolve())
PY
