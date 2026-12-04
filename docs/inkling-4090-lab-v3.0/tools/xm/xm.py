#!/usr/bin/env python3
"""XM: one measurement base for Inkling and Qwen4 (contract: xm00_contract.json). Standard library only.

  corpus   <out dir> --pkg <package export> --java <commons-lang tgz> --en <T17 corpus.txt>
  plan     <corpus dir> <plan dir>
  verify   <plan dir> <results.jsonl>
  bpb      <plan dir> <results.jsonl> [<other results.jsonl>]
  e3       <plan dir> <results.jsonl, or the name before .r<n> of its rounds> [<other>]
  selftest

Texts are compared in bytes, never in tokens: a window is a byte range of a corpus, a model scores
the tokens that start at or after the window's score offset, and bits per byte is the summed loss
over ln 2 times the bytes those tokens cover. Results are JSON lines, one per plan item, each
carrying an astral.run_receipt.v1 receipt; verify rejects incomplete, altered or mislabelled ones.
"""
import argparse
import hashlib
import io
import json
import math
import random
import sys
import tarfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
CONTRACT = json.loads((HERE / "xm00_contract.json").read_text())
SCHEMA = "astral.run_receipt.v1"
LN2 = math.log(2)


def sha(b):
    return hashlib.sha256(b).hexdigest()


def cb(data, i):
    """First UTF-8 character start at or after byte i."""
    while i < len(data) and (data[i] & 0xC0) == 0x80:
        i += 1
    return i


# ---------------------------------------------------------------- corpus

def _concat(name, pieces, cap):
    out, docs = bytearray(), []
    for fname, raw in pieces:
        if cap is not None and len(out) >= cap:
            break
        raw.decode("utf-8")  # every source must be valid UTF-8
        if out:
            out += b"\n\n"
        docs.append({"name": fname, "start": len(out), "end": len(out) + len(raw), "sha256": sha(raw)})
        out += raw
    return bytes(out), {"corpus": name, "bytes": len(out), "sha256": sha(bytes(out)), "docs": docs}


def build_corpora(pkg, java_tgz, en_path, out):
    c = CONTRACT["e1"]["corpora"]
    pkg, out = Path(pkg), Path(out)
    out.mkdir(parents=True, exist_ok=False)
    zh = [(f, (pkg / f).read_bytes()) for f in c["zh"]["files"]]
    py_files = sorted(p.relative_to(pkg).as_posix() for p in (pkg / "tools").rglob("*.py")
                      if "results" not in p.relative_to(pkg).parts and p.relative_to(pkg).parts[1] not in c["py"]["exclude_dirs"])
    py = [(f, (pkg / f).read_bytes()) for f in py_files]
    java = []
    with tarfile.open(java_tgz, "r:gz") as t:
        members = sorted((m for m in t.getmembers() if m.isfile() and m.name.split("/", 1)[-1].startswith(c["java"]["prefix"])
                          and m.name.endswith(".java") and "/" not in m.name.split("/", 1)[-1][len(c["java"]["prefix"]):]), key=lambda m: m.name)
        for m in members:
            java.append((m.name.split("/", 1)[-1], t.extractfile(m).read()))
    en = [(c["en"]["source"], Path(en_path).read_bytes())]
    manifest = {"contract": "xm00", "corpora": {}}
    for name, pieces, cap in (("en", en, None), ("zh", zh, None), ("py", py, c["py"]["cap_bytes"]), ("java", java, c["java"]["cap_bytes"])):
        data, m = _concat(name, pieces, cap)
        want = c[name].get("sha256")
        if name == "en" and want and m["docs"][0]["sha256"] != want:
            raise SystemExit("en corpus: sha256 %s, the contract pins %s" % (m["docs"][0]["sha256"], want))
        (out / (name + ".txt")).write_bytes(data)
        manifest["corpora"][name] = m
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1, sort_keys=True) + "\n")
    return manifest


# ---------------------------------------------------------------- plan

def split_of(item_id):
    b = hashlib.sha256(item_id.encode()).digest()[0]
    return "dev" if b < 192 else ("accept" if b < 240 else "confirm")


