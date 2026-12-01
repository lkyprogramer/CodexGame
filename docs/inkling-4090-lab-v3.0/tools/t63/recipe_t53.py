"""T53 archive (tools/t53/results) as frozen cases: one case per archived line, its values parsed and
checked; the summary re-derives the medians and spreads quoted in docs/07_tasks.md. The pf archive adds
one consistency case per length over its 13 lines. t21 and fill_t21 rows carry no numbers: only rc and
the guard verdict are checked. gaps_*, kern_*, trace_summary, empty and identity are not registered."""
import math
import re
import statistics
from pathlib import Path

HERE = Path(__file__).resolve().parent
RESULTS = HERE.parent / "t53" / "results"
FILES = ("t63/recipe_t53.py", "t63/lab.py", "t53/results/matrix.txt", "t53/results/kv8.txt", "t53/results/fill.txt",
         "t53/results/prefill.txt", "t53/results/rows.txt", "t53/results/pf.txt", "t53/results/t21.txt",
         "t53/results/fill_t21.txt")
PF_LENGTHS = (33768, 130944, 204800)
PF_CHUNK = 2048
NUM = r"([0-9]+(?:\.[0-9]+)?)"
DRAFTS = {"plain": "plain", "df2": "dflash2", "dsp": "dspark"}


def lines(name):
    return [l for l in (RESULTS / name).read_text().splitlines() if l.strip()]


def key_of(name, line):
    w = line.split()
    if name == "matrix.txt":
        return "matrix/%s_%s_%s_%s" % tuple(w[:4])
    if name == "fill.txt":
        return "fill/%s_%s_%s_%s" % tuple(w[:4])
    if name == "kv8.txt":
        return "kv8/%s_%s_%s" % tuple(w[:3])
    if name == "prefill.txt":
        return "prefill/%s_%s_%s" % tuple(w[:3])
    if name == "rows.txt":
        return "rows/%s_%s" % tuple(w[1:3])
    if name in ("t21.txt", "fill_t21.txt"):
        return "%s/%s_%s" % ((name[:-4],) + tuple(w[1:3]))
    need(name == "pf.txt", "unknown archive " + name)
    if w[1] == "unprofiled":
        return "pf/%s_unprofiled_%s" % (w[0], w[2])
    if w[1] == "nsys":
        return "pf/%s_nsys" % w[0]
    if w[1:3] == ["one-off", "graphs"]:
        return "pf/%s_graphs" % w[0]
    if w[1:3] == ["no", "kernel"]:
        return "pf/%s_no_kernel" % w[0]
    if w[1:4] == ["capture", "+", "instantiate"]:
        return "pf/%s_total" % w[0]
    return "pf/%s_%s" % (w[0], w[1])


def need(ok, what):
    if not ok:
        raise ValueError(what)


