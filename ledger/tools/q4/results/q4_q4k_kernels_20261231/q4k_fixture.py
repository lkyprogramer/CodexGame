"""Decoder fixture for Q4_K (as iq4_fixture.py): 8 real blocks of UD-IQ3_S's routed experts, decoded by llama.cpp's own dequantize_row_q4_K.
usage: q4k_fixture.py <libggml-base.so> <gguf> <out dir>"""
import ctypes, os, sys
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import gg
lib, path, out = sys.argv[1:4]; r = gg.read(path); f = open(path, "rb"); os.makedirs(out, exist_ok=True)
ts = sorted(n for n, (d, t, o) in r["T"].items() if t == 12 and "_exps" in n and int(n.split(".")[1]) < 40); data = b""; print(len(ts), "tensors")
for k in range(8):
    d, t, o = r["T"][ts[(k * 7) % len(ts)]]; nb = gg.nbytes(d, t) // 144; j = (k * 104729 + 13) % nb; f.seek(o + j * 144); data += f.read(144); print(ts[(k * 7) % len(ts)], j)
y = np.zeros(8 * 256, np.float32); fn = ctypes.CDLL(lib).dequantize_row_q4_K; fn.restype = None; fn.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int64]
buf = ctypes.create_string_buffer(data, len(data)); fn(ctypes.cast(buf, ctypes.c_void_p), y.ctypes.data_as(ctypes.c_void_p), y.size)
two, one = [], []
for b in np.frombuffer(data, np.uint8).reshape(-1, 144):
    d, dm = b[:4].view(np.float16).astype(np.float32); s = b[4:16].astype(int); q = b[16:]
    for g in range(8):
        sc, m = (s[g] & 63, s[g + 4] & 63) if g < 4 else ((s[g + 4] & 15) | (s[g - 4] >> 6) << 4, (s[g + 4] >> 4) | (s[g] >> 6) << 4)
        v = (q[32 * (g // 2):32 * (g // 2) + 32] >> 4 * (g % 2)) & 15; d1, m1 = np.float32(d * np.float32(sc)), np.float32(dm * np.float32(m))
        two.append(np.float32(np.float32(d1 * v.astype(np.float32)) - m1)); one.append((float(d1) * v.astype(np.float64) - float(m1)).astype(np.float32))
for n, z in (("two roundings", two), ("fused", one)): z = np.concatenate(z); print(n, "bit for bit:", bool((z.view(np.uint32) == y.view(np.uint32)).all()), "max diff %.3g" % np.abs(z - y).max())
print("absmax %.4g" % np.abs(y).max())
z = 0; n = 0; big = 0
for t in ts[:4]:
    d, ty, o = r["T"][t]; f.seek(o); a = np.frombuffer(f.read(144 * 200000), np.uint8).reshape(-1, 144)[:, 4:16].astype(int)
    sc = np.concatenate([a[:, :4] & 63, (a[:, 8:12] & 15) | (a[:, :4] >> 6) << 4], 1); m = np.concatenate([a[:, 4:8] & 63, (a[:, 8:12] >> 4) | (a[:, 4:8] >> 6) << 4], 1)
    z += int(((sc == 0) & (m != 0)).sum()); n += sc.size
print("groups with scale 0 and offset not 0:", z, "of", n)
open(out + "/iq_q4_k.bin", "wb").write(data); open(out + "/iq_q4_k.f32", "wb").write(y.astype("<f4").tobytes())
