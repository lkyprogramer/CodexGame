#!/usr/bin/env python3
"""T55-FB (t55fb_contract.json): acceptance of the T55 merge binary on greedy and sampled DFlash2 requests and across
chance / burst mode changes in one server. Run parsing is T54-FB's (../t54/fb_sum.py).
usage: t55fb_sum.py inputs CONTRACT RUN_DIR CORPUS_JSON T54_INPUTS   write RUN_DIR/inputs/<name>.ids
       t55fb_sum.py plan CONTRACT                                    one line per run: name arm input sample kv8 env...
       t55fb_sum.py drive CONTRACT RUN_DIR ARM PORT                  send the session sequence to a running server
       t55fb_sum.py sum CONTRACT RUN_DIR                             verdict (exit 0 PASS, 1 otherwise)"""
import importlib.util
import json
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("fb_sum", HERE.parent / "t54" / "fb_sum.py")
FB = importlib.util.module_from_spec(spec)
spec.loader.exec_module(FB)


def inputs(c, run, corpus, t54):
    out = Path(run) / "inputs"
    out.mkdir(parents=True, exist_ok=False)
    ids = json.loads(Path(corpus).read_text())
    for name, v in c["inputs"].items():
        if "t54" in v:
            (out / f"{name}.ids").write_text((Path(t54) / f"{v['t54']}.ids").read_text())
            continue
        s = ids[v["offset"]:v["offset"] + v["len"]]
        if len(s) != v["len"]:
            sys.exit(f"{name}: corpus too short")
        (out / f"{name}.ids").write_text(" ".join(map(str, s)))
    s = c["session"]["short"]
    (out / "short.ids").write_text(" ".join(map(str, ids[s["offset"]:s["offset"] + s["len"]])))
    print(f"{len(c['inputs']) + 1} prompts")
    return 0


def plan(c):
    out = []
    names = sorted(c["arms"])
    for i, k in enumerate(c["cases"]):
        s = "-"
        if k["setting"]:
            t, tp = c["settings"][k["setting"]]
            s = f"{t},{tp},{c['seed']}"
        for arm in (names if i % 2 == 0 else names[::-1]):
            env = " ".join(f"{a}={b}" for a, b in sorted(c["arms"][arm].items()))
            out.append(f"{k['name']} {arm} {k['input']} {s} {int(k['kv8'])} {env}".rstrip())
    return out


def drive(c, run, arm, port):
    run = Path(run)
    se = c["session"]
    res = []
    for name, inp, setting in se["sequence"]:
        prompt = [int(x) for x in (run / "inputs" / f"{inp}.ids").read_text().split()]
        body = {"prompt": prompt, "max_tokens": se["max_tokens"], "ignore_eos": True, "temperature": 0}
        if setting:
            t, tp = c["settings"][setting]
            body.update(temperature=t, top_p=tp, seed=c["seed"])
        req = urllib.request.Request(f"http://127.0.0.1:{port}/v1/completions", json.dumps(body).encode(), {"Content-Type": "application/json"})
        t0 = time.monotonic()
        with urllib.request.urlopen(req, timeout=1200) as r:
            out = json.load(r)
        ch = out["choices"][0]
        res.append({"name": name, "input": inp, "setting": setting, "text": ch.get("text"), "finish_reason": ch.get("finish_reason"),
                    "completion_tokens": (out.get("usage") or {}).get("completion_tokens"), "seconds": round(time.monotonic() - t0, 3)})
        print(name, inp, setting or "greedy", res[-1]["completion_tokens"], res[-1]["seconds"], flush=True)
    (run / f"session_{arm}.json").write_text(json.dumps(res, indent=1) + "\n")
    return 0


