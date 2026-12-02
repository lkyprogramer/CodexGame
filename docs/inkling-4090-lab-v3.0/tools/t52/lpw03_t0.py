#!/usr/bin/env python3
"""LPW03 T0 calibration (teacher_contract.json, t0_calibration), committed with its gates before it runs.

usage:
  lpw03_t0.py engine ASTRAL MODEL OUT PASSES [PORT]  c: the 16 problems on the engine (branch E settings)
  lpw03_t0.py hf MODEL OUT PASSES                    a: cache check on 4; b: speed on 16; d (PASSES 3): drift on the
                                                     engine R3 trajectories
  lpw03_t0.py report OUT                             gates, projections and the branch the frozen rule picks

Sample: the first 4 train problems by id of each family (code, math, struct, retr); a uses the first of each.
Prompt: the model's chat template, one user turn, default reasoning effort, no system prompt; cap prompt + completion
<= 1,024 tokens; greedy; stop at the generation config's end-of-turn token (kept in the output ids).
Speed: completion tokens over the wall clock of the whole request or generation (prefill included), median over the
problems. Budget guard (fixed with this script): at each depth b stops starting new problems after 9 minutes of
generation; the median then covers the problems finished (at least 2, else the depth is incomplete).
"""
import hashlib
import importlib.util
import json
import os
import statistics
import subprocess
import sys
import time
import traceback
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
CAP, A_NEW, B_GUARD_S = 1024, 128, 540
FAMILIES = ("code", "math", "struct", "retr")
A_AGREE, A_MARGIN = 0.98, 0.05
TRAIN, DEV, TOKENS, BUDGET_H = 1024, 128, 540, 2.0


def mod(name):
    spec = importlib.util.spec_from_file_location(name, HERE / f"{name}.py")
    m = importlib.util.module_from_spec(spec)
    sys.modules[name] = m
    spec.loader.exec_module(m)
    return m