def parse(name, line):
    """Parsed numbers of one archived line; raises on any malformed or non-finite value."""
    if name in ("matrix.txt", "fill.txt"):
        w = line.split()
        arm, draft, length = (w[0], w[1], w[2]) if name == "matrix.txt" else ("cur" if w[2] == "cur" else "old", w[0], w[1])
        arm = w[0] if name == "matrix.txt" else w[2]
        draft = w[1] if name == "matrix.txt" else w[0]
        need(re.search(r"\brc=0\b", line), "rc is not 0")
        n = 255 if int(length) >= 130944 else 127
        out = {"arm": arm, "draft": DRAFTS[draft], "length": int(length)}
        if draft == "plain":
            m = re.search(r"prompt \d+ tok in " + NUM + r" s; decode (\d+) tok at " + NUM + " tok/s", line)
            need(m and int(m[2]) == n and float(m[3]) > 0, "bad plain decode record")
            out.update(prefill_s=float(m[1]), decode_tps=float(m[3]))
        else:
            m = re.search(r"decode (\d+) tok in " + NUM + r" s = " + NUM + r" tok/s; (\d+) rounds", line)
            p = re.search(r"plain decode (\d+) tok at " + NUM + r" tok/s; spec output equals plain greedy for the first (\d+) / (\d+) tokens", line)
            need(m and p and int(m[1]) == n and int(p[1]) == n and p[3] == p[4], "spec output is not plain-equal")
            out.update(spec_tps=float(m[3]), plain_tps=float(p[2]), rounds=int(m[4]))
        need(all(math.isfinite(v) and v > 0 for k, v in out.items() if isinstance(v, float)), "non-finite value")
        return out
    if name == "kv8.txt":
        m = re.match(r"(\d+) (f16|kv8) (\d+) plain rc=0 prompt \d+ tok in " + NUM + r" s decode 127 tok at " + NUM + r" tok/s\s+df2 rc=0 decode 127 tok in " + NUM + r" s = " + NUM + " tok/s", line)
        need(m, "bad kv8 record")
        return {"length": int(m[1]), "format": m[2], "plain_tps": float(m[5]), "df2_tps": float(m[7])}
    if name == "prefill.txt":
        m = re.match(r"(cur|old) (\d+) (\d+) prefill (\d+) tokens: " + NUM + r" ms", line)
        need(m and m[2] == m[4] and float(m[5]) > 0, "bad prefill record")
        return {"arm": m[1], "length": int(m[2]), "ms": float(m[5])}
    if name in ("t21.txt", "fill_t21.txt"):
        m = re.match(r"t21 (cur|old) (\d) rc=0 .*\bdriver fingerprint unchanged\s*$", line)
        need(m, "t21 row without rc=0 and an unchanged fingerprint")
        return {"arm": m[1], "round": int(m[2])}
    if name == "pf.txt":
        return pf_line(line)
    if name == "pf.block":
        return pf_block(line)
    m = re.match(r"rows (\d) (\d) decode 127 tok in " + NUM + r" s = " + NUM + r" tok/s plain decode 127 tok at " + NUM + " tok/s", line)
    need(m, "bad rows record")
    return {"rows": int(m[1]), "spec_tps": float(m[4]), "plain_tps": float(m[5])}


def pf_line(line):
    w = line.split()
    need(len(w) > 2 and w[0].isdigit() and int(w[0]) in PF_LENGTHS, "unknown pf length")
    length = int(w[0])
    m = re.match(r"\d+ (unprofiled (\d)|nsys) prompt (\d+) tok in " + NUM + r" s; decode 0 tok at 0\.0 tok/s$", line)
    if m:
        need(int(m[3]) == length and float(m[4]) > 0, "bad pf prompt record")
        return {"kind": "prompt", "length": length, "run": m[2] or "nsys", "s": float(m[4])}
    m = re.match(r"\d+ one-off graphs (\d+), kept graphs (\d+)$", line)
    if m:
        return {"kind": "graphs", "length": length, "one_off": int(m[1]), "kept": int(m[2])}
    m = re.match(r"\d+ no kernel data: (\d+) graphs$", line)
    if m:
        return {"kind": "no_kernel", "length": length, "graphs": int(m[1])}
    m = re.match(r"\d+\s+capture \+ instantiate \+ destroy " + NUM + r" ms of " + NUM + r" ms begin-to-end \(" + NUM + r"%\)$", line)
    if m:
        return {"kind": "total", "length": length, "sum_ms": float(m[1]), "span_ms": float(m[2]), "pct": float(m[3])}
    m = re.match(r"\d+\s+(capture|instantiate|launch|sync|destroy|gpu)\s+median\s+(\S+) ms\s+min\s+(\S+)\s+max\s+(\S+)\s+sum\s+(\S+)$", line)
    need(m, "unrecognized pf line")
    values = [float(x) for x in m.groups()[1:]]
    if m[1] == "gpu":  # nsys had no kernel table; nan is the archived value
        need(all(math.isnan(v) for v in values), "gpu phase should be unmeasured")
        return {"kind": "gpu", "length": length}
    need(all(math.isfinite(v) and v > 0 for v in values) and values[1] <= values[0] <= values[2], "bad phase values")
    return {"kind": "phase", "phase": m[1], "length": length, "median": values[0], "sum": values[3]}


