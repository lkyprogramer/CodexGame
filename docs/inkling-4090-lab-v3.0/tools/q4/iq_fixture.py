#!/usr/bin/env python3
"""Decoder fixtures for astral-quant's IQ formats (H1, v3.0.251): real blocks of an ISTA GSQ-RCO GGUF, decoded by
llama.cpp's own dequantize_row_* (libggml-base, through ctypes), the bit-exact reference the Rust decoders must match.

usage: <venv-convert python> -I iq_fixture.py <libggml-base.so> <gguf (first file)> <out dir>

For each of IQ1_M, IQ2_XXS, IQ2_XS, IQ2_S, IQ3_XXS and IQ3_S: the routed-expert tensors of that type, 8 blocks spread
over them (tensor, expert, row chosen by a fixed stride), written as iq_<type>.bin (the blocks) and iq_<type>.f32 (the
C reference, little-endian). gguf-py's numpy decoder is run on the same blocks as an independent check (max |diff|).
"""
import ctypes
import os
import sys

import numpy as np
from gguf import GGUFReader
from gguf.constants import GGMLQuantizationType as T
from gguf.quants import dequantize

TYPES = [(T.IQ1_M, 'iq1_m', 56), (T.IQ2_XXS, 'iq2_xxs', 66), (T.IQ2_XS, 'iq2_xs', 74), (T.IQ2_S, 'iq2_s', 82),
         (T.IQ3_XXS, 'iq3_xxs', 98), (T.IQ3_S, 'iq3_s', 110)]
NBLK = 8


def main():
    lib, path, out = sys.argv[1:4]
    g = ctypes.CDLL(lib)
    r = GGUFReader(path)
    os.makedirs(out, exist_ok=True)
    for ty, name, bsz in TYPES:
        ts = [t for t in r.tensors if t.tensor_type == ty and '_exps' in t.name and not t.name.startswith('blk.40.')]
        if not ts:
            sys.exit('no expert tensor of type %s' % name)
        blocks = []
        for k in range(NBLK):
            t = ts[(k * 7) % len(ts)]
            raw = np.asarray(t.data).reshape(-1).view(np.uint8)
            nb = raw.size // bsz
            j = (k * 104729 + 13) % nb
            blocks.append((t.name, j, bytes(raw[j * bsz:(j + 1) * bsz])))
        data = b''.join(b for _, _, b in blocks)
        y = np.zeros(NBLK * 256, dtype=np.float32)
        fn = getattr(g, 'dequantize_row_' + name)
        fn.restype = None
        fn.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int64]
        buf = ctypes.create_string_buffer(data, len(data))
        fn(ctypes.cast(buf, ctypes.c_void_p), y.ctypes.data_as(ctypes.c_void_p), ctypes.c_int64(y.size))
        py = dequantize(np.frombuffer(data, dtype=np.uint8), ty).reshape(-1).astype(np.float32)
        open(os.path.join(out, 'iq_%s.bin' % name), 'wb').write(data)
        open(os.path.join(out, 'iq_%s.f32' % name), 'wb').write(y.astype('<f4').tobytes())
        print(name, 'blocks', ', '.join('%s#%d' % (n, j) for n, j, _ in blocks[:3]), '...',
              'gguf-py max|diff| %.3g' % float(np.max(np.abs(py - y))), 'bitwise_equal %s' % bool(np.array_equal(py.view(np.uint32), y.view(np.uint32))),
              'absmax %.4g' % float(np.max(np.abs(y))))


if __name__ == '__main__':
    main()
