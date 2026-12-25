#!/usr/bin/env python3
"""Verify upstream byte hashes and the complete package manifest. No network/GPU."""
import hashlib,json,pathlib,sys
r=pathlib.Path(__file__).resolve().parents[1];m=json.loads((r/'evidence/source_manifest.json').read_text());assert not m['errors'] and m['downloaded']==m['requested']==len(m['files'])
for f in m['files']:
 p=r/f['path'];b=p.read_bytes()
 assert len(b)==f['bytes'] and hashlib.sha256(b).hexdigest()==f['sha256'],p
 assert hashlib.sha1((f"blob {len(b)}\0").encode()+b).hexdigest()==f['git_blob_sha1'],p
print(f"Verified {len(m['files'])} pinned upstream files, {sum(f['bytes'] for f in m['files'])} bytes")
manifest=r/'MANIFEST.sha256'
if manifest.exists():
 rows=manifest.read_text().splitlines(); listed=set()
 for row in rows:
  h,name=row.split('  ',1);assert name not in listed;listed.add(name);p=r/name;assert p.resolve().is_relative_to(r.resolve());assert hashlib.sha256(p.read_bytes()).hexdigest()==h,name
 actual={str(p.relative_to(r)) for p in r.rglob('*') if p.is_file() and p!=manifest}
 assert listed==actual,(actual-listed,listed-actual)
 print('Verified complete package manifest:',len(rows),'files')
else: print('Package manifest not finalized yet')
