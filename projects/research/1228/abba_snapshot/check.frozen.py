import pathlib,sys,json
p=pathlib.Path
q=p(sys.argv[1])
ns={}
exec(p("scratch/taskbench/tb_freeze.py").read_text().split("D = collections.defaultdict")[0],ns)
v=json.loads((q/'v1.json').read_text())['tasks']
assert len(v)==55
assert all(ns['sha'](t['task'])==(t['sha256'],t['files']) and ns['tier'](t['task'])==t['tier'] for t in v)
names='\n'.join(t['task'] for t in v)+'\n'
assert len(set(names.splitlines()))==55
if (q/'names.txt').exists():assert names==(q/'names.txt').read_text()
else:(q/'names.txt').write_text(names)
print('hashes and tiers: 55 matched')
