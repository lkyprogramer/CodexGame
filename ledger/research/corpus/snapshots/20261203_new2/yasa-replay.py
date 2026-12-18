#!/usr/bin/env python3
"""Replay numeric source rows and a synthetic RotG4 witness using Python stdlib.

The codec arithmetic is double precision except BF16 metadata. It is an
independent scalar model, not a bit-exact CUDA emulator or a speed benchmark.
"""
from bisect import bisect_left
from hashlib import sha256
from math import comb, exp, sqrt
from pathlib import Path
from statistics import mean
import json
import random
import re
import struct

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parent.parent / "repos/yasakani-dev__yasakani"
ROT = (SOURCE / "src/inkling2/ink2_kv_rotg4.inc").read_text()


def table(function, letter):
    body = ROT.split(function + "(", 1)[1]
    values = re.search(rf"{letter}\[\d+\] = \{{(.*?)\}}", body, re.S)[1]
    return [float(v.strip().removesuffix("f")) for v in values.split(",")]


CENTERS = [table(f"rotg4_{kind}4_pos", "T") for kind in ("g", "m")]
THRESHOLDS = [table(f"rotg4_quant_pos_{kind}4", "M") for kind in ("g", "m")]
POLY = [float(re.search(rf"#define ROTG4_POLY_{p}\s+([^f]+)f", ROT)[1]) for p in "ABDE"]


def bf16(value):
    bits, = struct.unpack("<I", struct.pack("<f", value))
    return (bits + 0x7fff + ((bits >> 16) & 1)) >> 16


def bf16_value(code):
    return struct.unpack("<f", struct.pack("<I", code << 16))[0]


def sign(index):
    u32 = (1 << 32) - 1
    bits = ((index * 0x9e3779b9) & u32) ^ 0x7f4a7c15
    bits = ((bits ^ (bits >> 16)) * 0x85ebca6b) & u32
    return -1 if (bits ^ (bits >> 13)) & 1 else 1


def rotate(vector, inverse=False):
    result = list(vector) if inverse else [sign(i) * x for i, x in enumerate(vector)]
    for half in (1, 2, 4, 8, 16, 32, 64):
        for base in range(0, 128, 2 * half):
            for i in range(base, base + half):
                lo, hi = result[i], result[i + half]
                result[i], result[i + half] = lo + hi, lo - hi
    return [x * (sign(i) if inverse else 1) / sqrt(128) for i, x in enumerate(result)]


def dot(a, b):
    return sum(x * y for x, y in zip(a, b, strict=True))


def writer(vector, mode):
    groups = [vector[i:i + 32] for i in range(0, 128, 32)]
    centers, thresholds = CENTERS[mode], THRESHOLDS[mode]
    scales = []
    for group in groups:
        absolute = [abs(x) for x in group]
        amax = max(absolute)
        if amax <= 1e-12:
            scales.append(0.0)
            continue
        if mode:
            initial = [amax / 2.72727275 * m for m in (0.92, 1.02)]
        else:
            rms = sqrt(dot(group, group) / 32 + 1e-24)
            initial = [rms * m for m in (0.84, 0.96, 1.09, 1.22)]
        candidates = []
        for scale in initial:
            c = [centers[bisect_left(thresholds, x / scale)] for x in absolute]
            xc = dot(absolute, c)
            fit = xc / dot(c, c)
            candidates.append((fit * xc, fit))
        scales.append(max(candidates, key=lambda pair: pair[0])[1])

    code = bf16(max(scales)) if max(scales) > 1e-12 else 0
    maximum = bf16_value(code)
    ratios = [min(63, max(0, round(scale * 63 / maximum))) if maximum else 0 for scale in scales]
    meta = code | (mode << 15)
    payload, errors = [], []
    for group_index, (group, ratio) in enumerate(zip(groups, ratios, strict=True)):
        meta |= ratio << (16 + group_index * 6)
        scale = maximum * ratio / 63
        for x in group:
            k = bisect_left(thresholds, abs(x) / scale) if scale else 0
            nibble = 7 - k if x < 0 else 8 + k
            payload.append(nibble if maximum else 0)
            errors.append((x - (-1 if x < 0 else 1) * centers[k] * scale) ** 2)
    packed = bytes(payload[i] | (payload[i + 1] << 4) for i in range(0, len(payload), 2))
    return mean(errors), packed + struct.pack("<Q", meta)


