#!/usr/bin/env python3
"""LPW03 branch E teacher generation (teacher_contract.json; T0 chose branch E with train 1,024, v3.0.84).

usage:
  lpw03_gen.py identity ASTRAL FORK_COMMIT MODEL OUT              identity.json (base from models.lock.json, no rehash)
  lpw03_gen.py gen ASTRAL MODEL OUT PASSES [PORT]                train 1,024 + dev 128 at one depth; a restart skips ids
                                                                 already written (a finished trajectory is never redone)
  lpw03_gen.py score OUT                                         scorer result and failure class (sandbox.py; 4090, non-root)
  lpw03_gen.py check OUT                                         completeness, identity, cap, classes, S11 / W31 pairing

Generation as the contract: greedy, one trajectory per problem and depth, prompt + completion <= 1,024, stop at the
end-of-turn token (kept in output_token_ids), no filtering. Engine as T0 c: ASTRAL_PASSES, serve --no-draft --ctx 2048,
return_token_ids. Timing (runner amendment, the API has no timing fields): prefill_s is the wall clock of a separate
max_tokens = 1 request on the same prompt (prefill plus one step), generation_s the main request's wall clock minus
prefill_s (the engine has no prefix cache across requests, inference). peak_mib: the GPU's memory.used, polled every
1 s, maximum over the main request (Strata is stopped, so the engine is the only GPU process). Failure classes:
pass, truncated (no stop token within the cap), no_answer (no parsable answer), wrong. Base identity: model id,
hf_revision and shard SHA-256 from models.lock.json (verified by ms_fetch at download; sizes rechecked here).
Budget guard: no new problem starts once the depths' main-request wall clock in OUT reaches 7,200 s (2.0 GPU h).
"""
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
# lpw_data2's code scorers import sandbox.py from this directory; python -I (3.11+) leaves it off sys.path, and the
# scorer would then turn the ImportError into a 0 score
sys.path.insert(0, str(HERE))
CAP, BUDGET_S = 1024, 7200.0
# Evaluation (lpw03_contract.json, v3.0.95): LPW03_SPLITS picks the splits, LPW03_LIMIT keeps the first N problems of each
# family in each split, LPW03_LORA is handed to the server as ASTRAL_LORA (the engine sidecar). Unset: teacher generation.
SPLITS = tuple(s for s in os.environ.get("LPW03_SPLITS", "train,dev").split(",") if s)
LIMIT = int(os.environ.get("LPW03_LIMIT", "0") or 0)
LORA = os.environ.get("LPW03_LORA", "")
MSG_MODEL, CH_THINK, CH_FINAL = 200001, 200008, 200004
END = (200010, 200006)
CLASSES = ("pass", "truncated", "no_answer", "wrong")


def mod(name):
    spec = importlib.util.spec_from_file_location(name, HERE / f"{name}.py")
    m = importlib.util.module_from_spec(spec)
    sys.modules[name] = m
    spec.loader.exec_module(m)
    return m


