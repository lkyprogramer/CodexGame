"""Reads a GGUF header: gg.read(path) -> (kv bytes span, tensors {name: (dims, type, absolute offset)}, data start, alignment)."""
import struct, sys
TY = {0: ("F32", 1, 4), 1: ("F16", 1, 2), 2: ("Q4_0", 32, 18), 3: ("Q4_1", 32, 20), 8: ("Q8_0", 32, 34), 10: ("Q2_K", 256, 84), 11: ("Q3_K", 256, 110), 12: ("Q4_K", 256, 144), 13: ("Q5_K", 256, 176), 14: ("Q6_K", 256, 210),
      16: ("IQ2_XXS", 256, 66), 17: ("IQ2_XS", 256, 74), 18: ("IQ3_XXS", 256, 98), 19: ("IQ1_S", 256, 50), 20: ("IQ4_NL", 32, 18), 21: ("IQ3_S", 256, 110), 22: ("IQ2_S", 256, 82), 23: ("IQ4_XS", 256, 136), 29: ("IQ1_M", 256, 56), 30: ("BF16", 1, 2)}
def nbytes(dims, t):
    n = 1
    for d in dims: n *= d
    _, b, s = TY[t]; return n // b * s
def read(path):
    f = open(path, "rb"); u = lambda fmt: struct.unpack("<" + fmt, f.read(struct.calcsize(fmt)))[0]; st = lambda: f.read(u("Q"))
    assert f.read(4) == b"GGUF"; ver = u("I"); nt = u("Q"); nk = u("Q"); al = 32; k0 = f.tell()
    sz = {0: 1, 1: 1, 2: 2, 3: 2, 4: 4, 5: 4, 6: 4, 7: 1, 10: 8, 11: 8, 12: 8}; kv = {}
    def val(t):
        if t == 8: return st()
        if t == 9:
            e = u("I"); n = u("Q")
            if e in sz: f.seek(sz[e] * n, 1); return ("array", n)
            for _ in range(n): val(e)
            return ("array", n)
        b = f.read(sz[t]); return struct.unpack("<" + {0: "B", 1: "b", 2: "H", 3: "h", 4: "I", 5: "i", 6: "f", 7: "?", 10: "Q", 11: "q", 12: "d"}[t], b)[0]
    for _ in range(nk):
        k = st().decode(); t = u("I"); kv[k] = val(t)
    al = kv.get("general.alignment", 32); k1 = f.tell(); T = {}
    for _ in range(nt):
        n = st().decode(); nd = u("I"); d = [u("Q") for _ in range(nd)]; t = u("I"); T[n] = (d, t, u("Q"))
    ds = (f.tell() + al - 1) // al * al
    return dict(ver=ver, nk=nk, kv=kv, span=(k0, k1), T={n: (d, t, o + ds) for n, (d, t, o) in T.items()}, al=al)
if __name__ == "__main__":
    import collections
    for p in sys.argv[1:]:
        r = read(p); c = collections.defaultdict(lambda: [0, 0])
        for n, (d, t, o) in r["T"].items():
            k = ("exps " + n.split(".")[2] if "_exps" in n else "other", TY[t][0]); c[k][0] += 1; c[k][1] += nbytes(d, t)
        print(p.split("/")[-1], len(r["T"]))
        for k in sorted(c): print("  ", *k, c[k][0], "%.3f GiB" % (c[k][1] / 2**30))
