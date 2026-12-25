#!/usr/bin/env python3
"""Rebuild already-public historical splits in fresh temporary directory, verify frozen digests."""
import pathlib, tempfile, shutil, subprocess, sys, hashlib
r=pathlib.Path(__file__).resolve().parents[1]
src=next((r/'evidence').rglob('make_formal_data.py'))
d=next((r/'evidence').rglob('formal_confirm.jsonl')).parent
with tempfile.TemporaryDirectory(prefix='c32-old-split-') as td:
 t=pathlib.Path(td); shutil.copy(src,t/'make_formal_data.py')
 subprocess.run([sys.executable,str(t/'make_formal_data.py')],cwd=t,check=True)
 for n in ('formal_train.jsonl','formal_dev.jsonl','formal_confirm.jsonl'):
  x=t/n;assert x.read_bytes()==(d/n).read_bytes(),n;print(n,hashlib.sha256(x.read_bytes()).hexdigest())
print('Historical split regeneration byte-identical (CPU only).')
