"""passes and time per task, arms A and B, over block directories: v2tab.py <run dir> ..."""
import collections, glob, json, sys
P = collections.defaultdict(list)
for o in sys.argv[1:]:
    for d in sorted(glob.glob(o + '/[0-9][0-9].[AB]')):
        g = {(r['task'], r['rep']): r for r in map(json.loads, open(d + '/grades.jsonl'))}
        for r in map(json.loads, open(d + '/runs.jsonl')):
            x = g.get((r['task'], r['rep'])); P[r['task'], d[-1]].append((None if x is None else x['ok'], r['wall'], r['timeout']))
s = {'A': [0, 0, 0, 0], 'B': [0, 0, 0, 0]}
for t in sorted({k[0] for k in P}):
    l = ''
    for a in 'AB':
        v = P[t, a]; ok = sum(bool(x[0]) for x in v); w = sum(x[1] for x in v); to = sum(bool(x[2]) for x in v); z = s[a]; z[0] += ok; z[1] += len(v); z[2] += w; z[3] += to
        l += '  %s %d/%d%s %6.0f s' % (a, ok, len(v), ' (%d ungraded)' % sum(x[0] is None for x in v) if any(x[0] is None for x in v) else '', w / max(1, len(v))) + (' to%d' % to if to else '')
    print('%-36s%s' % (t, l))
for a in 'AB': print(a, 'pass %d/%d, wall %.0f s, per solved %.1f s, timeouts %d' % (s[a][0], s[a][1], s[a][2], s[a][2] / max(1, s[a][0]), s[a][3]))