def problems(splits=None, limit=None):
    """The problems of `splits` (default LPW03_SPLITS), the first `limit` of each family per split (default
    LPW03_LIMIT, 0 = all), and the data build hash."""
    splits = SPLITS if splits is None else splits
    limit = LIMIT if limit is None else limit
    D2 = mod("lpw_data2")
    data = D2.build_all()
    want = json.loads((HERE / "data_contract.json").read_text())["build_sha256"]
    got = hashlib.sha256(json.dumps(data, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    if got != want:
        sys.exit(f"data build {got} differs from data_contract.json {want}")
    out = []
    for s in splits:
        ps, seen = sorted(data[s], key=lambda p: p["id"]), {}
        for p in ps:
            seen[p["family"]] = seen.get(p["family"], 0) + 1
            if not limit or seen[p["family"]] <= limit:
                out.append(p)
    return out, got


def spans(out):
    """Half-open [start, end) spans of the thinking and final content inside output ids (markers excluded), per channel."""
    res, ch, start = {}, None, None
    for i, t in enumerate(out):
        if t in (CH_THINK, CH_FINAL):
            ch, start = ("thinking" if t == CH_THINK else "final"), i + 1
        elif t in END or t == MSG_MODEL or i == len(out) - 1:
            if ch is not None:
                res.setdefault(ch, []).append([start, i if t >= 200000 else i + 1])
            ch = None
    return res


def failure_class(p, text, truncated, score):
    if score == 1:
        return "pass"
    if truncated:
        return "truncated"
    f, D2 = p["family"], sys.modules.get("lpw_data2") or mod("lpw_data2")
    if f == "math":
        found = re.findall(r"ANSWER:\s*\**\s*(-?\d[\d,]*)", text)
    elif f == "retr":
        found = re.findall(r"ANSWER:\s*(.+?)\s*\|\s*([\d,\s]+)", text)
    elif f == "struct":
        found = isinstance(D2.parse_json(text), dict)
    else:
        found = D2.extract(text, p["answer"]["lang"]) is not None
    return "wrong" if found else "no_answer"


def http(port, path, body=None, timeout=1800):
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


class GpuPoll:
    """GPU memory.used (MiB, read-only nvidia-smi query), polled every 1 s; peak() since the last reset()."""

    def __init__(self):
        self.cur, self.max, self.stop = 0, 0, False
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        while not self.stop:
            try:
                q = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                                   capture_output=True, text=True, timeout=10).stdout
                self.cur = int(q.split()[0])
                self.max = max(self.max, self.cur)
            except Exception:
                pass
            time.sleep(1)

    def reset(self):
        self.max = self.cur

    def peak(self):
        return self.max


def spent(out):
    s = 0.0
    for f in Path(out).glob("teacher_r*.jsonl"):
        s += sum(json.loads(x)["wall_s"] for x in f.read_text().splitlines() if x.strip())
    return s


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def identity(astral, fork, model, out):
    m = Path(model).resolve()
    lock = m.parent / "models.lock.json"
    files = [e for e in json.loads(lock.read_text())["files"] if Path(e["path"]).resolve().parent == m]
    shards = {Path(e["path"]).name: e for e in files if e["path"].endswith(".safetensors")}
    if not shards:
        sys.exit(f"no safetensors entries for {m} in {lock}")
    bad = [n for n, e in shards.items() if (m / n).stat().st_size != e["size"]]
    if bad:
        sys.exit(f"shard sizes differ from the lock: {bad}")
    tmpl = m / "chat_template.jinja"
    ident = {"base": {"model": sorted({e["model"] for e in shards.values()}), "hf_revision": sorted({e["hf_revision"] for e in shards.values()}),
                      "shards_sha256": {n: e["sha256"] for n, e in sorted(shards.items())}, "lock_sha256": sha(lock)},
             "backend": {"astral_sha256": sha(astral), "fork_commit": fork},
             "tokenizer": sha(m / "tokenizer.json"), "template": sha(tmpl) if tmpl.exists() else None}
    if ident["template"] is None:
        sys.exit("no chat_template.jinja")
    Path(out).mkdir(parents=True, exist_ok=True)
    (Path(out) / "identity.json").write_text(json.dumps(ident, indent=1) + "\n")
    print(json.dumps(ident))
    return 0


def gen(astral, model, out, passes, port=18341):
    probs, build = problems()
    from transformers import AutoTokenizer
    tok = AutoTokenizer.from_pretrained(model)
    out = Path(out)
    ident = json.loads((out / "identity.json").read_text())
    if ident["backend"]["astral_sha256"] != sha(astral):
        sys.exit("executable differs from identity.json")
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"teacher_r{passes}.jsonl"
    done = {json.loads(x)["problem_id"] for x in path.read_text().splitlines() if x.strip()} if path.exists() else set()
    log = open(out / f"server_r{passes}.log", "a")
    env = {k: v for k, v in os.environ.items() if not k.startswith("ASTRAL_")}
    env["ASTRAL_PASSES"] = str(passes)
    lora_sha = None
    if LORA:
        env["ASTRAL_LORA"] = LORA
        lora_sha = sha(LORA)
    proc = subprocess.Popen([astral, "serve", model, "--no-draft", "--ctx", "2048", "--host", "127.0.0.1", "--port", str(port), "--name", "lpw03"],
                            env=env, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
    poll = GpuPoll()
    try:
        t0 = time.time()
        while True:
            if proc.poll() is not None:
                sys.exit(f"server exited rc={proc.returncode}")
            try:
                http(port, "/v1/models", timeout=5)
                break
            except Exception:
                if time.time() - t0 > 900:
                    sys.exit("server not ready")
                time.sleep(2)
        if LORA and "ASTRAL_LORA: rank" not in (out / f"server_r{passes}.log").read_text(errors="replace"):
            sys.exit("ASTRAL_LORA set but the server did not report loading the sidecar")
        used = spent(out)
        with open(path, "a") as f:
            for p in probs:
                if p["id"] in done:
                    continue
                if used >= BUDGET_S:
                    print("budget stop", round(used), "s", flush=True)
                    return 2
                ids = tok(tok.apply_chat_template([{"role": "user", "content": p["prompt"]}], add_generation_prompt=True, tokenize=False),
                          add_special_tokens=False)["input_ids"]
                msgs = [{"role": "user", "content": p["prompt"]}]
                t1 = time.time()
                http(port, "/v1/chat/completions", {"model": "lpw03", "messages": msgs, "temperature": 0, "max_tokens": 1})
                pre = time.time() - t1
                poll.reset()
                t2 = time.time()
                r = http(port, "/v1/chat/completions", {"model": "lpw03", "messages": msgs, "temperature": 0,
                                                       "max_tokens": CAP - len(ids), "return_token_ids": True})
                wall = time.time() - t2
                ch = r["choices"][0]
                outp = list(ch["token_ids"]) + ([ch["stop_token_id"]] if ch.get("stop_token_id") is not None else [])
                rec = {"problem_id": p["id"], "group_id": p["sig"], "split": p["split"], "family": p["family"], "build_sha256": build,
                       "branch": "E", "R_T": passes, "base_identity": ident["base"], "backend_identity": ident["backend"],
                       "tokenizer_sha256": ident["tokenizer"], "template_sha256": ident["template"],
                       "prompt_token_ids": ids, "prompt_ids_equal_engine": ids == r.get("prompt_token_ids"),
                       "channel_spans": spans(outp), "output_token_ids": outp, "content": ch.get("message", {}).get("content") or "",
                       "finish": ch.get("finish_reason"), "truncated": ch.get("stop_token_id") is None,
                       "prefill_s": pre, "generation_s": max(wall - pre, 0.0), "wall_s": wall, "peak_mib": poll.peak(), "lora_sha256": lora_sha}
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                f.flush()
                used += wall
                print(p["id"], rec["finish"], len(outp), f"{len(ch['token_ids']) / wall:.1f} tok/s", "" if rec["prompt_ids_equal_engine"] else "PROMPT IDS DIFFER", flush=True)
        return 0
    finally:
        poll.stop = True
        proc.terminate()
        try:
            proc.wait(60)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        log.close()


def controls(D2, probs):
    """Scorer controls run before any trajectory is scored: the reference answer of the first train problem of each
    non-code family and of the first two Python problems must score 1, a wrong Python solution 0, and the first Java
    reference must pass in the sandbox. Returns the failures."""
    bad = []
    train = sorted((p for p in probs if p["split"] == "train"), key=lambda p: p["id"])
    for fam in ("math", "struct", "retr"):
        p = next(p for p in train if p["family"] == fam)
        if D2.score(p, D2.gold_text(p)) != 1:
            bad.append(p["id"] + " reference")
    py = [p for p in train if p["family"] == "code" and p["answer"]["lang"] == "python"][:2]
    for p in py:
        if D2.score(p, D2.gold_text(p)) != 1:
            bad.append(p["id"] + " reference")
    if py and D2.score(py[0], "\x60\x60\x60python\ndef solve(a):\n    return 987654\n\x60\x60\x60") != 0:
        bad.append(py[0]["id"] + " wrong solution accepted")
    jv = next((p for p in train if p["family"] == "code" and p["answer"]["lang"] == "java"), None)
    if jv is not None:
        ops = [(o, tuple(q)) for o, q in jv["answer"]["ops"]]
        if not D2.run_java(D2.JAVA_HELPER + D2.java_src(ops, jv["answer"]["agg"]), jv["answer"]["tests"]):
            bad.append(jv["id"] + " java reference")
    return bad


def score(out):
    D2 = mod("lpw_data2")
    plist = problems()[0]
    # The controls always use the whole train split (v3.0.112): evaluation runs select dev or screen problems only.
    bad = controls(D2, problems(("train",), 0)[0])
    if bad:
        sys.exit(f"scorer controls failed, nothing scored: {bad}")
    print("scorer controls ok", flush=True)
    probs = {p["id"]: p for p in plist}
    version = hashlib.sha256((HERE / "lpw_data2.py").read_bytes()).hexdigest()
    for f in sorted(Path(out).glob("teacher_r*.jsonl")):
        recs = [json.loads(x) for x in f.read_text().splitlines() if x.strip()]
        for rec in recs:
            p = probs[rec["problem_id"]]
            s = D2.score(p, rec["content"])
            rec.update(scorer_version=version, score=s, failure_class=failure_class(p, rec["content"], rec["truncated"], s))
        dst = f.with_name(f.name.replace("teacher_", "scored_"))
        dst.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in recs))
        print(dst.name, len(recs), "scored", flush=True)
    return 0


