#!/usr/bin/env python3
"""Rust tables for the IQ decoders of astral-quant (H1, v3.0.251), generated from llama.cpp's ggml-common.h.

usage: iq_tables_gen.py <ggml-common.h> <llama.cpp commit> <out .rs>

Copies kmask_iq2xs, ksigns_iq2xs, iq2xxs_grid, iq2xs_grid, iq2s_grid, iq3xxs_grid, iq3s_grid and iq1s_grid as they are
(GGML_TABLE_BEGIN ... GGML_TABLE_END), checks each table's length, and records the header's sha256 in the output.
"""
import hashlib
import re
import sys

TABLES = [('uint8_t', 'kmask_iq2xs', 8, 'u8'), ('uint8_t', 'ksigns_iq2xs', 128, 'u8'),
          ('uint64_t', 'iq2xxs_grid', 256, 'u64'), ('uint64_t', 'iq2xs_grid', 512, 'u64'),
          ('uint64_t', 'iq2s_grid', 1024, 'u64'), ('uint32_t', 'iq3xxs_grid', 256, 'u32'),
          ('uint32_t', 'iq3s_grid', 512, 'u32'), ('uint64_t', 'iq1s_grid', 2048, 'u64')]


def main():
    hdr, commit, out = sys.argv[1:4]
    raw = open(hdr, 'rb').read()
    text = raw.decode()
    lines = ['// SPDX-License-Identifier: MIT',
             '// Copied from llama.cpp/ggml ggml-common.h (MIT License, Copyright (c) 2023-2026 The ggml authors),',
             '// commit %s, sha256 %s, by tools/q4/iq_tables_gen.py.' % (commit, hashlib.sha256(raw).hexdigest()),
             '//! Grids and sign tables of the IQ formats (generated; do not edit).', '']
    for ctype, name, size, rty in TABLES:
        m = re.search(r'GGML_TABLE_BEGIN\(%s, %s, [A-Z0-9_]+\)(.*?)GGML_TABLE_END\(\)' % (ctype, name), text, re.S)
        if not m:
            sys.exit('no table %s' % name)
        body = re.sub(r'//[^\n]*', '', m.group(1))
        vals = [int(v.rstrip('uUlL'), 0) for v in re.findall(r'0[xX][0-9a-fA-F]+[uUlL]*|\b\d+[uUlL]*\b', body)]
        if len(vals) != size:
            sys.exit('%s: %d values, expected %d' % (name, len(vals), size))
        width = {'u8': 2, 'u32': 8, 'u64': 16}[rty]
        lines.append('pub(crate) static %s: [%s; %d] = [' % (name.upper(), rty, size))
        per = {'u8': 16, 'u32': 8, 'u64': 6}[rty]
        for i in range(0, size, per):
            lines.append('    ' + ' '.join('0x%0*x,' % (width, v) for v in vals[i:i + per]))
        lines.append('];')
        lines.append('')
    open(out, 'w').write('\n'.join(lines))
    print('wrote', out, len(TABLES), 'tables')


if __name__ == '__main__':
    main()
