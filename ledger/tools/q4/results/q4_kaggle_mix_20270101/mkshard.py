
import json
X = "~/tmp/kgl2"
def rep(s, a, b): assert s.count(a) == 1, (a[:70], s.count(a)); return s.replace(a, b)
NEW = r'''
import struct, concurrent.futures as cf
sys.path.insert(0, S); import gg
NS = 42; AL = 32; SH = M + "/s"; os.makedirs(SH, exist_ok=True); PJ = ("gate", "up", "down"); MEM = {}
def fetch(repo, path, rev, a, z):
    """bytes a..a+z of a file on the hub"""
    for k in range(8):
        try:
            rq = urllib.request.Request("https://huggingface.co/%s/resolve/%s/%s" % (repo, rev, path), headers={"Range": "bytes=%d-%d" % (a, a + z - 1), "User-Agent": "python"})
            with urllib.request.urlopen(rq, timeout=120) as r:
                assert r.status == 206, r.status; b = r.read()
            assert len(b) == z, (len(b), z); return b
        except Exception as e: err = e; time.sleep(3 * (k + 1))
    raise RuntimeError("fetch %s %d %d: %r" % (path, a, z, err))
def s8(x): return struct.pack("<Q", len(x)) + x.encode()
def info(ts):
    out, off = b"", 0
    for n, d, t in ts: out += s8(n) + struct.pack("<I", len(d)) + struct.pack("<%dQ" % len(d), *d) + struct.pack("<IQ", t, off); off += (gg.nbytes(d, t) + AL - 1) // AL * AL
    return out
def source(k, repo, path, rev, total):
    t0 = time.time(); hp = M + "/%s.head" % k; z = 64 << 20; open(hp, "wb").write(fetch(repo, path, rev, 0, z)); G = gg.read(hp); assert G["al"] == AL and max(0, min(o for _, _, o in G["T"].values())) <= z; os.remove(hp)
    def layer(l):
        ts = [("blk.%d.ffn_%s_exps.weight" % (l, p),) + tuple(G["T"]["blk.%d.ffn_%s_exps.weight" % (l, p)]) for p in PJ]
        h = b"GGUF" + struct.pack("<IQQ", 3, 3, 3) + s8("split.no") + struct.pack("<IH", 2, l + 2) + s8("split.count") + struct.pack("<IH", 2, NS) + s8("split.tensors.count") + struct.pack("<Ii", 5, total) + info([x[:3] for x in ts])
        with open("%s/%s%02d.gguf" % (SH, k, l), "wb") as w:
            w.write(h); w.write(b"\0" * (-w.tell() % AL))
            for n, d, t, o in ts: w.write(fetch(repo, path, rev, o, gg.nbytes(d, t))); w.write(b"\0" * (-w.tell() % AL))
        c = gg.read("%s/%s%02d.gguf" % (SH, k, l)); assert [(n,) + tuple(c["T"][n][:2]) for n in c["T"]] == [x[:3] for x in ts]
        MEM[k, l] = sum(gg.nbytes(d, t) for _, d, t, _ in ts); return {n: d for n, d, t, _ in ts}
    with cf.ThreadPoolExecutor(6) as ex: dims = list(ex.map(layer, range(40)))
    say("source", k, "%.3f GiB" % (sum(MEM[k, l] for l in range(40)) / 2**30), "%.0f s" % (time.time() - t0)); return dims
def setcount(buf):
    i = bytes(buf).index(s8("split.count") + struct.pack("<I", 2)) + 8 + 11 + 4; old = struct.unpack_from("<H", buf, i)[0]; assert old == 2, old; struct.pack_into("<H", buf, i, NS)
Q = gg.read(M + "/q.gguf"); isx = lambda n: n.endswith("_exps.weight") and int(n.split(".")[1]) < 40
TOTAL = Q["kv"]["split.tensors.count"]; keep = [(n, d, t, o) for n, (d, t, o) in sorted(Q["T"].items(), key=lambda x: x[1][2]) if not isx(n)]; assert len(Q["T"]) - len(keep) == 120 and Q["al"] == AL
with open(M + "/q.gguf", "rb") as f, open(SH + "/main.gguf", "wb") as w:
    b = bytearray(f.read(Q["span"][1])); struct.pack_into("<Q", b, 8, len(keep)); setcount(b); w.write(b); w.write(info([x[:3] for x in keep])); w.write(b"\0" * (-w.tell() % AL))
    for n, d, t, o in keep:
        f.seek(o); left = gg.nbytes(d, t)
        while left: c = f.read(min(left, 1 << 26)); assert c; w.write(c); left -= len(c)
        w.write(b"\0" * (-w.tell() % AL))
os.remove(M + "/q.gguf"); P = gg.read(M + "/ngram.bin"); assert P["kv"]["split.no"] == 1 and len(P["T"]) + len(Q["T"]) == TOTAL, (P["kv"].get("split.no"), len(P["T"]), len(Q["T"]), TOTAL)
with open(M + "/ngram.bin", "r+b") as f: b = bytearray(f.read(P["span"][1])); setcount(b); f.seek(0); f.write(b)
for k, a in SRCS.items():
    for l, x in enumerate(source(k, *a, TOTAL)):
        for n, d in x.items(): assert d == Q["T"][n][0], (k, n)
os.makedirs(M + "/h", exist_ok=True); nm = lambda i: M + "/h/m-%05d-of-%05d.gguf" % (i + 1, NS); H = nm(0); os.symlink(SH + "/main.gguf", nm(0)); os.symlink(M + "/ngram.bin", nm(1)); say("disk", sh("du -sh /tmp").split()[0], sh("df -h /tmp | tail -1").split())
'''
ONE = r'''def one(name, spec, extra=""):
    who = {}
    for s in spec.split(","):
        k, r = s.split(":")
        for l in (range(int(r.split("-")[0]), int(r.split("-")[1]) + 1) if "-" in r else map(int, r.split("+"))): who[l] = k
    assert sorted(who) == list(range(40)), spec
    for l, k in who.items():
        os.path.lexists(nm(l + 2)) and os.remove(nm(l + 2)); p = "%s/%s%02d.gguf" % (SH, k, l); assert os.path.exists(p), p; os.symlink(p, nm(l + 2))
    say("built", name, spec, "experts %.3f GiB" % (sum(MEM[k, l] for l, k in who.items()) / 2**30)); return run(name, ["test", H, W + "/jobs.jsonl", REF, "%s/%s.jsonl" % (W, name)], extra)
'''
SP = {"u": '"u": (U, "UD-IQ3_S/Qwen4-35B-A3B-UD-IQ3_S-00001-of-00002.gguf", UR)', "v": '"v": (U, "UD-IQ2_M/Qwen4-35B-A3B-UD-IQ2_M-00001-of-00002.gguf", UR)', "w": '"w": (U, "UD-IQ3_XXS/Qwen4-35B-A3B-UD-IQ3_XXS-00001-of-00002.gguf", UR)', "g": '"g": (I, "Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf", "5b8788d17dd22efd7ba0b78c05ac2d02ce35a121")'}
for d, ks in (("swa", "guv"), ("swb", "gvw")):
    p = X + "/" + d + "/run.py"; s = open(p).read()
    i = s.index("DL = ["); j = s.index("\n", i); s = s[:i] + 'DL = [(U, "UD-IQ3_S/Qwen4-35B-A3B-UD-IQ3_S-00002-of-00002.gguf", "ngram.bin", UR)]\nSRCS = {' + ", ".join(SP[k] for k in ks) + "}" + s[j:]
    i = s.index('os.makedirs(M + "/h", exist_ok=True); os.replace('); j = s.index("\n", i); s = s[:i] + NEW.strip("\n") + s[j:]
    i = s.index("def one("); j = s.index("\n\n", i); s = s[:i] + ONE.rstrip("\n") + s[j:]
    if d == "swb": s = rep(s, 'os.remove(M + "/w.gguf")', '[os.remove("%s/w%02d.gguf" % (SH, l)) for l in range(40)]')
    compile(s, p, "exec"); open(p, "w").write(s); print(d, len(s), "mk.py" in s.split("import json, os, subprocess")[1])
