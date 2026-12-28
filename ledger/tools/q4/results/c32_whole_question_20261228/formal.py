"""r28 item 13: does the engine's load of the delta reproduce the training side? Exact answers on formal_confirm (64), greedy from the raw prefix.
Training side on Mini: R2 .234 (15), R2 + delta .391 (25), R3 .469 (30), R3 + delta .453 (29)."""
from pathlib import Path
src = Path(__file__).resolve().parent / 'run.py'; S = src.read_text(); exec(compile(S[:S.index('dev, pil = (')], str(src), 'exec'))
from tokenizers import Tokenizer
tok = Tokenizer.from_file(str(CK / 'tokenizer.json')); e = lambda s: tok.encode(s, add_special_tokens=False).ids
rows = [json.loads(l) for l in open(H / 'formal/formal_confirm.jsonl')]; k = ('prefix' if 'prefix' in rows[0] else 'prompt'); print(list(rows[0]), len(rows))
def ask(c, r):
    b = dict(model='inkling-2-mini', prompt=e(r[k]), max_tokens=len(e(r['target'])), temperature=0)
    t = time.monotonic(); c.request('POST', '/v1/completions', json.dumps(b), {'Content-Type': 'application/json'}); x = c.getresponse(); d = json.loads(x.read()); assert x.status == 200, d
    m = d['choices'][0]; return dict(case_id=r.get('id'), ok=m['text'] == r['target'], fam=r.get('family'), reasoning=0, finish_reason='', out=d['usage']['completion_tokens'], s=time.monotonic() - t)
D = {'ASTRAL_C32_DELTA': str(DELTA)}
for n, v in (('F_r2', {'ASTRAL_PASSES': '2'}), ('F_r2_c32', {'ASTRAL_PASSES': '2', **D}), ('F_r3', {}), ('F_r3_c32', D)):
    o_ = arm(n, v, rows); print(n, 'exact', sum(x['ok'] for x in o_), '/', len(o_), flush=True)
print('FORMAL_END', flush=True)
