#!/usr/bin/env python3
"""Prepare T45 frozen prefixes from existing T20 token assets."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

VOCAB = 200058
SWA_WINDOW = 1024
PREFILL_TMAX = 2048
QITEM_ROWS = 8
DOCUMENT_NAMES = ("build.md", "autoparser.md", "speculative.md", "multimodal.md")


def prepare(raw, kind, k, tmax):
    records = json.loads(raw)
    if not isinstance(records, list):
        raise ValueError("expected a list of T20 cases")
    if kind == "documents":
        identity = [(r["case"], r["src"]) for r in records]
        if identity != list(enumerate(DOCUMENT_NAMES)) or any(type(i) is not int for i, _ in identity):
            raise ValueError("expected the four T20 D documents in frozen case order")
        sources = [r["ids"] for r in records]
        if any(len(ids) < 4097 for ids in sources):
            raise ValueError("T20 D requires at least 4097 tokens in each document")
    else:
        identity = [r["i"] for r in records]
        if identity != list(range(16)) or any(type(i) is not int for i in identity):
            raise ValueError("expected 16 archived T20 B cases in frozen case order")
        if any(len(r["gen"]) != 160 for r in records):
            raise ValueError("archived T20 B requires 160 generated tokens per case")
        # Diagnostic cover using real archived IDs concatenated into a single sequence.
        # Keeps the source offline and places the physical ring boundary within the asset.
        sources = [[t for row in records for t in row["gen"]]] * 4
    if any(type(t) is not int or not 0 <= t < VOCAB for seq in sources for t in seq):
        raise ValueError("invalid Inkling token ID")
    ring = ((SWA_WINDOW + max(tmax, QITEM_ROWS) + 63) // 64) * 64
    cases = (
        ("tile", 60, (63, 64, 65)),
        ("swa_window", SWA_WINDOW - 4, (SWA_WINDOW - 1, SWA_WINDOW, SWA_WINDOW + 1)),
        ("global", 2044, (2047, 2048, 2049)),
        ("swa_ring", ring - 4, (ring - 1, ring, ring + 1)),
    )
    manifest = []
    required = []
    for (name, prefill, positions), ids in zip(cases, sources):
        required.extend(positions)
        # Each manifest length L identifies the actual query position L - 1.
        # Put the final requested row after enough queries to observe a later round
        # even when the initial round accepts an entire draft.
        lengths = [prefill, *(pos + 1 for pos in positions), positions[-1] + 1 + k + 1]
        take = lengths[-1] + k + 1
        if len(ids) < take:
            raise ValueError(f"{name}: need {take} retained tokens for queries and trailing draft")
        manifest.append(f"{name}\t{','.join(map(str, lengths))}\t{' '.join(map(str, ids[:take]))}\n")
    return "".join(manifest), {"kind": kind, "raw_token_counts": [len(r["ids" if kind == "documents" else "gen"]) for r in records],
                                 "k": k, "tmax": tmax, "swa_window": SWA_WINDOW, "swa_ring_rows": ring,
                                 "required_query_positions": sorted(set(required))}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("asset", type=Path)
    ap.add_argument("output", type=Path, help="new directory for manifest.tsv and source.json")
    ap.add_argument("--kind", choices=("documents", "archive-b"), default="documents")
    ap.add_argument("--sha256", required=True, help="expected SHA-256 of the retained token asset")
    ap.add_argument("--k", type=int, required=True)
    ap.add_argument("--tmax", type=int, help="prefill chunk limit for both paths; default 2048 for D, 512 for B")
    a = ap.parse_args()
    tmax = a.tmax if a.tmax is not None else (PREFILL_TMAX if a.kind == "documents" else 512)
    if not re.fullmatch(r"[a-f0-9]{64}", a.sha256) or not 1 <= a.k < QITEM_ROWS or not a.k + 1 <= tmax <= PREFILL_TMAX:
        ap.error("expected SHA-256, 1..7 drafts, and k + 1 <= tmax <= 2048")
    try:
        raw = a.asset.read_bytes()
        if hashlib.sha256(raw).hexdigest() != a.sha256:
            raise ValueError("token asset SHA-256 differs from frozen identity")
        manifest, source = prepare(raw, a.kind, a.k, tmax)
        source.update(asset_sha256=a.sha256, asset_name=a.asset.name, vocab=VOCAB,
                      manifest_sha256=hashlib.sha256(manifest.encode()).hexdigest())
        a.output.mkdir()
        (a.output / "manifest.tsv").write_text(manifest)
        (a.output / "source.json").write_text(json.dumps(source, indent=2) + "\n")
    except (OSError, ValueError, KeyError, TypeError) as err:
        print(f"Manifest preparation FAIL: {err}", file=sys.stderr)
        return 1
    print(a.output / "manifest.tsv")
    return 0


if __name__ == "__main__":
    sys.exit(main())
