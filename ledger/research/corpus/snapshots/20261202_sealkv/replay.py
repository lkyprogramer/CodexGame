"""Replay the SealKV study's arithmetic and synthetic witnesses. Run from the Lab root."""
from math import exp, fsum, sqrt
from pathlib import Path
from random import Random
import re

GIB = 2**30
MIB = 2**20
GLOBAL_SLOTS = 8
KV_HEADS = 8
PREFIX = 128
DENSE_PAIR = 512
KV8_PAIR = 264


def sealed_end(length):
    """Exclusive upper bound of the paper's compressed reader region for length >= 384."""
    return ((length + 31) // 32) * 32 - 256


def cache_bytes(length, packed_pair):
    sealed = sealed_end(length) - PREFIX
    return GLOBAL_SLOTS * KV_HEADS * (sealed * packed_pair + (length - sealed) * DENSE_PAIR)


for length in (131072, 204800, 205824):
    kv8 = length * GLOBAL_SLOTS * KV_HEADS * KV8_PAIR
    sizes = [kv8] + [cache_bytes(length, width) for width in (141, 109, 77)]
    print(f"{length} positions KV8/K4V4/K4V2/K2V2 GiB:", *(f"{size/GIB:.5f}" for size in sizes))

length = 204800
group16 = 2 * (64 + 8)
saving = cache_bytes(length, group16) - cache_bytes(length, 141)
print(f"Same protected rows, K4V4 vs group16 saving MiB: {saving/MIB:.5f}")
unprotected = length * GLOBAL_SLOTS * KV_HEADS * group16
print(f"Prior unprotected group16 vs K4V4 saving MiB: {(unprotected-cache_bytes(length, 141))/MIB:.5f}")

matrix = Path("tools/t53/results/matrix.txt").read_text().splitlines()
row, = [row for row in matrix if row.startswith("cur plain 204800 1 ")]
timing = re.search(r"prompt 204800 tok in ([\d.]+) s; decode (\d+) tok at ([\d.]+) tok/s", row)
assert timing is not None, row
prefill, output_tokens, rate = map(float, timing.groups())
decode = output_tokens / rate
print(f"T53 run 1 prefill/decode seconds: {prefill:.3f} {decode:.3f}")
print(f"T53 cold prefilling + decoding, decode share: {100*decode/(prefill+decode):.2f}%")

rng = Random(20261202)


def vector(size):
    return [rng.uniform(-1, 1) for _ in range(size)]


def dot(left, right):
    return fsum(a * b for a, b in zip(left, right))


# Dense reconstruction and online block compensation include one zero-logit, zero-value virtual sink.
# Vectors are synthetic, with two whole 16-row blocks and a visible part of a third.
max_error = 0.0
for sample in range(64):
    dim, length = 8, 33 + sample % 16
    query, sink = vector(dim), vector(1)[0]
    key_mean = [vector(dim) for _ in range(3)]
    value_mean = [vector(dim) for _ in range(3)]
    keys = [vector(dim) for _ in range(length)]
    values = [vector(dim) for _ in range(length)]
    bias = vector(length)

    logits = [dot(query, [a + b for a, b in zip(keys[t], key_mean[t // 16])]) / sqrt(dim)
              + bias[t] - sink for t in range(length)]
    weights = [exp(logit) for logit in logits]
    dense = [fsum(weights[t] * (values[t][j] + value_mean[t // 16][j]) for t in range(length))
             / (1 + fsum(weights)) for j in range(dim)]

    maximum, normalizer, numerator = 0.0, 1.0, [0.0] * dim
    for block, start in enumerate(range(0, length, 16)):
        positions = range(start, min(length, start + 16))
        shift = dot(query, key_mean[block]) / sqrt(dim)
        scores = [dot(query, keys[t]) / sqrt(dim) + shift + bias[t] - sink for t in positions]
        next_maximum = max(maximum, max(scores))
        rescale = exp(maximum - next_maximum)
        weights = [exp(score - next_maximum) for score in scores]
        mass = fsum(weights)
        numerator = [rescale * numerator[j] + fsum(w * values[t][j] for w, t in zip(weights, positions))
                     + mass * value_mean[block][j] for j in range(dim)]
        normalizer = normalizer * rescale + mass
        maximum = next_maximum
    max_error = max(max_error, *(abs(x - y / normalizer) for x, y in zip(dense, numerator)))
assert max_error < 1e-12, max_error
print(f"64 synthetic fp64 cases, maximum absolute error: {max_error:.3e}")

# At query length 417 the selected historical row has half the softmax mass.
# All other real rows and the virtual sink have weight 1 and value 0.
def read_witness(frame_length):
    query_length, row = 417, 160
    weight = query_length
    value = 1 if PREFIX <= row < sealed_end(frame_length) else 2
    return weight * value / (weight + (query_length - 1) + 1)


assert (sealed_end(416), sealed_end(417)) == (160, 192)
per_query, stale_frame = read_witness(417), read_witness(416)
assert (per_query, stale_frame) == (0.5, 1.0)
print(f"N=417 per-query vs stale frame output: {per_query:.1f} {stale_frame:.1f}")
