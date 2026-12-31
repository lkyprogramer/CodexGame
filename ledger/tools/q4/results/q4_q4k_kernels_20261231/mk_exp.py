"""Writes an experts GGUF for the engine (ASTRAL_Q4_EXPERTS_GGUF) from a mk.py SPEC: only the trunk's expert tensors, the bytes of the source files as they are;
the parts taken from NVFP4 are left out and named in astral.qwen4.base_experts, so that the engine takes them from the checkpoint.
usage: mk_exp.py OUT.gguf SPEC   (sources g u x: GGUF files, n: the checkpoint)"""
import glob, hashlib, json, os, struct, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import gg
M = os.path.expanduser("~/inkling-lab-v3/models/qwen4"); D = M + "/qx2"
SRC = {"u": D + "/ud-iq3s-1.gguf", "x": D + "/gsq-q3kxl-1.gguf", "g": glob.glob(M + "/ista-gsq-rco-gguf@44ffdcf/*IQ3_S-00001*.gguf")[0]}
ENGINE = {"IQ1_M", "IQ2_XXS", "IQ2_XS", "IQ2_S", "IQ3_XXS", "IQ3_S", "IQ4_XS", "Q4_K"}; AL = 32
who = {}
for s in sys.argv[2].split(","):
    k, r, *pj = s.split(":"); a, z = (map(int, r.split("-")) if "-" in r else (int(r), int(r)))
    for l in range(a, z + 1):
        for p in {"gu": ("gate", "up"), "d": ("down",), "": ("gate", "up", "down")}[pj[0] if pj else ""]: who[(l, p)] = k
assert sorted(who) == sorted((l, p) for l in range(40) for p in ("gate", "up", "down")), "every expert tensor of layers 0-39 needs a source"
S = {k: gg.read(SRC[k]) for k in set(who.values()) - {"n"}}; plan, base, off = [], [], 0
for l in range(40):
    assert who[(l, "gate")] == who[(l, "up")], l
    for p in ("gate", "up", "down"):
        n = f"blk.{l}.ffn_{p}_exps.weight"; k = who[(l, p)]
        if k == "n": base.append(n); continue
        d, t, o = S[k]["T"][n]; assert gg.TY[t][0] in ENGINE, (n, gg.TY[t][0]); plan.append((n, d, t, off, k, o)); off += (gg.nbytes(d, t) + AL - 1) // AL * AL
s8 = lambda b: struct.pack("<Q", len(b)) + b
kv = [("general.architecture", 8, s8(b"qwen4moe")), ("general.name", 8, s8(("experts " + sys.argv[2]).encode()))]
if base: kv.append(("astral.qwen4.base_experts", 9, struct.pack("<IQ", 8, len(base)) + b"".join(s8(n.encode()) for n in base)))
out = sys.argv[1]; F = {k: open(SRC[k], "rb") for k in S}; h = hashlib.sha256()
with open(out + ".tmp", "wb") as w:
    def put(b): w.write(b); h.update(b)
    put(b"GGUF" + struct.pack("<IQQ", 3, len(plan), len(kv)))
    for k, t, v in kv: put(s8(k.encode()) + struct.pack("<I", t) + v)
    for n, d, t, o, *_ in plan: put(s8(n.encode()) + struct.pack("<I", len(d)) + struct.pack(f"<{len(d)}Q", *d) + struct.pack("<IQ", t, o))
    put(b"\0" * (-w.tell() % AL)); at = w.tell()
    for n, d, t, o, k, so in plan:
        assert w.tell() == at + o; f = F[k]; f.seek(so); left = gg.nbytes(d, t)
        while left: c = f.read(min(left, 1 << 26)); assert c; put(c); left -= len(c)
        put(b"\0" * (-w.tell() % AL))
os.rename(out + ".tmp", out)
r = gg.read(out); assert {n: (d, t) for n, (d, t, _) in r["T"].items()} == {p[0]: (p[1], p[2]) for p in plan}
print(json.dumps({"file": os.path.basename(out), "spec": sys.argv[2], "tensors": len(plan), "from_checkpoint": len(base), "bytes": os.path.getsize(out), "sha256": h.hexdigest()}))