def session(c, o):
    o = Path(o)
    bad, fails, lines = [], [], []
    got, logs = {}, {}
    for arm in c["arms"]:
        f = o / f"session_{arm}.json"
        if not f.is_file():
            bad.append(f"{f.name} missing")
            continue
        got[arm] = {r["name"]: r for r in json.loads(f.read_text())}
        lg = o / f"session_{arm}.rounds.jsonl"
        logs[arm] = [(r["pos"], r["k"], r["acc"]) for r in (json.loads(x) for x in lg.read_text().splitlines() if x.strip())] if lg.is_file() else []
    if bad:
        return bad, fails, lines
    n = c["session"]["max_tokens"]
    names = [s[0] for s in c["session"]["sequence"]]
    for arm, rs in got.items():
        if sorted(rs) != sorted(names):
            bad.append(f"session {arm}: requests {sorted(rs)}")
            continue
        short = [x for x in names if rs[x]["completion_tokens"] != n or not isinstance(rs[x]["text"], str)]
        if short:
            fails.append(f"session {arm}: not {n} tokens for {short}")
        for a, b in (("D", "B"), ("G", "B"), ("E", "A")):
            if rs[a]["text"] != rs[b]["text"]:
                fails.append(f"session {arm}: {a} differs from {b}")
    if bad:
        return bad, fails, lines
    for x in names:
        if got["burst"][x]["text"] != got["default"][x]["text"]:
            fails.append(f"session: request {x} differs between the arms")
    if not logs["burst"] or not logs["default"]:
        fails.append(f"session: empty round log (burst {len(logs['burst'])}, default {len(logs['default'])} rows)")
    elif logs["burst"] == logs["default"]:
        fails.append("session: the default arm's rounds equal the burst arm's (the chance window never engaged)")
    lines.append(f"session: {len(names)} requests per arm, round rows burst {len(logs['burst'])} / default {len(logs['default'])}, "
                 + ", ".join(f"{x} {got['burst'][x]['seconds']:.1f}/{got['default'][x]['seconds']:.1f} s" for x in names))
    return bad, fails, lines


def summary(c, o):
    o = Path(o)
    n = c["generate_tokens"]
    bad, lines, fails = [], [], []
    sha = (o / "executable.sha256").read_text().split()[0] if (o / "executable.sha256").is_file() else ""
    if sha != c["executable"]["sha256"]:
        fails.append(f"executable sha256 {sha or 'missing'} differs from the contract")
    lines.append("case       expect    burst -> default tok/s   rounds   plain    identical   rounds differ")
    for k in c["cases"]:
        got = {arm: FB.parse(o / "gen" / f"{k['name']}_{arm}", n) for arm in c["arms"]}
        errs = [g for g in got.values() if isinstance(g, str)]
        if errs:
            bad += errs
            continue
        a, b = got["burst"], got["default"]
        differ = a["rounds"] != b["rounds"]
        ident = a["toks"] == b["toks"]
        lines.append(f"{k['name']:<10} {k['expect']:<8} {a['run']['tps']:7.1f} -> {b['run']['tps']:7.1f}   {len(a['rounds'])} -> {len(b['rounds'])}   {a['plain'][0]}/{b['plain'][0]}   {ident}   {differ}")
        if not all(g["plain"] == (n, n) for g in (a, b)):
            fails.append(f"{k['name']}: spec output differs from plain decode ({a['plain']}, {b['plain']})")
        if not ident:
            first = next((j for j, (x, y) in enumerate(zip(a["toks"], b["toks"])) if x != y), None)
            fails.append(f"{k['name']}: arms differ at token {first}")
        if k["expect"] == "engaged" and not differ:
            fails.append(f"{k['name']}: the chance window did not change the rounds of a greedy request from 32,768")
        if k["expect"] == "same" and differ:
            fails.append(f"{k['name']}: rounds changed where the burst rule must stay")
    sb, sf, sl = session(c, o)
    bad += sb
    fails += sf
    lines += sl
    if bad:
        print("\n".join(["INVALID: " + x for x in bad] + ["T55-FB verdict: INVALID"]))
        return 1
    print("\n".join(lines + ["FAIL: " + x for x in fails] + [f"T55-FB verdict: {'FAIL' if fails else 'PASS'}"]))
    return 1 if fails else 0


def main():
    a = sys.argv[1:]
    if len(a) < 2:
        sys.exit(__doc__)
    c = json.loads(Path(a[1]).read_text())
    if a[0] == "inputs" and len(a) == 5:
        return inputs(c, a[2], a[3], a[4])
    if a[0] == "plan" and len(a) == 2:
        print("\n".join(plan(c)))
        return 0
    if a[0] == "drive" and len(a) == 5:
        return drive(c, a[2], a[3], int(a[4]))
    if a[0] == "sum" and len(a) == 3:
        return summary(c, a[2])
    sys.exit(__doc__)


if __name__ == "__main__":
    sys.exit(main())