def reader(blob):
    assert len(blob) == 72
    meta, = struct.unpack("<Q", blob[64:])
    mode = (meta >> 15) & 1
    maximum = bf16_value(meta & 0x7fff)
    result = []
    for index, byte in enumerate(blob[:64]):
        scale = maximum * ((meta >> (16 + 6 * (index // 16))) & 63) / 63
        for nibble in (byte & 15, byte >> 4):
            x = nibble - 7.5
            a, b, d, e = (1 / 2.75, 0, 0, 0) if mode else POLY
            result.append(scale * x * (a + x*x * (b + x*x * (d + x*x * e))))
    return result


def paired_test(label, source, target):
    gains = [i for i in source if target[i] and not source[i]]
    losses = [i for i in source if source[i] and not target[i]]
    n = len(gains) + len(losses)
    p = min(1.0, 2 * sum(comb(n, k) for k in range(min(len(gains), len(losses)) + 1)) / 2 ** n)
    print(f"{label}: gains={gains}, losses={losses}, exact two-sided p={p:.3f}")


def summarize_aime():
    data = json.loads((HERE / "yasa-aime2025.json").read_text())
    passed = {}
    for name, arm in data["arms"].items():
        raw = (SOURCE.parent / "jasontitus__loopedqwen" / arm["path"]).read_bytes()
        assert sha256(raw).hexdigest() == arm["raw_sha256"]
        *raw_rows, raw_summary = map(json.loads, raw.splitlines())
        columns = ("i", "passed_24k", "passed_64k", "tokens", "finish_24k", "finish_64k")
        rows = arm["rows"]
        assert rows == [[row[column] for column in columns] for row in raw_rows]
        assert raw_summary == arm["summary"]
        assert [row[0] for row in rows] == list(range(30))
        passed[name] = {row[0]: row[1] for row in rows}
        wins24, wins64 = (sum(row[cap] for row in rows) for cap in (1, 2))
        assert (wins24, wins64) == (arm["summary"]["passed_24k"], arm["summary"]["passed_64k"])
        caps = sum(row[4] == "length" for row in rows)
        non_stop_correct = sum(row[1] and row[4] == "length" for row in rows)
        print(f"{name}: 24K {wins24}/30, 64K {wins64}/30, 24K length={caps} (correct={non_stop_correct}), "
              f"row tokens mean={mean(row[3] for row in rows):.2f}, summary={arm['summary']['mean_tokens']:.2f}")
    paired_test("Stock vs T3+CD @24K", passed["T1"], passed["v31_T3_cd015"])
    paired_test("T2 CD-only @24K", passed["v31_T2"], passed["v31_T2_cd025"])
    paired_test("T3 CD-only @24K", passed["v31_T3"], passed["v31_T3_cd015"])
    pairs_a = dict(enumerate([True] * 20 + [False] * 10))
    pairs_b = dict(enumerate([True] * 19 + [False] + [True] * 4 + [False] * 6))
    paired_test("Yasakani v0.4.4 Quality contingency (indices constructed, question IDs unknown)", pairs_a, pairs_b)


def near(key, query, tags, sinks=16, hot=256):
    if key < sinks:
        return key
    slot = key % len(tags)
    return sinks + slot if key > query - hot and tags[slot] == key + 1 else -1


def synthetic():
    rng = random.Random(1140)
    gaussian = [rng.gauss(0, 1) for _ in range(128)]
    uniform_code_centers = [CENTERS[1][i % 8] * (-1 if i % 2 else 1) for i in range(128)]
    chosen = []
    for name, vector in (("gaussian", gaussian), ("midrise centers", uniform_code_centers)):
        # These fixtures describe values after the forward transform.
        unrotated = rotate(vector, inverse=True)
        assert max(abs(a - b) for a, b in zip(vector, rotate(unrotated), strict=True)) < 1e-12
        ref = list(map(reader, (writer(vector, 0)[1], writer(vector, 1)[1])))
        results = [writer(vector, mode) for mode in (0, 1)]
        choice = int(results[1][0] < results[0][0])
        chosen.append(choice)
        print(f"{name}: Gauss4 sse/128={results[0][0]:.9f}, MidRise16 sse/128={results[1][0]:.9f}, mode={choice}")
        assert abs(mean((x - y) ** 2 for x, y in zip(vector, ref[choice], strict=True)) - results[choice][0]) < 1e-5
    assert set(chosen) == {0, 1}
    tags = [0] * 320
    tags[44] = 45
    assert near(44, 299, tags) >= 0 and near(44, 300, tags) == -1
    hot = [bf16_value(bf16(x)) for x in gaussian]
    cold = reader(min((writer(gaussian, mode) for mode in (0, 1)), key=lambda r: r[0])[1])
    # Identical zero scores for one data key and one learned sink with zero V.
    by_row = rotate([v / (1 + exp(0)) for v in hot], inverse=True)
    by_tile = rotate([v / (1 + exp(0)) for v in cold], inverse=True)
    delta = max(abs(x - y) for x, y in zip(by_row, by_tile, strict=True))
    assert delta > 0.01
    tags[44] = 365
    assert near(44, 299, tags) == -1 and near(0, 300, tags) == 0
    print(f"key=44, rows=299/300: near for 299 alone, cold for shared tile; inverse attention max abs delta={delta:.6f}")
    print("Negative control: wrapped tag rejects stale BF16 row; sink ignores hot tag.")


def capacity():
    w_old, w_new = 8 * 8 * 2 * 132, 8 * 8 * 2 * 72
    mib = 2 ** 20
    for tokens in (131072, 204800, 262144):
        print(f"{tokens} positions Windows: base delta={(w_old-w_new)*tokens/mib:.3f} MiB; "
              f"published budget incl draft={(w_old+10240)*tokens/mib:.3f} -> {(w_new+10240)*tokens/mib:.3f} MiB")
    print(f"cold per token: Win base={w_new}, Win + FP32 official MTP={w_new+8*128*2*4}, "
          f"Linux + BF16 official MTP={w_new+8*128*2*2} B")
    print(f"Windows 16K->32K observed=296 MiB, budget predicts={(w_new+10240)*16384/mib:.0f}, "
          f"raw KV slopes predicts={(w_new+8192)*16384/mib:.0f}")
    print(f"WSL2 16K->32K observed=208 MiB, raw KV slopes predicts={(w_new+4096)*16384/mib:.0f} MiB")


if __name__ == "__main__":
    summarize_aime()
    synthetic()
    capacity()