def sample():
    D2 = mod("lpw_data2")
    data = D2.build_all()
    want = json.loads((HERE / "data_contract.json").read_text())["build_sha256"]
    got = hashlib.sha256(json.dumps(data, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    if got != want:
        sys.exit(f"data build {got} differs from data_contract.json {want}")
    train = data["train"]
    out = []
    for f in FAMILIES:
        out += sorted((p for p in train if p["family"] == f), key=lambda p: p["id"])[:4]
    return out, got


def tokenizer(model):
    from transformers import AutoTokenizer
    return AutoTokenizer.from_pretrained(model)


def prompt_ids(tok, p):
    text = tok.apply_chat_template([{"role": "user", "content": p["prompt"]}], add_generation_prompt=True, tokenize=False)
    return tok(text, add_special_tokens=False)["input_ids"]


def stop_ids(model):
    e = json.loads((Path(model) / "generation_config.json").read_text())["eos_token_id"]
    return set(e if isinstance(e, list) else [e])


def http(port, path, body=None, timeout=1800):
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def engine(astral, model, out, passes, port=18331):
    probs, build = sample()
    tok = tokenizer(model)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    log = open(out / f"server_r{passes}.log", "w")
    env = {k: v for k, v in os.environ.items() if not k.startswith("ASTRAL_")}
    env["ASTRAL_PASSES"] = str(passes)
    proc = subprocess.Popen([astral, "serve", model, "--no-draft", "--ctx", "2048", "--host", "127.0.0.1", "--port", str(port), "--name", "lpw03t0"],
                            env=env, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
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
        with open(out / f"engine_r{passes}.jsonl", "w") as f:
            for p in probs:
                ids = prompt_ids(tok, p)
                t1 = time.time()
                r = http(port, "/v1/chat/completions", {"model": "lpw03t0", "messages": [{"role": "user", "content": p["prompt"]}],
                                                       "temperature": 0, "max_tokens": CAP - len(ids), "return_token_ids": True})
                wall = time.time() - t1
                ch = r["choices"][0]
                outp = list(ch["token_ids"]) + ([ch["stop_token_id"]] if ch.get("stop_token_id") is not None else [])
                rec = {"id": p["id"], "family": p["family"], "passes": passes, "build": build, "prompt_ids": ids,
                       "engine_prompt_ids": r.get("prompt_token_ids"), "output_ids": outp, "finish": ch.get("finish_reason"),
                       "truncated": ch.get("stop_token_id") is None, "wall": wall, "tps": len(ch["token_ids"]) / wall}
                f.write(json.dumps(rec) + "\n")
                f.flush()
                print(p["id"], rec["finish"], len(outp), f"{rec['tps']:.1f} tok/s", "prompt ids equal" if ids == rec["engine_prompt_ids"] else "PROMPT IDS DIFFER", flush=True)
    finally:
        proc.terminate()
        try:
            proc.wait(60)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        log.close()


def cache_check(res, probs, tok, greedy, uncached, torch):
    for p in [next(q for q in probs if q["family"] == f) for f in FAMILIES]:
        ids = prompt_ids(tok, p)
        gen = greedy(ids, A_NEW)
        lg = uncached(ids + gen)[len(ids) - 1:len(ids) - 1 + len(gen)]
        top2 = lg.topk(2, dim=-1)
        arg = top2.indices[:, 0].tolist()
        margin = (top2.values[:, 0] - top2.values[:, 1]).tolist()
        mism = [(i, gen[i], arg[i], margin[i]) for i in range(len(gen)) if arg[i] != gen[i]]
        res["a"].append({"id": p["id"], "n": len(gen), "agree": 1 - len(mism) / len(gen), "mismatches": mism})
        print("a", p["id"], len(gen), f"agree {1 - len(mism) / len(gen):.4f}", "max mismatch margin", max((x[3] for x in mism), default=None), flush=True)
        torch.cuda.empty_cache()


def hf(model, out, passes):
    import torch
    from transformers import DynamicCache
    L = mod("lpw_model")
    probs, build = sample()
    tok = tokenizer(model)
    stops = stop_ids(model)
    out = Path(out)
    t_load = time.time()
    m = L.load_text_model(model, passes=passes)
    t_load = time.time() - t_load
    dev = "cuda"

    @torch.inference_mode()
    def greedy(ids, max_new):
        cache = DynamicCache(config=m.config)  # as the model builds its own: one layer per loop slot
        o = m(input_ids=torch.tensor([ids], device=dev), past_key_values=cache, use_cache=True)
        toks = []
        while len(toks) < max_new:
            t = int(o.logits[0, -1].float().argmax())
            toks.append(t)
            if t in stops:
                break
            o = m(input_ids=torch.tensor([[t]], device=dev), past_key_values=cache, use_cache=True)  # updated in place
        return toks

    @torch.inference_mode()
    def uncached(ids):
        return m(input_ids=torch.tensor([ids], device=dev), use_cache=False).logits[0].float()

    res = {"passes": passes, "build": build, "load_s": t_load, "a": [], "b": [], "d": []}
    # a: cache check, one problem per family (an exception from cached generation fails a and skips b)
    try:
        cache_check(res, probs, tok, greedy, uncached, torch)
    except Exception as e:  # noqa: BLE001 - recorded, branch N is then ruled out
        res["a_error"] = repr(e)[:500]
        res["a_traceback"] = traceback.format_exc()[-4000:]
        print("a error", res["a_error"], flush=True)
        print(res["a_traceback"], flush=True)
    # b: speed with the cache, 9-minute guard per depth
    spent = 0.0
    for p in ([] if "a_error" in res else probs):
        if spent > B_GUARD_S:
            res["b_guard"] = f"stopped after {len(res['b'])} problems ({spent:.0f} s)"
            break
        ids = prompt_ids(tok, p)
        torch.cuda.synchronize()
        t1 = time.time()
        gen = greedy(ids, CAP - len(ids))
        torch.cuda.synchronize()
        wall = time.time() - t1
        spent += wall
        n = len(gen) - (1 if gen and gen[-1] in stops else 0)
        res["b"].append({"id": p["id"], "family": p["family"], "prompt": len(ids), "output_ids": gen, "truncated": not gen or gen[-1] not in stops,
                         "wall": wall, "tps": n / wall})
        print("b", p["id"], len(gen), f"{n / wall:.2f} tok/s", flush=True)
        torch.cuda.empty_cache()
    res["peak_mib"] = torch.cuda.max_memory_allocated() / 2**20
    # d: teacher-forced drift on the engine trajectories of the same depth (reported, not gated)
    ep = out / f"engine_r{passes}.jsonl"
    if passes == 3 and ep.exists():
        for line in ep.read_text().splitlines():
            e = json.loads(line)
            ids, outp = e["prompt_ids"], e["output_ids"]
            if not outp:
                continue
            lg = uncached(ids + outp)[len(ids) - 1:len(ids) - 1 + len(outp)]
            lp = torch.log_softmax(lg, dim=-1)
            tgt = torch.tensor(outp, device=dev)
            nll = float(-lp.gather(1, tgt[:, None]).mean())
            top1 = float((lg.argmax(-1) == tgt).float().mean())
            res["d"].append({"id": e["id"], "n": len(outp), "top1": top1, "nll": nll})
            print("d", e["id"], len(outp), f"top1 {top1:.4f} nll {nll:.4f}", flush=True)
            torch.cuda.empty_cache()
    (out / f"hf_r{passes}.json").write_text(json.dumps(res) + "\n")


def report(out):
    out = Path(out)
    lines, ok = [], True
    hfr = {r: json.loads((out / f"hf_r{r}.json").read_text()) for r in (1, 3) if (out / f"hf_r{r}.json").exists()}
    eng = {r: [json.loads(x) for x in (out / f"engine_r{r}.jsonl").read_text().splitlines()] for r in (1, 3) if (out / f"engine_r{r}.jsonl").exists()}
    if set(hfr) != {1, 3} or set(eng) != {1, 3}:
        print("T0 incomplete: hf", sorted(hfr), "engine", sorted(eng))
        return 1
    a_pass = all("a_error" not in hfr[r] and len(hfr[r]["a"]) == len(FAMILIES) for r in (1, 3))
    for r in (1, 3):
        if "a_error" in hfr[r]:
            lines.append(f"a R{r}: cached generation failed: {hfr[r]['a_error']}")
        for x in hfr[r]["a"]:
            good = x["agree"] >= A_AGREE and all(m[3] <= A_MARGIN for m in x["mismatches"])
            a_pass &= good
            lines.append(f"a R{r} {x['id']}: agree {x['agree']:.4f} over {x['n']}, mismatch margins {[round(m[3], 4) for m in x['mismatches']]} -> {'ok' if good else 'FAIL'}")
    speed_b, speed_c = {}, {}
    for r in (1, 3):
        b = hfr[r]["b"]
        if len(b) >= 2:
            speed_b[r] = statistics.median(x["tps"] for x in b)
            lines.append(f"b R{r}: HF {speed_b[r]:.2f} tok/s median over {len(b)} ({hfr[r].get('b_guard', 'all 16')}), truncated {sum(x['truncated'] for x in b)}, peak {hfr[r]['peak_mib']:.0f} MiB")
        elif a_pass:
            lines.append(f"b R{r}: only {len(b)} problems")
            ok = False
        c = eng[r]
        speed_c[r] = statistics.median(x["tps"] for x in c)
        same = sum(x["prompt_ids"] == x["engine_prompt_ids"] for x in c)
        lines.append(f"c R{r}: engine {speed_c[r]:.1f} tok/s median over {len(c)}, truncated {sum(x['truncated'] for x in c)}, prompt ids equal to HF {same}/{len(c)}")
        if same != len(c):
            ok = False
    d = hfr[3]["d"]
    if d:
        lines.append(f"d R3: HF teacher-forced on engine trajectories: top-1 {statistics.mean(x['top1'] for x in d):.4f}, NLL {statistics.mean(x['nll'] for x in d):.4f} over {len(d)} (reported, not gated)")
    if not ok:
        print("\n".join(lines))
        print("T0 verdict: INCOMPLETE")
        return 1
    hours = lambda n, s: n * TOKENS * (1 / s[1] + 1 / s[3]) / 3600 if len(s) == 2 else float("inf")
    n1024, n512, e1024 = hours(TRAIN + DEV, speed_b), hours(512 + DEV, speed_b), hours(TRAIN + DEV, speed_c)
    lines.append(f"projection: N train 1024 {n1024:.2f} GPU h, N train 512 {n512:.2f} GPU h, E train 1024 {e1024:.2f} GPU h (limit {BUDGET_H})")
    if a_pass and n1024 <= BUDGET_H:
        choice = "N, train 1024"
    elif a_pass and n512 <= BUDGET_H:
        choice = "N, train 512"
    elif e1024 <= BUDGET_H:
        choice = "E, train 1024 (cross-backend: E-S11 / E-W31)"
    else:
        choice = "BLOCKED on budget"
    lines.append(f"a: {'PASS' if a_pass else 'FAIL'}")
    print("\n".join(lines))
    print(f"T0 verdict: {choice}")
    return 0


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "engine":
        engine(sys.argv[2], sys.argv[3], sys.argv[4], int(sys.argv[5]), *(int(x) for x in sys.argv[6:7]))
    elif cmd == "hf":
        hf(sys.argv[2], sys.argv[3], int(sys.argv[4]))
    elif cmd == "report":
        sys.exit(report(sys.argv[2]))
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
