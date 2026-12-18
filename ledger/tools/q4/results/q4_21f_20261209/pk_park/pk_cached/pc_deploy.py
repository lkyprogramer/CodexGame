import json, hashlib, shutil, os
P = '/home/hhtele/qwen4-prod'
NEW = '/home/hhtele/inkling-lab-v3/runs/q4/bin/astral-q4-4dfa4c4c'
h = lambda p: hashlib.sha256(open(p, 'rb').read()).hexdigest()
assert h(P + '/bin/astral') == '658beac48b23e3f62df3a1cbd35e54b07caf71498f2cdfc5ef5e9ef82ae19411'
shutil.copy2(P + '/bin/astral', P + '/bin/astral.a82adce6')
shutil.copy2(P + '/run.sh', P + '/run.sh.pre-cached-20261213')
shutil.copy2(P + '/IDENTITY.json', P + '/IDENTITY.json.pre-cached-20261213')
shutil.copy2(NEW, P + '/bin/astral.tmp'); os.replace(P + '/bin/astral.tmp', P + '/bin/astral')
r = open(P + '/run.sh').read()
assert 'q4-m0 a82adce (copy' in r
r = r.replace('q4-m0 a82adce (copy', 'q4-m0 4dfa4c4 (copy', 1)
r = r.replace('# 2026-12-13 (v3.0.417', '# 2026-12-13 (v3.0.418): 4dfa4c4 adds usage.prompt_tokens_details.cached_tokens. Rollback: cp bin/astral.a82adce6 bin/astral; restart.\n# 2026-12-13 (v3.0.417', 1)
open(P + '/run.sh', 'w').write(r)
idj = json.load(open(P + '/IDENTITY.json'))
prev = {k: idj[k] for k in ('fork', 'binary_sha256', 'run_sha256')}
prev['rollback'] = 'cp bin/astral.a82adce6 bin/astral; cp run.sh.pre-cached-20261213 run.sh; cp IDENTITY.json.pre-cached-20261213 IDENTITY.json; sudo -n /usr/bin/systemctl restart openclaw-qwen38-next.service'
prev['previous'] = idj.get('previous')
idj.update({'updated': '2026-12-13 (v3.0.418, usage cached_tokens)', 'fork': 'lkyprogramer/inkling-4090-engine q4-m0 4dfa4c4', 'binary_sha256': h(P + '/bin/astral'), 'run_sha256': h(P + '/run.sh'), 'previous': prev})
json.dump(idj, open(P + '/IDENTITY.json', 'w'), indent=1)
print(idj['binary_sha256'], idj['run_sha256'])