def pf_block(text):
    """The 13 archived lines of one length must agree with each other."""
    rows = [pf_line(l) for l in text.split("\n") if l.strip()]
    need(len(rows) == 13 and len({r["length"] for r in rows}) == 1, "pf block is not 13 lines of one length")
    length = rows[0]["length"]
    prompts = [r for r in rows if r["kind"] == "prompt"]
    need(sorted(r["run"] for r in prompts) == ["1", "2", "3", "nsys"], "pf runs differ")
    graphs = next(r for r in rows if r["kind"] == "graphs")
    need(graphs["one_off"] == next(r for r in rows if r["kind"] == "no_kernel")["graphs"], "graph counts differ")
    need(graphs["one_off"] == -(-length // PF_CHUNK), "one graph per 2048-token prefill chunk expected")
    phases = {r["phase"]: r for r in rows if r["kind"] == "phase"}
    need(set(phases) == {"capture", "instantiate", "launch", "sync", "destroy"}, "pf phases differ")
    total = next(r for r in rows if r["kind"] == "total")
    three = sum(phases[p]["sum"] for p in ("capture", "instantiate", "destroy"))
    need(abs(three - total["sum_ms"]) < 0.15, "capture + instantiate + destroy does not add up")
    need(abs(100 * total["sum_ms"] / total["span_ms"] - total["pct"]) < 0.006, "percentage does not match")
    return {"length": length, "graphs": graphs["one_off"], "build_pct": total["pct"],
            "unprofiled_s": sorted(r["s"] for r in prompts if r["run"] != "nsys"),
            "nsys_s": next(r["s"] for r in prompts if r["run"] == "nsys")}


def blocks():
    all_lines = lines("pf.txt")
    return {str(n): "\n".join(l for l in all_lines if l.startswith(str(n) + " ")) for n in PF_LENGTHS}


def cases():
    out = []
    for name in ("matrix.txt", "fill.txt", "kv8.txt", "prefill.txt", "rows.txt", "pf.txt", "t21.txt", "fill_t21.txt"):
        for line in lines(name):
            out.append({"id": key_of(name, line), "input": {"file": name, "line": line}, "expect": "pass"})
    for n, text in blocks().items():
        out.append({"id": "pf/%s_block" % n, "input": {"file": "pf.block", "line": text}, "expect": "pass"})
    base = lines("matrix.txt")[0]
    mutations = (("rc", base.replace("rc=0", "rc=7")), ("count", base.replace("decode 127 tok", "decode 126 tok")),
                 ("value", base.replace("at ", "at nan ", 1)), ("text", "cur plain 1000 1"))
    for tag, line in mutations:
        out.append({"id": "control/" + tag, "input": {"file": "matrix.txt", "line": line}, "expect": "must_fail",
                    "control": True})
    block = blocks()["33768"]
    t21 = lines("t21.txt")[0]
    for tag, name, line in (("pf_sum", "pf.block", block.replace("destroy 167.6 ms", "destroy 157.6 ms")),
                            ("pf_graphs", "pf.block", block.replace("one-off graphs 17", "one-off graphs 18")),
                            ("pf_gpu", "pf.txt", "33768   gpu          median      1.0 ms  min      1.0  max      1.0  sum       1.0"),
                            ("pf_prompt", "pf.txt", "33768 nsys prompt 33769 tok in 5.795 s; decode 0 tok at 0.0 tok/s"),
                            ("t21_rc", "t21.txt", t21.replace("rc=0", "rc=1")),
                            ("t21_guard", "fill_t21.txt", t21.replace("unchanged", "changed"))):
        need(line not in (block, t21), "control mutation " + tag + " changed nothing")
        out.append({"id": "control/" + tag, "input": {"file": name, "line": line}, "expect": "must_fail", "control": True})
    return out


def execute(i):
    try:
        return "pass", parse(i["file"], i["line"])
    except ValueError as error:
        return "fail", str(error)[:120]


def summary(rows):
    data = {}
    for r in rows:
        if r["outcome"] == "pass" and isinstance(r["detail"], dict) and r["id"].startswith(("matrix/", "fill/")):
            d = r["detail"]
            v = d.get("decode_tps") or d.get("spec_tps")
            data.setdefault("%s/%s/%s/%d" % ("fill" if r["id"].startswith("fill/") else "matrix", d["arm"], d["draft"],
                                             d["length"]), []).append(v)
    out = {}
    for k, v in sorted(data.items()):
        med = statistics.median(v)
        out[k] = {"n": len(v), "median_tps": med, "spread": round((max(v) - min(v)) / med, 5)}
    return out
