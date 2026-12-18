#!/usr/bin/env python3
"""xm-score for Strata (profile qwen4/strata/ud-q4km, XM-00d): one `strata` generate run per E3 job.

  strata_xm.py xm-score WORKDIR JOBS OUT

WORKDIR holds links to the strata executable's directory (bin/), the trunk view (trunk.gguf), the pack (pack/), the
expert profile (expert-profile.bin) and the PLE shard (ple.gguf).  bin/strata must have the sha256 in
XM_STRATA_BIN_SHA256.  The engine arguments are XM_STRATA_ARGS with {trunk}, {pack}, {profile} and {ple} filled in;
this script adds --tokens-file, --max-new (decode_tokens), --max-context (the longest job plus its decode, rounded up
to 256, the same for every job, as the other engines size their caches) and --greedy.  Strata reads many STRATA_*
variables, so the engine runs with all of them removed.  Strata's generate mode decodes --max-new tokens whatever it
emits (end-of-turn stops only with --stop-eos).

Only E3 jobs: Strata gives no exact per-token loss over the plan's windows; Qwen4 E1 runs on qwen4/llamacpp/ud-q4km.
Strata prints (engine/src/program/generate.cpp, v0.2.26):
  output  : <ids>
  decode   N tokens in X ms  ->  ...       X: the decode positions, the last prompt position (first token) included
  prefill  M tokens in P ms  ->  ...  (time to first token T ms)    P: prompt positions 0 .. n-2
The receipt's phases: prefill = P, ttft = T, decode = X - (T - P), the output_tokens - 1 steps after the first token,
as in astral and xm-llama-score.  The raw numbers are kept in the line's "strata" field.
Standard library only; run with python -I.
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SCHEMA = "astral.run_receipt.v1"
FORBIDDEN = {"--tokens", "--tokens-file", "--max-new", "--max-context", "--seed", "--top-k", "--top-p", "--temperature",
             "--serve", "--stop-eos", "--eos-ids", "--mtp", "--spec", "--draft", "--dump-logits"}


def sha_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 24), b""):
            h.update(b)
    return h.hexdigest()


def is_hex(s, lo, hi):
    return isinstance(s, str) and lo <= len(s) <= hi and all(c in "0123456789abcdef" for c in s)


def parse_report(text):
    """(output ids, (decoded, decode ms), (prefill tokens, prefill ms, ttft ms)) from strata's stdout."""
    out = dec = pre = None
    for line in text.splitlines():
        m = re.match(r"^output\s*:(.*)$", line)
        if m:
            out = [int(x) for x in m.group(1).split()]
        m = re.match(r"^decode\s+(\d+) tokens in ([0-9.]+) ms", line)
        if m:
            dec = (int(m.group(1)), float(m.group(2)))
        m = re.match(r"^prefill\s+(\d+) tokens in ([0-9.]+) ms .*time to first token ([0-9.]+) ms", line)
        if m:
            pre = (int(m.group(1)), float(m.group(2)), float(m.group(3)))
    if out is None or dec is None or pre is None:
        raise ValueError("strata report: the output, decode or prefill line is missing")
    return out, dec, pre


def phases(n_prompt, n_out, dec, pre):
    decoded, total_ms = dec
    pre_tokens, prefill_ms, ttft_ms = pre
    first = ttft_ms - prefill_ms
    if decoded != n_out or pre_tokens != n_prompt - 1 or first < 0 or total_ms < first:
        raise ValueError("strata report: %d decoded of %d, %d prefill tokens of %d, first step %.3f ms of %.3f"
                         % (decoded, n_out, pre_tokens, n_prompt - 1, first, total_ms))
    return [("prefill", prefill_ms), ("ttft", ttft_ms), ("decode", total_ms - first)]


def receipt(ident, job, ph):
    for k, ms in ph:
        if not (ms == ms and 0 <= ms < float("inf")):
            raise ValueError("%s: phase %s %r" % (job["item"], k, ms))
    return {"schema": SCHEMA, "identity": dict(ident, template_sha256=None, sampling="greedy", effort=None),
            "workload": {"suite": "xm-e3", "case_id": job["item"], "prompt_bytes": job["prompt_bytes"],
                         "prompt_tokens": len(job["ids"]), "output_tokens": job["decode_tokens"]},
            "phases": [{"phase": k, "ms": ms} for k, ms in ph],
            "memory": {"ledger": [], "device_peak_bytes": None, "host_rss_bytes": None}, "spec": None, "quality": None}