def make_plan(corpus_dir):
    corpus_dir = Path(corpus_dir)
    man = json.loads((corpus_dir / "manifest.json").read_text())
    data = {k: (corpus_dir / (k + ".txt")).read_bytes() for k in man["corpora"]}
    for k, m in man["corpora"].items():
        if sha(data[k]) != m["sha256"]:
            raise SystemExit("corpus %s: sha256 differs from its manifest" % k)
    items = []

    def add(kind, cid, corpus, start, end, score_from, **extra):
        it = {"id": cid, "kind": kind, "corpus": corpus, "start": start, "end": end, "score_from": score_from,
              "sha256": sha(data[corpus][start:end]), "split": split_of(cid)}
        it.update(extra)
        items.append(it)

    e1 = CONTRACT["e1"]
    w, s, nmax = e1["short"]["window_bytes"], e1["short"]["score_from_bytes"], e1["short"]["max_windows"]
    for corpus in e1["corpora_order"]:
        d, pos, k = data[corpus], 0, 0
        while k < nmax:
            a = cb(d, pos)
            b = cb(d, a + w)
            if b > len(d) or a + w > len(d):
                break
            add("e1s", "e1s/%s/%03d" % (corpus, k), corpus, a, b, cb(d, a + s))
            pos, k = a + w, k + 1
    lg = e1["long"]
    for corpus in lg["corpora"]:
        d = data[corpus]
        for i in range(lg["positions"]):
            p = cb(d, lg["first_bytes"] + i * lg["stride_bytes"])
            end = cb(d, p + lg["score_bytes"])
            if end > len(d):
                raise SystemExit("e1l/%s: corpus too short for position %d" % (corpus, i))
            for ctx in lg["context_bytes"]:
                add("e1l", "e1l/%s/%d/%dk" % (corpus, i, ctx // 1024), corpus, cb(d, p - ctx), end, p, context=ctx, position=i)
    e3 = CONTRACT["e3"]
    for corpus, n in e3["prompts"]:
        d = data[corpus]
        add("e3", "e3/%s/%dk" % (corpus, n // 1024), corpus, 0, cb(d, n), None, decode_tokens=e3["decode_tokens"])
    ids = [i["id"] for i in items]
    assert len(ids) == len(set(ids))
    plan = {"contract": "xm00", "corpus_manifest_sha256": sha((corpus_dir / "manifest.json").read_bytes()),
            "corpora": {k: {"sha256": m["sha256"], "bytes": m["bytes"], "docs": [[x["start"], x["end"]] for x in m["docs"]]} for k, m in man["corpora"].items()},
            "items": items}
    plan["plan_id"] = sha(json.dumps(plan, sort_keys=True).encode())
    return plan


# ---------------------------------------------------------------- receipts and verify

IDENT = ("engine_commit", "binary_sha256", "model_id", "asset_manifest_sha256", "numerics_profile", "tokenizer_sha256", "sampling")


def _hex(s, lo, hi):
    return isinstance(s, str) and lo <= len(s) <= hi and all(c in "0123456789abcdef" for c in s)


def receipt_problems(r):
    """The checks of astral-obs RunReceipt::problems, on the JSON form."""
    p = []
    if r.get("schema") != SCHEMA:
        return ["receipt schema %r" % r.get("schema")]
    i, w = r.get("identity", {}), r.get("workload", {})
    if not _hex(i.get("engine_commit"), 7, 40):
        p.append("identity.engine_commit")
    for k in ("binary_sha256", "asset_manifest_sha256", "tokenizer_sha256"):
        if not _hex(i.get(k), 64, 64):
            p.append("identity." + k)
    for k, v in (("model_id", i.get("model_id")), ("numerics_profile", i.get("numerics_profile")), ("sampling", i.get("sampling")),
                 ("workload.suite", w.get("suite")), ("workload.case_id", w.get("case_id"))):
        if not isinstance(v, str) or not v.strip():
            p.append(k + " empty")
    for ph in r.get("phases", []):
        if not isinstance(ph.get("ms"), (int, float)) or not math.isfinite(ph["ms"]) or ph["ms"] < 0:
            p.append("phase " + str(ph.get("phase")))
    q = r.get("quality")
    if q is not None and (not math.isfinite(q.get("nll_nats", float("nan"))) or q["nll_nats"] < 0 or q.get("scored_tokens", 0) < 1 or q.get("scored_bytes", 0) < 1):
        p.append("quality")
    return p


def profile_of(env):
    """The contract profile whose required environment the run used, or None."""
    hits = [name for name, pr in CONTRACT["profiles"].items() if all(env.get(k) == v for k, v in pr["env"].items())
            and not any(k in env and env[k] != v for k, v in pr.get("env_absent_or", {}).items())
            and not any(k in env for k in pr.get("env_absent", []))]
    return hits[0] if len(hits) == 1 else None


def load_results(path):
    return [json.loads(l) for l in Path(path).read_text().splitlines() if l.strip()]


def verify(plan, rows):
    """Every reason these results cannot enter an XM table (empty: accepted)."""
    p = []
    items = {i["id"]: i for i in plan["items"]}
    seen = {}
    for n, row in enumerate(rows):
        iid = row.get("item")
        if iid not in items:
            p.append("line %d: unknown item %r" % (n + 1, iid))
            continue
        if iid in seen:
            p.append("%s: listed twice" % iid)
        seen[iid] = row
    kinds = {items[i]["kind"] for i in seen}
    groups = {"e1s": ("e1s", "e1l"), "e1l": ("e1s", "e1l"), "e3": ("e3",)}
    need = {i for i, it in items.items() if any(it["kind"] in groups[k] for k in kinds)}
    for i in sorted(need - set(seen)):
        p.append("%s: missing" % i)
    ident = None
    for iid, row in seen.items():
        it, r = items[iid], row.get("receipt", {})
        for q in receipt_problems(r):
            p.append("%s: receipt %s" % (iid, q))
        idv = tuple(r.get("identity", {}).get(k) for k in IDENT)
        if ident is None:
            ident = idv
        elif idv != ident:
            p.append("%s: identity differs from the first line" % iid)
        prof = profile_of(row.get("env", {}))
        if prof is None or prof != r.get("identity", {}).get("numerics_profile"):
            p.append("%s: numerics_profile %r but the environment is profile %r" % (iid, r.get("identity", {}).get("numerics_profile"), prof))
        w = r.get("workload", {})
        if w.get("case_id") != iid or w.get("prompt_bytes") != it["end"] - it["start"]:
            p.append("%s: workload does not name this item and its bytes" % iid)
        if row.get("window_sha256") != it["sha256"]:
            p.append("%s: window sha256 differs from the plan" % iid)
        if row.get("reconstruct_ok") is not True:
            p.append("%s: the tokens do not decode to the window bytes" % iid)
        if it["kind"] in ("e1s", "e1l"):
            q = r.get("quality") or {}
            f = row.get("first_scored_byte")
            if w.get("suite") != "xm-e1":
                p.append("%s: suite %r" % (iid, w.get("suite")))
            if not isinstance(f, int) or not (it["score_from"] <= f < it["score_from"] + CONTRACT["e1"]["max_token_bytes"]):
                p.append("%s: first scored byte %r outside [score_from, score_from + %d)" % (iid, f, CONTRACT["e1"]["max_token_bytes"]))
            elif q.get("scored_bytes") != it["end"] - f:
                p.append("%s: scored_bytes %r, the window has %d bytes from the first scored token" % (iid, q.get("scored_bytes"), it["end"] - f))
        else:
            if w.get("suite") != "xm-e3" or w.get("output_tokens") != it["decode_tokens"]:
                p.append("%s: suite or output tokens" % iid)
            names = [ph.get("phase") for ph in r.get("phases", [])]
            if names[:3] != ["prefill", "ttft", "decode"]:
                p.append("%s: phases %r" % (iid, names))
    return p


# ---------------------------------------------------------------- bits per byte

def _cluster(plan, it):
    """Bootstrap unit of a short window: its source document, or blocks of 8 windows when the corpus has fewer than 8 documents."""
    docs = plan["corpora"][it["corpus"]]["docs"]
    if len(docs) < 8:
        return int(it["id"].rsplit("/", 1)[1]) // 8
    f = it["score_from"]
    return next((k for k, (a, b) in enumerate(docs) if a <= f < b + 2), len(docs))


def bpb_table(plan, a, b=None, reps=10000, seed=20261204):
    items = {i["id"]: i for i in plan["items"]}
    ra = {r["item"]: r["receipt"]["quality"] for r in a if items.get(r["item"], {}).get("kind") in ("e1s", "e1l")}
    rb = {r["item"]: r["receipt"]["quality"] for r in (b or []) if items.get(r["item"], {}).get("kind") in ("e1s", "e1l")}
    groups = {}
    for iid, it in items.items():
        if it["kind"] == "e1s":
            groups.setdefault("e1s/" + it["corpus"], []).append(iid)
        elif it["kind"] == "e1l":
            groups.setdefault("e1l/%s/%dk" % (it["corpus"], it["context"] // 1024), []).append(iid)
    rng = random.Random(seed)
    out = {}
    for g, ids in sorted(groups.items()):
        by = {}
        for iid in ids:
            by.setdefault(_cluster(plan, items[iid]) if g.startswith("e1s") else items[iid]["position"], []).append(iid)
        keys = sorted(by)

        def ratio(res, ks):
            n = sum(res[i]["nll_nats"] for k in ks for i in by[k])
            m = sum(res[i]["scored_bytes"] for k in ks for i in by[k])
            return n / LN2 / m

        row = {"windows": len(ids), "clusters": len(keys)}
        if all(i in ra for i in ids):
            row["a"] = ratio(ra, keys)
        if b is not None and all(i in rb for i in ids):
            row["b"] = ratio(rb, keys)
            if "a" in row:
                d = []
                for _ in range(reps):
                    ks = [keys[rng.randrange(len(keys))] for _ in keys]
                    d.append(ratio(rb, ks) - ratio(ra, ks))
                d.sort()
                row["b_minus_a"] = row["b"] - row["a"]
                row["ci95"] = [d[int(0.025 * reps)], d[int(0.975 * reps) - 1]]
        out[g] = row
    return out


# ---------------------------------------------------------------- E3 report

def load_rounds(path):
    """The results of one E3 run: the file itself, or its rounds <stem>.r<n><suffix> in round order."""
    p = Path(path)
    if p.exists():
        return [load_results(p)]
    rs = sorted(p.parent.glob("%s.r*%s" % (p.stem, p.suffix)), key=lambda q: int(q.stem.rsplit(".r", 1)[1]))
    if not rs:
        raise SystemExit("%s: no results" % path)
    return [load_results(q) for q in rs]


def _stats(v):
    v = sorted(x for x in v if x is not None)
    if not v:
        return None
    n = len(v)
    return {"median": v[n // 2] if n % 2 else (v[n // 2 - 1] + v[n // 2]) / 2, "min": v[0], "max": v[-1], "n": n}


def e3_metrics(row):
    """Contract e3.report for one result line.  The decode phase covers output_tokens - 1 steps (the first token comes
    from the prefill), so decode tok/s and byte/s count the tokens and decoded bytes after the first."""
    r = row["receipt"]
    ph = {p["phase"]: p["ms"] for p in r.get("phases", [])}
    n = r["workload"]["output_tokens"]
    s = ph.get("decode", 0.0) / 1e3
    dev = row.get("device") or {}
    after = row.get("output_bytes_after_first")
    return {"prompt_tokens": r["workload"]["prompt_tokens"], "prefill_ms": ph.get("prefill"), "ttft_ms": ph.get("ttft"),
            "decode_tok_s": (n - 1) / s if s > 0 and n > 1 else None,
            "decode_byte_s": after / s if s > 0 and after is not None else None,
            "peak_device_mib": dev.get("peak_mib"), "power_w_mean": dev.get("power_w_mean")}


def e3_table(plan, rounds_a, rounds_b=None):
    """Per E3 prompt: median, min and max over the rounds of each metric (contract e3.report), for A and optionally B."""
    ids = [i["id"] for i in plan["items"] if i["kind"] == "e3"]

    def side(rounds):
        res = {}
        for iid in ids:
            ms = [e3_metrics(r) for rows in rounds for r in rows if r.get("item") == iid]
            if ms:
                res[iid] = {k: _stats([m[k] for m in ms]) for k in ms[0]}
        return res

    out = {"a": side(rounds_a)}
    if rounds_b is not None:
        out["b"] = side(rounds_b)
    return out


# ---------------------------------------------------------------- self test

def fake_rows(plan, corpus_dir, profile="inkling/A1/kv8", bpt=1.0):
    """Results of a stand-in model: one token per 3 bytes, loss bpt nats per byte."""
    data = {k: (Path(corpus_dir) / (k + ".txt")).read_bytes() for k in plan["corpora"]}
    env = dict(CONTRACT["profiles"][profile]["env"])
    rows = []
    for it in plan["items"]:
        d = data[it["corpus"]][it["start"]:it["end"]]
        ident = {"engine_commit": "4a2d128", "binary_sha256": "a" * 64, "model_id": "m", "asset_manifest_sha256": "b" * 64,
                 "numerics_profile": profile, "tokenizer_sha256": "c" * 64, "template_sha256": None, "sampling": "greedy", "effort": None}
        r = {"schema": SCHEMA, "identity": ident, "workload": {"suite": "xm-e3" if it["kind"] == "e3" else "xm-e1", "case_id": it["id"],
             "prompt_bytes": len(d), "prompt_tokens": (len(d) + 2) // 3, "output_tokens": it.get("decode_tokens", 0)},
             "phases": [], "memory": {"ledger": [], "device_peak_bytes": None, "host_rss_bytes": None}, "spec": None, "quality": None}
        row = {"item": it["id"], "window_sha256": sha(d), "reconstruct_ok": True, "env": env, "receipt": r}
        if it["kind"] == "e3":
            r["phases"] = [{"phase": "prefill", "ms": 1.0}, {"phase": "ttft", "ms": 1.1}, {"phase": "decode", "ms": 9.0}]
        else:
            rel = it["score_from"] - it["start"]
            first = it["start"] + ((rel + 2) // 3) * 3  # tokens start every 3 bytes
            nb = it["end"] - first
            r["quality"] = {"nll_nats": bpt * nb, "scored_tokens": max(1, (nb + 2) // 3), "scored_bytes": nb, "bits_per_byte": bpt / LN2}
            row["first_scored_byte"] = first
        rows.append(row)
    return rows


def selftest(tmp):
    """Builds a small corpus, then checks that verify accepts clean results and rejects each control."""
    tmp = Path(tmp)
    pkg = tmp / "pkg"
    c = CONTRACT["e1"]["corpora"]
    rnd = random.Random(1)
    words = ["推理", "引擎", "显存", "the", "cache", "layer", "量化", "kernel", "😀", "é"]
    for f in c["zh"]["files"]:
        (pkg / f).parent.mkdir(parents=True, exist_ok=True)
        (pkg / f).write_text(" ".join(rnd.choice(words) for _ in range(9000)))
    (pkg / "tools" / "a").mkdir(parents=True)
    (pkg / "tools" / "a" / "x.py").write_text("def f(x):\n    return x\n" * 40000)
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as t:
        for k in range(3):
            raw = ("class C%d { int f() { return %d; } }\n" % (k, k) * 9000).encode()
            ti = tarfile.TarInfo("commons-lang-x/" + c["java"]["prefix"] + "C%d.java" % k)
            ti.size = len(raw)
            t.addfile(ti, io.BytesIO(raw))
    (tmp / "j.tgz").write_bytes(buf.getvalue())
    (tmp / "en.txt").write_text("The quick brown fox jumps over the lazy dog. " * 20000)
    saved = c["en"].get("sha256")
    c["en"]["sha256"] = None
    try:
        build_corpora(pkg, tmp / "j.tgz", tmp / "en.txt", tmp / "corpus")
    finally:
        c["en"]["sha256"] = saved
    plan = make_plan(tmp / "corpus")
    good = fake_rows(plan, tmp / "corpus")
    out = {"items": len(plan["items"]), "clean": verify(plan, good)}

    def bad(name, edit):
        rows = json.loads(json.dumps(good))
        edit(rows)
        out[name] = len(verify(plan, rows)) > 0

    bad("NC1 wrong tokenizer", lambda rs: rs[3].update(reconstruct_ok=False))
    bad("NC2 truncated window", lambda rs: rs[5].update(window_sha256=sha(b"x")))
    bad("NC3 profile mislabel", lambda rs: [r.update(env=dict(CONTRACT["profiles"]["inkling/A1/f16"]["env"])) for r in rs])
    f16 = dict(CONTRACT["profiles"]["inkling/A1/f16"]["env"], ASTRAL_KV8="0")  # XM-00b: the engine reads any value as on
    bad("NC3 KV8=0 labelled f16", lambda rs: [(r.update(env=dict(f16)), r["receipt"]["identity"].update(numerics_profile="inkling/A1/f16")) for r in rs])
    bad("NC4 missing item", lambda rs: rs.pop(7))
    bad("NC4 duplicate item", lambda rs: rs.append(rs[0]))
    bad("NC5 identity drift", lambda rs: rs[9]["receipt"]["identity"].update(binary_sha256="d" * 64))
    bad("NC6 scored bytes", lambda rs: rs[2]["receipt"]["quality"].update(scored_bytes=rs[2]["receipt"]["quality"]["scored_bytes"] - 1))
    t = bpb_table(plan, good, fake_rows(plan, tmp / "corpus", bpt=1.1), reps=200)
    out["bpb_a"] = round(t["e1s/en"]["a"], 9)
    out["bpb_delta"] = round(t["e1s/en"]["b_minus_a"], 9)
    return out, plan


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("corpus"); p.add_argument("out"); p.add_argument("--pkg", required=True); p.add_argument("--java", required=True); p.add_argument("--en", required=True)
    p = sub.add_parser("plan"); p.add_argument("corpus"); p.add_argument("plan")
    p = sub.add_parser("verify"); p.add_argument("plan"); p.add_argument("results")
    p = sub.add_parser("bpb"); p.add_argument("plan"); p.add_argument("a"); p.add_argument("b", nargs="?")
    p = sub.add_parser("e3"); p.add_argument("plan"); p.add_argument("a"); p.add_argument("b", nargs="?")
    p = sub.add_parser("selftest"); p.add_argument("tmp")
    a = ap.parse_args(argv)
    if a.cmd == "corpus":
        m = build_corpora(a.pkg, a.java, a.en, a.out)
        print(json.dumps({k: [v["bytes"], len(v["docs"]), v["sha256"]] for k, v in m["corpora"].items()}))
    elif a.cmd == "plan":
        plan = make_plan(a.corpus)
        Path(a.plan).mkdir(parents=True, exist_ok=False)
        (Path(a.plan) / "plan.json").write_text(json.dumps(plan, indent=0, sort_keys=True) + "\n")
        kinds = {}
        for it in plan["items"]:
            kinds[it["kind"]] = kinds.get(it["kind"], 0) + 1
        print(json.dumps({"plan_id": plan["plan_id"], "items": kinds}))
    elif a.cmd == "verify":
        plan = json.loads((Path(a.plan) / "plan.json").read_text())
        p = verify(plan, load_results(a.results))
        print("\n".join(p) if p else "accepted")
        return 1 if p else 0
    elif a.cmd == "bpb":
        plan = json.loads((Path(a.plan) / "plan.json").read_text())
        print(json.dumps(bpb_table(plan, load_results(a.a), load_results(a.b) if a.b else None), indent=1))
    elif a.cmd == "e3":
        plan = json.loads((Path(a.plan) / "plan.json").read_text())
        print(json.dumps(e3_table(plan, load_rounds(a.a), load_rounds(a.b) if a.b else None), indent=1))
    else:
        out, _ = selftest(a.tmp)
        print(json.dumps(out, ensure_ascii=False, indent=1))
        ok = not out["clean"] and all(v for k, v in out.items() if k.startswith("NC"))
        return 0 if ok else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
