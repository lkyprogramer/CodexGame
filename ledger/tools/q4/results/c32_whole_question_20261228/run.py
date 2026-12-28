"""r28 item 13: rules.txt. One server per arm, greedy, thinking none, no draft."""
import http.client, json, os, signal, subprocess, sys, time
from pathlib import Path
H = Path(__file__).resolve().parent; L = Path.home() / 'inkling-lab-v3'; BIN = H / 'rel/release/astral'; PORT = 18355
MODEL = L / 'models/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf'; CK = L / 'models/inkling-native'; DELTA = L / 'models/g3b_ctrl_c32_kl_best_delta.safetensors'
o = lambda *c: subprocess.run(c, capture_output=True, text=True).stdout.strip()
def idle():
    assert (L / 'runs/q4/.gpu-maintenance/owner').read_text().strip() == 'r28' and o('systemctl', 'is-active', 'openclaw-qwen38-next.service') == 'inactive'
    for _ in range(90):
        if int(o('nvidia-smi', '--query-gpu=memory.used', '--format=csv,noheader,nounits')) < 1024: return
        time.sleep(2)
    sys.exit('GPU busy')
def ask(c, r):
    b = dict(model='inkling-2-mini', messages=[dict(role='user', content=r['prompt_chat'])], max_tokens=r['max_new_tokens'], temperature=0, reasoning_effort='none')
    t = time.monotonic(); c.request('POST', '/v1/chat/completions', json.dumps(b), {'Content-Type': 'application/json'}); x = c.getresponse(); d = json.loads(x.read()); assert x.status == 200, d
    m = d['choices'][0]; return dict(case_id=r['case_id'], prediction=m['message'].get('content') or '', reasoning=bool(m['message'].get('reasoning_content')), finish_reason=m['finish_reason'], out=d['usage']['completion_tokens'], s=round(time.monotonic() - t, 4))
def arm(name, env, rows):
    idle(); log = open(H / (name + '.server.log'), 'w')
    cmd = [BIN, 'serve', MODEL, '--checkpoint', CK, '--no-draft', '--port', str(PORT), '--ctx', '8192']
    p = subprocess.Popen(cmd, env={**{k: v for k, v in os.environ.items() if not k.startswith('ASTRAL_')}, **env}, stdout=log, stderr=log, start_new_session=True)
    try:
        for _ in range(180):
            try:
                c = http.client.HTTPConnection('127.0.0.1', PORT, timeout=300); c.request('GET', '/ready'); r = c.getresponse(); r.read()
                if r.status == 200: break
            except OSError: pass
            assert p.poll() is None, 'server died'; time.sleep(1)
        else: sys.exit('not ready')
        out = [ask(c, r) for r in rows]
    finally:
        os.killpg(p.pid, signal.SIGTERM); p.wait(60)
    (H / (name + '.jsonl')).write_text(''.join(json.dumps(x) + '\n' for x in out)); n = sum(x['out'] for x in out); s = sum(x['s'] for x in out)
    print(name, len(out), 'tokens', n, 's', round(s, 2), 'tok/s', round(n / s, 1), 'reasoning', sum(x['reasoning'] for x in out), 'length', sum(x['finish_reason'] == 'length' for x in out), flush=True); return out
dev, pil = ([json.loads(l) for l in open(H / 'eval' / f)] for f in ('mt_dev.jsonl', 'mt_pilot.jsonl'))
(H / 'all.jsonl').write_text(''.join(json.dumps(r) + '\n' for r in dev + pil)); D = {'ASTRAL_C32_DELTA': str(DELTA)}
a = arm('r1', {'ASTRAL_PASSES': '1'}, dev); b = arm('r1_delta', {'ASTRAL_PASSES': '1', **D}, dev); same = sum(x['prediction'] == y['prediction'] for x, y in zip(a, b)); print('alignment', same, len(a), flush=True)
if same != len(a): sys.exit('C32_STOP alignment')
for n, e in (('r2', {'ASTRAL_PASSES': '2'}), ('c32', {'ASTRAL_PASSES': '2', **D}), ('r3', {}), ('r2_again', {'ASTRAL_PASSES': '2'})): arm(n, e, dev + pil)
print('C32_ARMS_DONE', flush=True)
