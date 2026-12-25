#!/usr/bin/env python3
# splitcu.py <file.cu> <name>=<regex or ^> ...: cuts a .cu file into <stem>/<name>.cuh pieces, text unchanged and in order; the .cu includes them.
import re, sys, os
f = sys.argv[1]; stem = os.path.basename(f)[:-3]; d = os.path.join(os.path.dirname(f), stem)
T = open(f).read(); L = T.split('\n')
depth = pp = 0; ok = [False] * len(L)
for i, l in enumerate(L):
    if l == '' and pp == 0 and 0 < i < len(L) - 1 and not L[i-1].endswith('\\') and re.match(r'\S', L[i+1]) and re.match(r'[}#/)]|\S.*[;)}]$', L[i-1]): ok[i] = True
    if l == '}' and pp == 0 and i < len(L) - 1 and re.match(r'(//|template|extern|__device__|#define)', L[i+1]): ok[i] = True
    c = re.sub(r'//.*|"[^"]*"', '', l)
    if re.match(r'\s*#\s*if', c): pp += 1
    elif re.match(r'\s*#\s*endif', c): pp -= 1
    elif not re.match(r'\s*#', c) or l.endswith('\\'): depth += c.count('{') - c.count('}')
cuts = []
for a in sys.argv[2:]:
    n, r = a.split('=', 1)
    if r == '^': cuts.append((n, 0)); continue
    c = [i for i, l in enumerate(L) if re.search(r, l)]
    if not c: sys.exit('no ' + a)
    i = c[0]
    while not ok[i]: i -= 1
    cuts.append((n, i + 1))
assert [c for _, c in cuts] == sorted(c for _, c in cuts), cuts
os.makedirs(d, exist_ok=True)
# the head (licence, file comment, includes) stays in the .cu
h = 0
while L[h].startswith('//') or L[h] == '' or L[h].startswith('#include') or L[h].startswith('typedef'): h += 1
while h and not (L[h-1] == '' or L[h-1].startswith('#include') or L[h-1].startswith('typedef')): h -= 1
cuts[0] = (cuts[0][0], h)
for k, (n, s) in enumerate(cuts):
    e = cuts[k+1][1] if k + 1 < len(cuts) else len(L)
    b = L[s:e]
    while b and b[-1] == '': b.pop()
    print(f'{n}: {len(b)} lines, first: {b[0][:100]}')
    open(os.path.join(d, n + '.cuh'), 'w').write('\n'.join([*L[:2], f'// Part of {stem}.cu, which includes it in order.', '', *b]) + '\n')
open(f, 'w').write('\n'.join([*L[:h], '// One module, in parts that build on the ones before them.', *[f'#include "{stem}/{n}.cuh"' for n, _ in cuts]]) + '\n')
