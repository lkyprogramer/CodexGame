#!/usr/bin/env python3
"""XM-01 runner: tokenize XM plan items for an engine's xm-score command, run it, verify the lines.

  jobs  <plan dir> <corpus dir> <tokenizer.json> <jobs.jsonl> --suite e1|e3 --profile <name>
  run   <plan dir> <corpus dir> <tokenizer.json> <model> <astral binary> <out.jsonl>
        --suite e1|e3 --profile <name> --commit <engine commit> [--asset-sha <sha256>] [--rounds n]

Tokenization follows the XM-00 contract: raw text, no BOS, no chat template, and special-token
strings encoded as text (the tokenizer's added tokens are dropped before encoding, as tiktoken's
encode_ordinary does). Only byte-level BPE tokenizers are accepted; every token is mapped back to
its bytes and the window must be rebuilt exactly (reconstruct_ok). A token belongs to the scored
part when it starts at or after the window's score offset.

The engine runs with a clean environment: the inherited ASTRAL_* and XM_* variables are dropped and
only the profile's variables plus the XM_* identity are set, so a stray variable cannot change the
numerics behind a profile label. Needs the `tokenizers` package; run with python -I.
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import xm  # noqa: E402  (same directory; standard library only)


def byte_decoder():
    """Inverse of the GPT-2 byte-level alphabet: unicode character -> byte."""
    bs = list(range(33, 127)) + list(range(161, 173)) + list(range(174, 256))
    cs = bs[:]
    n = 0
    for b in range(256):
        if b not in bs:
            bs.append(b)
            cs.append(256 + n)
            n += 1
    return {chr(c): b for b, c in zip(bs, cs)}


def token_bytes(tok_json):
    """id -> bytes for every vocabulary entry of a byte-level BPE tokenizer.json."""
    pre = json.dumps(tok_json.get("pre_tokenizer"))
    if tok_json["model"].get("type") != "BPE" or '"ByteLevel"' not in pre or tok_json["model"].get("byte_fallback"):
        raise SystemExit("xm_run: only byte-level BPE tokenizers are supported")
    dec = byte_decoder()
    out = {}
    for s, i in tok_json["model"]["vocab"].items():
        try:
            out[i] = bytes(dec[c] for c in s)
        except KeyError:
            out[i] = None  # not a byte-level string; must never be produced from text
    return out


def attribute(pieces, rel):
    """Byte offset of each token, and the index of the first token starting at or after rel."""
    offs, o = [], 0
    for p in pieces:
        offs.append(o)
        o += len(p)
    first = next((i for i, x in enumerate(offs) if x >= rel), None)
    return offs, first


def load_tokenizer(path):
    from tokenizers import Tokenizer  # imported here so xm_run's pure helpers need only the stdlib
    tj = json.loads(Path(path).read_text(encoding="utf-8"))
    tb = token_bytes(tj)
    tj = dict(tj, added_tokens=[])
    return Tokenizer.from_str(json.dumps(tj)), tb


def make_jobs(plan, corpus_dir, tok_path, suite, env):
    tok, tb = load_tokenizer(tok_path)
    data = {k: (Path(corpus_dir) / (k + ".txt")).read_bytes() for k in plan["corpora"]}
    kinds = ("e1s", "e1l") if suite == "e1" else ("e3",)
    jobs = []
    for it in plan["items"]:
        if it["kind"] not in kinds:
            continue
        w = data[it["corpus"]][it["start"]:it["end"]]
        if xm.sha(w) != it["sha256"]:
            raise SystemExit("%s: corpus bytes differ from the plan" % it["id"])
        ids = tok.encode(w.decode("utf-8"), add_special_tokens=False).ids
        pieces = [tb.get(i) for i in ids]
        ok = all(p is not None for p in pieces) and b"".join(pieces) == w
        row = {"item": it["id"], "window_sha256": xm.sha(w), "reconstruct_ok": ok, "env": env}
        job = {"item": it["id"], "kind": it["kind"], "ids": ids, "prompt_bytes": len(w), "row": row}
        if it["kind"] == "e3":
            job["decode_tokens"] = it["decode_tokens"]
        else:
            if not ok:
                raise SystemExit("%s: tokens do not rebuild the window" % it["id"])
            offs, first = attribute(pieces, it["score_from"] - it["start"])
            if first is None or first < 1:
                raise SystemExit("%s: no scored token after a non-empty context" % it["id"])
            row["first_scored_byte"] = it["start"] + offs[first]
            job["first"] = first
            job["scored_bytes"] = it["end"] - row["first_scored_byte"]
        jobs.append(job)
    return jobs


def sha_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 24), b""):
            h.update(b)
    return h.hexdigest()


def profile_env(name):
    pr = xm.CONTRACT["profiles"].get(name)
    if pr is None:
        raise SystemExit("unknown profile %r" % name)
    return dict(pr["env"])


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("jobs", "run"):
        p = sub.add_parser(name)
        p.add_argument("plan")
        p.add_argument("corpus")
        p.add_argument("tokenizer")
        if name == "run":
            p.add_argument("model")
            p.add_argument("binary")
        p.add_argument("out")
        p.add_argument("--suite", choices=("e1", "e3"), required=True)
        p.add_argument("--profile", required=True)
        if name == "run":
            p.add_argument("--commit", required=True)
            p.add_argument("--asset-sha")
            p.add_argument("--rounds", type=int, default=1)
    a = ap.parse_args(argv)
    plan = json.loads((Path(a.plan) / "plan.json").read_text())
    penv = profile_env(a.profile)
    jobs = make_jobs(plan, a.corpus, a.tokenizer, a.suite, penv)
    if a.cmd == "jobs":
        Path(a.out).write_text("".join(json.dumps(j) + "\n" for j in jobs))
        print("%d jobs" % len(jobs))
        return 0
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ASTRAL_", "XM_"))}
    env.update(penv)
    env.update({"XM_ENGINE_COMMIT": a.commit, "XM_BINARY_SHA256": sha_file(a.binary), "XM_MODEL_ID": penv["XM_MODEL"],
                "XM_ASSET_SHA256": a.asset_sha or sha_file(a.model), "XM_PROFILE": a.profile,
                "XM_TOKENIZER_SHA256": sha_file(a.tokenizer)})
    out = Path(a.out)
    jobs_path = out.with_suffix(".jobs.jsonl")
    jobs_path.write_text("".join(json.dumps(j) + "\n" for j in jobs))
    bad = 0
    for r in range(1, a.rounds + 1):
        dest = out if a.rounds == 1 else out.with_name("%s.r%d%s" % (out.stem, r, out.suffix))
        subprocess.run([a.binary, "xm-score", a.model, str(jobs_path), str(dest)], env=env, check=True)
        problems = xm.verify(plan, xm.load_results(dest))
        print("%s: %s" % (dest, "verified" if not problems else "%d problem(s)" % len(problems)))
        for q in problems[:40]:
            print("  " + q)
        bad += bool(problems)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
