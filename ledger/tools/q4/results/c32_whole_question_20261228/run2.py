"""r28 item 13, amendment: forms D (answer channel opened) and T (thinking, 4096)."""
import http.client, json, subprocess, sys, time
from pathlib import Path
sys.argv = sys.argv[:1]
src = Path(__file__).resolve().parent / 'run.py'; S = src.read_text(); exec(compile(S[:S.index('dev, pil = (')], str(src), 'exec'))
from tokenizers import Tokenizer
tok = Tokenizer.from_file(str(CK / 'tokenizer.json')); V = tok.get_vocab(True)
sp = lambda s: V[s]
def ids(text):
    e = lambda s: tok.encode(s, add_special_tokens=False).ids
    return [sp('<|message_system|>'), sp('<|content_text|>'), *e('Thinking effort level: 0'), sp('<|end_message|>'), sp('<|message_user|>'), sp('<|content_text|>'), *e(text), sp('<|end_message|>'), sp('<|message_model|>'), sp('<|content_text|>')]
def direct(c, r):
    b = dict(model='inkling-2-mini', prompt=ids(r['prompt_chat']), max_tokens=r['max_new_tokens'], temperature=0)
    t = time.monotonic(); c.request('POST', '/v1/completions', json.dumps(b), {'Content-Type': 'application/json'}); x = c.getresponse(); d = json.loads(x.read()); assert x.status == 200, d
    m = d['choices'][0]; return dict(case_id=r['case_id'], prediction=m['text'].split('<|')[0], reasoning='<|' in m['text'], finish_reason=m['finish_reason'], out=d['usage']['completion_tokens'], s=round(time.monotonic() - t, 4))
def think(c, r): return chat(c, {**r, 'max_new_tokens': 4096})
chat = ask
dev, pil = ([json.loads(l) for l in open(H / 'eval' / f)] for f in ('mt_dev.jsonl', 'mt_pilot.jsonl')); D = {'ASTRAL_C32_DELTA': str(DELTA)}
A = (('r2', {'ASTRAL_PASSES': '2'}), ('c32', {'ASTRAL_PASSES': '2', **D}), ('r3', {}))
def score(p, n, data):
    f = H / (p + '.set.jsonl'); f.write_text(''.join(json.dumps(r) + '\n' for r in data)); q = H / f'{p}_{n}.score.json'
    subprocess.run([sys.executable, '-IB', H / 'eval/score_mt_probe.py', '--dataset', f, '--predictions', H / f'{p}_{n}.jsonl', '--baseline', H / f'{p}_r2.jsonl', '--out', q], stdout=open(H / f'{p}_{n}.score.txt', 'w'), stderr=subprocess.STDOUT, check=True)
    print(p, n, open(H / f'{p}_{n}.score.txt').read(), flush=True); return json.loads(q.read_text())
ask = direct
for n, e in A: arm('D_' + n, e, dev + pil)
for n in ('c32', 'r3'): score('D', n, dev + pil)
ask = think
for n, e in A: arm('Tdev_' + n, e, dev)
for n in ('c32', 'r3'): score('Tdev', n, dev)
print('RUN2_END', flush=True)
