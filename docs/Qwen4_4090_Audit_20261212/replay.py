"""Recompute the report's local observations. Only temporary fixture files are written."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from math import prod
from pathlib import Path
import re
from statistics import median
import subprocess
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
LAB = HERE.parent / "inkling-4090-lab-v3.0"
Q = LAB / "tools/q4"
GATES = Q / "results/q4_21f_20261209"
REV = "2403ce4d1efa0d4fca18f9cfc7b5c1a7c5c988a4"
GAME = "b654ee755fa9cd8a5483810fc5826086ef98acf9"


def lines(file):
    return [json.loads(x) for x in file.read_text().splitlines() if x.strip()]


def http(gate):
    rows = {}
    for arm in "AB":
        for r in (1, 2):
            for x in lines(gate / f"ux_{arm}_{r}.jsonl"):
                key = (arm, r, x["tokens_target"], x["req"])
                assert key not in rows
                rows[key] = x
    assert len(rows) == 32
    result = {}
    for n in (32768, 204800):
        for req in ("cold", "tool", "followup", "rewrite"):
            for r in (1, 2):
                a, b = (rows[arm, r, n, req] for arm in "AB")
                for field in ("content_sha", "tools_sha", "reasoning_sha", "usage", "finish"):
                    assert a[field] == b[field], (gate, n, r, req, field)
            if n == 204800:
                for arm in "AB":
                    pair = [rows[arm, r, n, req] for r in (1, 2)]
                    result[req + "_" + arm] = {
                        k: round(median(x[k] for x in pair), 2)
                        for k in ("first_valid_ms", "total_ms", "tool_call_ms")
                        if all(x[k] is not None for x in pair)
                    }
                    result[req + "_" + arm]["finish"] = [x["finish"] for x in pair]
    return result


def check_negative():
    # Replay only the pinned gate's classification logic against an all-truncated control.
    gate = (Q / "q4_hux6_gate.sh").read_bytes()
    assert hashlib.sha256(gate).hexdigest() == "a04e2366ea79296e7a0043cbf4263c3d3af8b8f821e69bc43c12f678bfcea938"
    # The original equality, reuse and timing rules are applied unchanged below.
    program = gate.decode().split("<<'PY'\n")[1].split("\nPY\n")[0]
    with tempfile.TemporaryDirectory() as d:
        for arm in "AB":
            for r in (1, 2):
                file = f"ux_{arm}_{r}.jsonl"
                with (Path(d) / file).open("w") as ux, (Path(d) / file.replace("ux", "reqlog")).open("w") as log:
                    for x in lines(GATES / "hux6_gate" / file):
                        x.update(finish="length", content="unfinished", n_tool_calls=0,
                                 tool_calls=[], tool_args_json=None, tool_call_ms=None,
                                 content_sha=hashlib.sha256(b"unfinished").hexdigest()[:16],
                                 tools_sha=hashlib.sha256(b"[]").hexdigest()[:16], first_valid_ms=100)
                        print(json.dumps(x), file=ux)
                        print(json.dumps(dict(event="request_end", request_id=x["id"],
                                              reused_tokens=x["usage"]["prompt_tokens"] - 1)), file=log)
        answer = subprocess.check_output(["python3", "-IB", "-c", program, d], text=True)
        return answer.splitlines()[4]


def cli():
    out = {}
    for p, col in [(12, 0), (14, 1)]:
        d = GATES / f"p{p}_gate"
        verdict = (d / "verdict.txt").read_text()
        rounds = re.findall(r"L 204800 h18ad [12] .*?depth 7: (\d+) rounds, 256 tokens", (d / "STATUS").read_text())
        totals = re.search(r"both rounds (\d+) vs (\d+) ms", verdict).groups()
        plain = re.search(r"G9 .*?doc_204800 (\d+) vs (\d+) ms", verdict).groups()
        times = re.findall(r"L__[12] ([.\d]+) / ([.\d]+)", verdict)
        assert rounds == ["82", "82"] and len(times) == 2
        dec = sum(int(r) * float(v[col]) for r, v in zip(rounds, times)) / 2
        pf = int(totals[col]) / 2 - dec
        out[f"P{p}_h18"] = dict(decode256_ms=round(dec, 3), inferred_prefill_ms=round(pf, 3),
                                  plain_ms=int(plain[col]), delta_ms=round(pf - int(plain[col]), 3))
    for p in [12, 13, 14]:
        data = lines(next((GATES / f"p{p}_gate").glob("H_*.jsonl")))
        assert len(data) == 28
        out[f"P{p}_exact_needles"] = sum(
            x["answer"].strip() == x["key"] and x["finish"] == "stop"
            and x["fit_ok"] and x["prompt_tokens_fit"] == x["prompt_tokens"] for x in data)
    return out


def quality():
    plan = json.loads((LAB / "tools/xm/v1/plan.json").read_text())
    items = [x for x in plan["items"] if x["kind"] == "e1s" or x.get("context") in (4096, 28672)]
    groups = defaultdict(set)
    java = Counter()
    for x in items:
        if x["corpus"] == "java":
            docs = plan["corpora"]["java"]["docs"]
            java[next(i for i, (a, b) in enumerate(docs) if a <= x["score_from"] < b + 2)] += 1
        if x["kind"] == "e1l":
            groups[(x["corpus"], x["score_from"], x["end"])].add(x["split"])
    c = json.loads((GATES / "p12_gate/cmp_E_h18.json").read_text())["result"]
    return dict(e1_splits=Counter(x["split"] for x in items), long_spans=len(groups),
                long_spans_cross_split=sum(len(v) > 1 for v in groups.values()),
                java_per_source=sorted(java.values(), reverse=True), tokens=c["tokens"],
                nll_ratio=c["pooled_ratio"], java_nll_ratio=c["groups"]["e1s/java"]["ratio"])


def package():
    # Stream Git objects so a case-insensitive checkout cannot alias the two C_*.json files.
    prefix = LAB.relative_to(HERE.parents[1]).as_posix() + "/"
    actual = {}
    keys = defaultdict(list)
    command = ["git", "archive", GAME, prefix]
    with subprocess.Popen(command, cwd=HERE.parents[1], stdout=subprocess.PIPE) as proc:
        with tarfile.open(mode="r|", fileobj=proc.stdout) as archive:
            for member in archive:
                if not member.isfile():
                    continue
                name = member.name.removeprefix(prefix)
                data = archive.extractfile(member).read()
                if name == "PACKAGE_MANIFEST.sha256":
                    lines = (line.split("  ", 1) for line in data.decode().splitlines())
                    expected = {name: digest for digest, name in lines}
                else:
                    actual[name] = hashlib.sha256(data).hexdigest()
                    keys[name.casefold()].append(name)
        proc.stdout.read()
        assert proc.wait() == 0
    assert all(actual.get(k) == v for k, v in expected.items())
    return dict(checked=len(expected), collisions=[names for names in keys.values() if len(names) > 1])


def paired_live(name):
    data = json.loads((HERE / name).read_text())["rows"]
    rows = {(x["arm"], x["round"], x["tokens_target"], x["req"]): x for x in data}
    assert len(rows) == len(data) == 32
    fields = ("worker_token_sha256", "content_sha", "tools_sha", "reasoning_sha", "usage", "finish")
    timings = {}
    equal = 0
    for n in (32768, 204800):
        for req in ("cold", "tool", "followup", "rewrite"):
            for r in (1, 2):
                a, b = (rows[arm, r, n, req] for arm in "AB")
                equal += (all(a[k] == b[k] for k in fields)
                          and all(a["worker"][k] == b["worker"][k] for k in ("rounds", "accepted")))
            if n == 204800:
                for arm in "AB":
                    pair = [rows[arm, r, n, req] for r in (1, 2)]
                    timings[req + "_" + arm] = {
                        "first_ms": [round(x["first_valid_ms"], 2) for x in pair],
                        "total_ms": round(median(x["total_ms"] for x in pair), 2),
                        "prefill_ms": [round(x["worker"]["prefill_ms"], 2) for x in pair],
                    }
    return dict(equal_pairs=equal, timings=timings,
                correct_first_call=sum(x["lookup_ok"] for x in data if x["req"] == "cold"),
                length=Counter(x["req"] for x in data if x["finish"] == "length"))


def pfg():
    data = json.loads((HERE / "pfg.json").read_text())["rows"]
    cases = {(x["tag"], x["req"]): x for x in data}
    assert len(cases) == len(data) == 24
    times = {}
    for arm in ("D1", "N", "D2"):
        for req in ("cold", "rewrite"):
            times[arm + "_" + req] = [cases[f"pfg-{arm}-{r}", req]["prefill_ms"] for r in (1, 2)]
    cost = median(times["D2_cold"]) - median(times["N_cold"])
    saved = median(times["N_rewrite"]) - median(times["D2_rewrite"])
    return dict(ms=times, cold_delta_ms=round(cost, 3), rewrite_saved_ms=round(saved, 3),
                illustrative_crossover=round(cost/saved, 5))


def source_checks():
    sources = json.loads((HERE / "sources.json").read_text())
    scripts = json.loads((HERE / "versions.json").read_text())
    assert sources["host_29"]["sha256"]["scratch/q4_hux7_gate.sh"] == scripts["hx7script"]["sha256"]
    assert json.loads((HERE / "pfg.json").read_text())["script_sha256"] == scripts["pfgscript"]["sha256"]
    assert sources["hx8_host_29"]["sha256"]["scratch/q4_hux8_gate.sh"] == scripts["hx8script"]["sha256"]
    probe = sources["swift_header_probe"]
    rows = probe["rows"]
    assert len({x[0] for x in rows}) == len(rows)
    assert all(2 * prod(shape) == end - start for _, _, shape, (start, end) in rows)
    total = sum(end - start for _, _, _, (start, end) in rows)
    assert total == probe["total_bytes"]
    return dict(candidate_matrices=len(rows), bytes=total, shards=sorted({r[1] for r in rows}))


def rust_probes(engine):
    # Pure functions copied verbatim at REV. Structs contain only fields read by these methods.
    def src(file, *spans):
        raw = subprocess.check_output(["git", "-C", engine, "show", REV + ":crates/" + file], text=True)
        return "\n".join("\n".join(raw.splitlines()[a-1:b]) for a, b in spans)

    program = "use serde_json::{json, Map, Value};\n"
    program += src("api/src/qwen4chat.rs", (139, 146), (432, 447), (604, 717))
    program += src("api/src/lib.rs", (241, 262))
    program += "struct Cache {every:usize,step:usize} impl Cache {"
    program += src("model/src/qwen4/session.rs", (1367, 1381)) + "}"
    program += "struct Engine {draft:bool,k:usize,capacity:u32} impl Engine {"
    program += src("api/src/engine.rs", (223, 227)) + "}"
    program += r'''
fn main() {
    let raw = json!([{"name":"f","parameters":{"properties":{"x":{"type":"string"}}}}]);
    let normalized = Value::Array(normalize_tools(Some(&raw)).unwrap());
    let text = "\n<function=f>\n<parameter=x>\n123\n</parameter>\n</function>\n";
    let broken = text.replace("</parameter>\n", "");
    let c = Cache { every:8192, step:4096 };
    let mut marks = c.mark_points(0, 32768);
    for start in (32768..204800).step_by(256) {
        marks.extend(c.mark_points(start, start+256));
    }
    let e = Engine {draft:true,k:7,capacity:8192};
    let opts = |k| sampling(&json!({"temperature":1.0,"top_p":0.95,"top_k":k,"seed":7}),||0).unwrap();
    println!("{}", json!({
        "broken":parse_call(&broken,&normalized), "bare":parse_call(text,&raw),
        "wrapped":parse_call(text,&normalized), "same_sampling_top_k_1_20":opts(1)==opts(20),
        "incremental_marks":marks, "cold_last_mark":c.mark_points(0,204800).last(),
        "room_draft_plain":[e.request_room(8183,true).1,e.request_room(8183,false).1]
    }));
}'''
    with tempfile.TemporaryDirectory() as d:
        p = Path(d)
        (p / "Cargo.toml").write_text('[package]\nname="audit-probe"\nversion="0.0.0"\nedition="2024"\n'
                                     '[dependencies]\nserde_json="=1.0.154"\n')
        (p / "src").mkdir()
        (p / "src/main.rs").write_text(program)
        return json.loads(subprocess.check_output(["cargo", "run", "--quiet", "--offline"], cwd=p))


if __name__ == "__main__":
    args = argparse.ArgumentParser()
    args.add_argument("--engine", type=Path, help="Optional local engine checkout with the pinned commit")
    opts = args.parse_args()
    observations = {"cli": cli(), "quality": quality(), "negative": check_negative(),
                    "swift": source_checks(), "PFG": pfg(), "package": package(),
                    "HX7": paired_live("hx7.json"), "HX8": paired_live("hx8.json")}
    for i in (5, 6):
        observations[f"HX{i}"] = http(GATES / f"hux{i}_gate")
    if opts.engine:
        observations["rust"] = rust_probes(opts.engine.resolve())
    print(json.dumps(observations, ensure_ascii=False, indent=2, sort_keys=True))
