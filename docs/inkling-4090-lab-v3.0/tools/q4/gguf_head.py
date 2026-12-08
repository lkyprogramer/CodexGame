import struct, sys, json, collections
# Minimal GGUF v3 header reader: KVs (arrays summarised) and tensor infos. Reads only the header.
T = {0:'B',1:'b',2:'H',3:'h',4:'I',5:'i',6:'f',7:'?',10:'Q',11:'q',12:'d'}
GT = {0:'F32',1:'F16',2:'Q4_0',3:'Q4_1',6:'Q5_0',7:'Q5_1',8:'Q8_0',9:'Q8_1',10:'Q2_K',11:'Q3_K',12:'Q4_K',13:'Q5_K',14:'Q6_K',15:'Q8_K',16:'IQ2_XXS',17:'IQ2_XS',18:'IQ3_XXS',19:'IQ1_S',20:'IQ4_NL',21:'IQ3_S',22:'IQ2_S',23:'IQ4_XS',24:'I8',25:'I16',26:'I32',27:'I64',28:'F64',29:'IQ1_M',30:'BF16',39:'MXFP4',40:'NVFP4',41:'Q1_0'}
def rd(f, fmt):
    s = struct.calcsize('<' + fmt); return struct.unpack('<' + fmt, f.read(s))
def rstr(f):
    (n,) = rd(f, 'Q'); return f.read(n).decode('utf-8', 'replace')
def rval(f, t):
    if t == 8: return rstr(f)
    if t == 9:
        (et, n) = rd(f, 'IQ')
        if et == 8:
            for _ in range(n): rstr(f)
            return '<array str x%d>' % n
        if et in T:
            v = rd(f, T[et] * n) if n <= 64 else (f.seek(n * struct.calcsize(T[et]), 1), None)[1]
            return list(v) if v is not None else '<array %s x%d>' % (T[et], n)
        raise SystemExit('nested array')
    return rd(f, T[t])[0]
path = sys.argv[1]; full = len(sys.argv) > 2
with open(path, 'rb') as f:
    assert f.read(4) == b'GGUF'
    (ver, nt, nkv) = rd(f, 'IQQ')
    kv = {}
    for _ in range(nkv):
        k = rstr(f); (t,) = rd(f, 'I'); kv[k] = rval(f, t)
    ts = []
    for _ in range(nt):
        name = rstr(f); (nd,) = rd(f, 'I'); dims = rd(f, 'Q' * nd); (ty, off) = rd(f, 'IQ')
        ts.append((name, list(dims), GT.get(ty, str(ty)), off))
    hdr_end = f.tell()
print(json.dumps({'version': ver, 'n_tensors': nt, 'n_kv': nkv, 'header_end': hdr_end}))
for k, v in kv.items():
    s = json.dumps(v) if not isinstance(v, str) else v
    print('KV', k, '=', s[:160])
c = collections.Counter(t[2] for t in ts)
print('TYPES', dict(c))
ex = [t for t in ts if '_exps' in t[0]]
print('EXPERT tensors', len(ex), collections.Counter(t[2] for t in ex))
for t in ts[:6] + ex[:6]: print('T', t)
if full:
    for t in ts: print('A', t[0], t[1], t[2], t[3])
