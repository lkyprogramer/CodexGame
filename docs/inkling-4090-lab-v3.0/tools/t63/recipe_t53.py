"""T53 archive (tools/t53/results) as frozen cases: one case per archived line, its values parsed
and checked; the summary re-derives the medians and spreads quoted in docs/07_tasks.md."""
import math
import re
import statistics
from pathlib import Path

HERE = Path(__file__).resolve().parent
RESULTS = HERE.parent / "t53" / "results"
FILES = ("t63/recipe_t53.py", "t63/lab.py", "t53/results/matrix.txt", "t53/results/kv8.txt", "t53/results/fill.txt",
         "t53/results/prefill.txt", "t53/results/rows.txt")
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
    return "rows/%s_%s" % tuple(w[1:3])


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
    m = re.match(r"rows (\d) (\d) decode 127 tok in " + NUM + r" s = " + NUM + r" tok/s plain decode 127 tok at " + NUM + " tok/s", line)
    need(m, "bad rows record")
    return {"rows": int(m[1]), "spec_tps": float(m[4]), "plain_tps": float(m[5])}


def cases():
    out = []
    for name in ("matrix.txt", "fill.txt", "kv8.txt", "prefill.txt", "rows.txt"):
        for line in lines(name):
            out.append({"id": key_of(name, line), "input": {"file": name, "line": line}, "expect": "pass"})
    base = lines("matrix.txt")[0]
    mutations = (("rc", base.replace("rc=0", "rc=7")), ("count", base.replace("decode 127 tok", "decode 126 tok")),
                 ("value", base.replace("at ", "at nan ", 1)), ("text", "cur plain 1000 1"))
    for tag, line in mutations:
        out.append({"id": "control/" + tag, "input": {"file": "matrix.txt", "line": line}, "expect": "must_fail",
                    "control": True})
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
