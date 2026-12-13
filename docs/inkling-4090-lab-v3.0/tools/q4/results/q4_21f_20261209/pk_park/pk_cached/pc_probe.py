import json, subprocess, urllib.request
K = subprocess.run(['python3', '-I', '/home/hhtele/pi/getkey.py'], capture_output=True, text=True).stdout.strip()
U = 'http://127.0.0.1:28343/v1/chat/completions'
def call(msgs, stream):
    b = {'model': 'x', 'messages': msgs, 'max_tokens': 64, 'reasoning_effort': 'off', 'stream': stream}
    if stream: b['stream_options'] = {'include_usage': True}
    rq = urllib.request.Request(U, json.dumps(b).encode(), {'Content-Type': 'application/json', 'Authorization': 'Bearer ' + K})
    raw = urllib.request.urlopen(rq, timeout=120).read().decode()
    if not stream:
        j = json.loads(raw); return j['choices'][0]['message'].get('content') or '', j['usage']
    txt, usage = '', None
    for ln in raw.splitlines():
        if ln.startswith('data: ') and ln != 'data: [DONE]':
            j = json.loads(ln[6:])
            if j.get('usage'): usage = j['usage']
            for c in j.get('choices', []): txt += c.get('delta', {}).get('content') or ''
    return txt, usage
for stream in (False, True):
    m = [{'role': 'system', 'content': 'You are a helpful assistant. ' + ('Background note %d. ' % stream) * 400}, {'role': 'user', 'content': 'Say hi in five words.'}]
    for turn in range(3):
        a, u = call(m, stream)
        print('stream=%s turn=%d %s' % (stream, turn, json.dumps(u)))
        m += [{'role': 'assistant', 'content': a}, {'role': 'user', 'content': 'Another five words, round %d.' % turn}]