def identity():
    e = os.environ
    ident = {"engine_commit": e.get("XM_ENGINE_COMMIT", ""), "binary_sha256": e.get("XM_BINARY_SHA256", ""),
             "model_id": e.get("XM_MODEL_ID", ""), "asset_manifest_sha256": e.get("XM_ASSET_SHA256", ""),
             "numerics_profile": e.get("XM_PROFILE", ""), "tokenizer_sha256": e.get("XM_TOKENIZER_SHA256", "")}
    bad = [k for k in ("binary_sha256", "asset_manifest_sha256", "tokenizer_sha256") if not is_hex(ident[k], 64, 64)]
    bad += [] if is_hex(ident["engine_commit"], 7, 40) else ["engine_commit"]
    bad += [k for k in ("model_id", "numerics_profile") if not ident[k].strip()]
    if bad:
        raise SystemExit("strata_xm: incomplete identity: " + " ".join(bad))
    return ident


def engine_args(template, work):
    fill = {"trunk": str(work / "trunk.gguf"), "pack": str(work / "pack"), "profile": str(work / "expert-profile.bin"),
            "ple": str(work / "ple.gguf")}
    words = [w.format(**fill) for w in template.split()]
    bad = sorted(FORBIDDEN.intersection(words))
    if bad:
        raise SystemExit("strata_xm: XM_STRATA_ARGS may not set " + " ".join(bad))
    return words


def main(argv):
    if len(argv) != 5 or argv[1] != "xm-score":
        print("usage: strata_xm.py xm-score WORKDIR JOBS OUT", file=sys.stderr)
        return 2
    work, jobs_path, out_path = Path(argv[2]), argv[3], argv[4]
    ident = identity()
    exe = work / "bin" / "strata"
    if sha_file(exe) != os.environ.get("XM_STRATA_BIN_SHA256"):
        raise SystemExit("strata_xm: %s does not have the profile's sha256" % exe)
    args = engine_args(os.environ.get("XM_STRATA_ARGS", ""), work)
    jobs = [json.loads(l) for l in Path(jobs_path).read_text().splitlines() if l.strip()]
    if not jobs or any(j.get("kind") != "e3" for j in jobs):
        raise SystemExit("strata_xm: E3 jobs only (Qwen4 E1 runs on qwen4/llamacpp/ud-q4km)")
    cap = max(len(j["ids"]) + j["decode_tokens"] + 1 for j in jobs)
    cap = (cap + 255) // 256 * 256
    env = {k: v for k, v in os.environ.items() if not k.startswith("STRATA_")}
    env["LD_LIBRARY_PATH"] = str(exe.parent) + (":" + env["LD_LIBRARY_PATH"] if env.get("LD_LIBRARY_PATH") else "")
    t_all = time.time()
    with open(out_path, "w") as w, tempfile.TemporaryDirectory() as td:
        for n, j in enumerate(jobs):
            tf = Path(td) / "tokens.txt"
            tf.write_text(",".join(str(i) for i in j["ids"]))
            cmd = [str(exe)] + args + ["--tokens-file", str(tf), "--max-new", str(j["decode_tokens"]), "--max-context", str(cap),
                                       "--greedy"]
            p = subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, text=True, errors="replace")
            lines = []
            for line in p.stdout:
                lines.append(line)
                # the prefill line is the last of the report: the job ends here, before the engine's teardown
                if line.startswith("prefill "):
                    print("xm-score %d/%d %s (%.0f s)" % (n + 1, len(jobs), j["item"], time.time() - t_all), file=sys.stderr, flush=True)
            if p.wait() != 0:
                sys.stderr.write("".join(lines[-40:]))
                raise SystemExit("strata_xm: %s: strata exited with %d" % (j["item"], p.returncode))
            out, dec, pre = parse_report("".join(lines))
            if len(out) != j["decode_tokens"]:
                raise SystemExit("strata_xm: %s: %d tokens, %d asked" % (j["item"], len(out), j["decode_tokens"]))
            ph = phases(len(j["ids"]), len(out), dec, pre)
            row = dict(j["row"])
            row["output_ids"] = out
            row["strata"] = {"decoded": dec[0], "decode_ms": dec[1], "prefill_tokens": pre[0], "prefill_ms": pre[1], "ttft_ms": pre[2],
                             "max_context": cap, "args": args}
            row["receipt"] = receipt(ident, j, ph)
            w.write(json.dumps(row) + "\n")
            w.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