def check(out):
    probs, build = problems()
    want = [p["id"] for p in probs]
    lines, ok, by = [], True, {}
    for r_t in (1, 3):
        f = Path(out) / f"scored_r{r_t}.jsonl"
        recs = [json.loads(x) for x in f.read_text().splitlines() if x.strip()] if f.exists() else []
        ids = [x["problem_id"] for x in recs]
        by[r_t] = {x["problem_id"]: x for x in recs}
        miss, dup = sorted(set(want) - set(ids)), len(ids) - len(set(ids))
        idents = {json.dumps([x["build_sha256"], x["base_identity"], x["backend_identity"], x["tokenizer_sha256"], x["template_sha256"]]) for x in recs}
        over = [x["problem_id"] for x in recs if len(x["prompt_token_ids"]) + len(x["output_token_ids"]) > CAP]
        bad_prompt = [x["problem_id"] for x in recs if not x["prompt_ids_equal_engine"]]
        bad_build = [x["problem_id"] for x in recs if x["build_sha256"] != build]
        classes = {c: sum(x["failure_class"] == c for x in recs) for c in CLASSES}
        good = not miss and not dup and len(idents) == 1 and not over and not bad_prompt and not bad_build and sum(classes.values()) == len(recs)
        ok &= good
        lines.append(f"R{r_t}: {len(recs)} / {len(want)} trajectories, missing {len(miss)}, duplicates {dup}, identities {len(idents)}, "
                     f"over cap {len(over)}, prompt ids differ {len(bad_prompt)}, build differs {len(bad_build)}, classes {classes} -> {'ok' if good else 'FAIL'}")
        for fam in ("code", "math", "struct", "retr"):
            fr = [x for x in recs if x["family"] == fam and x["split"] == "train"]
            lines.append(f"  R{r_t} train {fam}: {len(fr)} problems, pass {sum(x['score'] for x in fr)}, truncated {sum(x['truncated'] for x in fr)}, "
                         f"tokens {sum(len(x['output_token_ids']) for x in fr)}, gen s {sum(x['generation_s'] for x in fr):.0f}")
    train = [p for p in probs if p["split"] == "train"]
    pair = [p["id"] for p in train if all(p["id"] in by[r] and not by[r][p["id"]]["truncated"] for r in (1, 3))]
    dev = [p["id"] for p in probs if p["split"] == "dev" and all(p["id"] in by[r] and not by[r][p["id"]]["truncated"] for r in (1, 3))]
    lines.append(f"S11 / W31 pairing (train, both depths stopped within the cap): {len(pair)} / {len(train)}; dev {len(dev)}")
    for fam in ("code", "math", "struct", "retr"):
        ex = [(p["id"], [r for r in (1, 3) if p["id"] not in by[r] or by[r][p["id"]]["truncated"]]) for p in train if p["family"] == fam and p["id"] not in pair]
        lines.append(f"  {fam}: kept {sum(1 for p in train if p['family'] == fam and p['id'] in pair)}, excluded {len(ex)} "
                     f"(R1 only {sum(e[1] == [1] for e in ex)}, R3 only {sum(e[1] == [3] for e in ex)}, both {sum(e[1] == [1, 3] for e in ex)})")
    (Path(out) / "pairing.json").write_text(json.dumps({"train_ids": pair, "dev_ids": dev}, indent=0) + "\n")
    lines.append(f"LPW03 teachers: {'COMPLETE' if ok else 'INCOMPLETE'}")
    print("\n".join(lines))
    return 0 if ok else 1


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "identity":
        sys.exit(identity(*sys.argv[2:6]))
    if cmd == "gen":
        sys.exit(gen(sys.argv[2], sys.argv[3], sys.argv[4], int(sys.argv[5]), *(int(x) for x in sys.argv[6:7])))
    if cmd == "score":
        sys.exit(score(sys.argv[2]))
    if cmd == "check":
        sys.exit(check(sys.argv[2]))
    sys.exit(__doc__)


if __name__ == "__main__":
    main()
