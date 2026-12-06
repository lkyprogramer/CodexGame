"""R01 diagnosis (report only): where does the free-run T2 error of a prompt jump? Per visit and token:
rel = |G - R| / |R_v - R_(v-1)| for the free run (G) and the teacher-forced run (T) against the CPU oracle (R)."""
import array, json, math, sys

q, o, p, arm, nv = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4], int(sys.argv[5])
W = 8192


def f32(path):
    a = array.array("f")
    with open(path, "rb") as f:
        a.frombytes(f.read())
    return a


G, T, R = f32("%s/S_%s_%s.layers.f32" % (q, p, arm)), f32("%s/S_%s_%s.teacher.layers.f32" % (q, p, arm)), f32("%s/%s_%s.layers.f32" % (o, p, arm))
n = len(R) // (nv * W)
gj, cj = json.load(open("%s/S_%s_%s.json" % (q, p, arm))), json.load(open("%s/%s_%s.json" % (o, p, arm)))
dn = [(i, gj["positions"][i]["next_nll"] - cj["positions"][i]["next_nll"]) for i in range(n - 1)]
print("tokens", n, "largest |dNLL|", sorted(dn, key=lambda x: -abs(x[1]))[:5])
order = list(range(28)) + [l for _ in range(1, nv // 16 - 1) for l in range(12, 28)] + list(range(28, 40))


def rel(A, v, i):
    a = (v * n + i) * W
    b = ((v - 1) * n + i) * W
    num = sum((x - y) ** 2 for x, y in zip(A[a:a + W], R[a:a + W]))
    den = sum((x - y) ** 2 for x, y in zip(R[a:a + W], R[b:b + W]))
    return math.sqrt(num / den) if den > 0 else float("inf")


grid = [[rel(G, v, i) for i in range(n)] for v in range(1, nv)]
tgrid = [[rel(T, v, i) for i in range(n)] for v in range(1, nv)]
print("per visit: free max (token), teacher max (token)")
for v in range(1, nv):
    g, t = grid[v - 1], tgrid[v - 1]
    gi, ti = max(range(n), key=g.__getitem__), max(range(n), key=t.__getitem__)
    print(v, order[v], "free %.2e @%d" % (g[gi], gi), "teacher %.2e @%d" % (t[ti], ti))
first = [(v, i) for v in range(1, nv) for i in range(n) if grid[v - 1][i] > 1e-2]
print("first free > 1e-2:", first[:10])
