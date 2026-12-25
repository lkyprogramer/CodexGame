#!/usr/bin/env python3
# split.py <plan.json>: moves top-level items and slices of inherent impls of one Rust file into child modules, text unchanged except visibility
# and super:: paths. A name gets pub(super) when another part of the module uses it; types always do.
import json, re, sys, os
P = json.load(open(sys.argv[1]))
path, d = P['file'], P['dir']
L = open(path).read().split('\n')
ITEM = re.compile(r'^(pub(?:\([\w: ]+\))? )?((?:unsafe |async |const )*)(fn|struct|enum|const|static|type|trait|union|impl|mod|macro_rules!)\b(.*)$')
METH = re.compile(r'^    (pub(?:\([\w: ]+\))? )?((?:unsafe |const )*)fn (\w+)')
def back(i, ind):
    while i > 0 and re.match(ind + r'(///|//|#\[|#!\[)', L[i-1]) and not re.match(ind + r'//!', L[i-1]): i -= 1
    return i
def name_of(kind, rest):
    if kind == 'impl': return 'impl ' + rest.strip().rstrip('{').strip()
    m = re.match(r'\s*(?:mut )?(\w+)', rest); return m.group(1) if m else rest
tops = []
for i, l in enumerate(L):
    m = ITEM.match(l)
    if m: tops.append((i, m.group(3), name_of(m.group(3), m.group(4))))
def top(n):
    c = [i for i, k, x in tops if x == n]
    if len(c) != 1: sys.exit(f'{path}: item {n!r} found {len(c)} times')
    return c[0]
def end_of(i):   # line after the closing brace of the item at i
    if re.search(r'[;}]\s*$', L[i]) and L[i].count('{') == L[i].count('}'): return i + 1
    j = i + 1
    while not re.match(r'^[})\]]', L[j]): j += 1
    return j + 1
take = {}   # module -> list of (start, end, impl header or None)
for m in P['modules']:
    parts = []
    for a, b in m.get('items', []):
        s = back(top(a), ''); e = back(top(b), '') if b != 'END' else len(L)
        parts.append((s, e, None))
    for t, a, b in m.get('impl', []):
        hi = max((i for i, k, x in tops if x == t), key=lambda i: end_of(i) - i); he = end_of(hi) - 1
        ms = [(i, METH.match(L[i]).group(3)) for i in range(hi, he) if METH.match(L[i])]
        def at(n):
            c = [i for i, x in ms if x == n]
            if len(c) != 1: sys.exit(f'{t}::{n} found {len(c)} times')
            return back(c[0], '    ')
        parts.append((at(a), he if b == 'END' else at(b), L[hi]))
    take[m['name']] = parts
gone = [None] * len(L)
for n, ps in take.items():
    for s, e, _ in ps:
        for i in range(s, e):
            if gone[i]: sys.exit(f'line {i+1} is in {gone[i]} and {n}')
            gone[i] = n
rest = [l for i, l in enumerate(L) if not gone[i]]
def strip(ls):
    while ls and not ls[0].strip(): ls = ls[1:]
    while ls and not ls[-1].strip(): ls = ls[:-1]
    return ls
body = {}
for n, ps in take.items():
    out = []
    for s, e, h in ps:
        b = strip(L[s:e])
        out += [h, *b, '}', ''] if h else [*b, '']
    body[n] = strip(out)
ext = [open(os.path.join(d, f)).read() for f in (os.listdir(d) if os.path.isdir(d) else []) if f.endswith('.rs')]
def words(t): return set(re.findall(r'\b\w+\b', '\n'.join(x for x in t.split('\n') if not x.lstrip().startswith('//'))))
W = {n: words('\n'.join(b)) for n, b in body.items()}
W0 = words('\n'.join(rest)) | set().union(*[words(x) for x in ext]) if ext else words('\n'.join(rest))
use, mods = [], []
for n, b in body.items():
    other = W0.union(*[w for k, w in W.items() if k != n])
    out, ctx, vis = [], None, set()
    for l in b:
        l = re.sub(r'\bsuper::', 'super::super::', l)
        m = ITEM.match(l)
        if m:
            k, nm = m.group(3), name_of(m.group(3), m.group(4))
            ctx = None
            if k == 'impl': ctx = 'impl' if ' for ' not in nm else None
            elif k == 'struct': ctx = 'struct'
            if k not in ('impl', 'mod', 'macro_rules!'):
                v = m.group(1)
                if not v and (k in ('struct', 'enum', 'type', 'trait', 'union') or nm in other): l = 'pub(super) ' + l; v = 'pub(super) '
                if v: vis.add(v.strip())
                t = re.match(r'^(.*struct \w+(?:<[^>]*>)?\()(.*)(\);)$', l)
                if t: l = t.group(1) + ', '.join(x if x.startswith('pub') else 'pub(super) ' + x for x in re.split(r', (?![^<(]*[>)])', t.group(2))) + t.group(3)
        elif ctx == 'impl':
            m = re.match(r'^    ((?:unsafe |const )*fn|const) (\w+)', l)
            if m and m.group(2) in other: l = '    pub(super) ' + l[4:]
        elif ctx == 'struct':
            m = re.match(r'^    (\w+): ', l)
            if m and m.group(1) in other: l = '    pub(super) ' + l[4:]
        out.append(l)
    doc = next(m['doc'] for m in P['modules'] if m['name'] == n)
    os.makedirs(d, exist_ok=True)
    f = os.path.join(d, n + '.rs')
    if os.path.exists(f): sys.exit(f + ' exists')
    head = L[:2] if L[0].startswith('// SPDX') else []
    mods.append(f'mod {n};')
    v = 'pub ' if 'pub' in vis else 'pub(crate) ' if 'pub(crate)' in vis else '' if vis else None
    if v is not None: use.append(f'{v}use {n}::*;')
    open(f, 'w').write('\n'.join([*head, '\n'.join('//! ' + x for x in doc.split('\n')), '', 'use super::*;', '', *out]) + '\n')
if 'tests' in P:   # mod tests { ... } to its own file
    i = next(i for i, l in enumerate(rest) if re.match(r'^mod tests \{', l)); j = i + 1
    while rest[j] != '}': j += 1
    t = [l[4:] if l.startswith('    ') else l for l in rest[i+1:j]]
    os.makedirs(d, exist_ok=True)
    open(os.path.join(d, 'tests.rs'), 'w').write('\n'.join([*L[:2], *([] if t[0].startswith('//!') else []), '', *t]) + '\n')
    rest[i:j+1] = ['mod tests;']
# the module declarations go after the last top-level use / mod line of the header
k = max(i for i, l in enumerate(rest[: next((i for i, l in enumerate(rest) if re.match(r'^(pub(\(\w+\))? )?(fn|struct|enum|const|static|type|trait|impl)\b', l)), len(rest))]) if re.match(r'^(pub(\(\w+\))? )?(use|mod)\b.*;|^\};', l))
rest[k+1:k+1] = ['', *sorted(mods), *sorted(use)]
t = re.sub(r'\n{3,}', '\n\n', '\n'.join(rest))
open(path, 'w').write(t)
print(path, len(L), '->', t.count('\n'), {n: len(b) for n, b in body.items()})
