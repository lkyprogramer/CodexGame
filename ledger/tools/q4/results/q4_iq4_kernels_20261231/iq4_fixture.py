"""Decoder fixture for IQ4_XS (as iq_fixture.py for the other formats): 8 real blocks of UD-IQ3_S's routed experts, decoded by llama.cpp's own dequantize_row_iq4_xs.
usage: iq4_fixture.py <libggml-base.so> <gguf> <out dir>"""
import ctypes, os, sys
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import gg
lib, path, out = sys.argv[1:4]; r = gg.read(path); f = open(path, "rb"); os.makedirs(out, exist_ok=True)
ts = sorted(n for n, (d, t, o) in r["T"].items() if t == 23 and "_exps" in n and int(n.split(".")[1]) < 40); data = b""
for k in range(8):
    d, t, o = r["T"][ts[(k * 7) % len(ts)]]; nb = gg.nbytes(d, t) // 136; j = (k * 104729 + 13) % nb; f.seek(o + j * 136); data += f.read(136); print(ts[(k * 7) % len(ts)], j)
y = np.zeros(8 * 256, np.float32); fn = ctypes.CDLL(lib).dequantize_row_iq4_xs; fn.restype = None; fn.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int64]
buf = ctypes.create_string_buffer(data, len(data)); fn(ctypes.cast(buf, ctypes.c_void_p), y.ctypes.data_as(ctypes.c_void_p), y.size)
KV = np.array([-127, -104, -83, -65, -49, -35, -22, -10, 1, 13, 25, 38, 53, 69, 89, 113], np.float32); z = []
for b in np.frombuffer(data, np.uint8).reshape(-1, 136):
    d = b[:2].view(np.float16).astype(np.float32)[0]; sh = int(b[2]) | int(b[3]) << 8
    for i in range(8):
        s = (int(b[4 + i // 2]) >> 4 * (i % 2)) & 15 | ((sh >> 2 * i) & 3) << 4; q = b[8 + 16 * i:24 + 16 * i]; dl = np.float32(d * np.float32(s - 32)); z += [dl * KV[q & 15], dl * KV[q >> 4]]
print("own decoder bit for bit:", bool((np.concatenate(z).view(np.uint32) == y.view(np.uint32)).all()), "absmax %.4g" % np.abs(y).max())
open(out + "/iq_iq4_xs.bin", "wb").write(data); open(out + "/iq_iq4_xs.f32", "wb").write(y.astype("<f4").tobytes())
