#!/usr/bin/env python3
"""T52 LPW07 H1 confirmation, training (lpw07_contract.json): the matched-problem protocol of LPW v1 6.2, R_L = 1.
usage: lpw07_train.py plan GEN_DIR SEED                       order, windows and tokens of both arms for one seed (CPU only, JSON)
       lpw07_train.py train MODEL GEN_DIR ARM SEED OUT_DIR    train S11 (R1 teacher) or W31 (R3 teacher) with seed 1, 2 or 3

Both arms of a seed see the same problem ids (pairing.json train_ids of the LPW03 generation), the same order
(sha256('lpw07|SEED|' + id)), the same windows of 8 complete samples, the same number of optimizer steps (one full
epoch) and the same LoRA A initialisation (torch seed SEEDS[SEED]); the learning-rate clock is the update step,
(step + 0.5) / steps, with LPW03's 5% linear warm-up and linear decay. Only the teacher trajectories differ, so the
output-token counts differ and are reported. Optimizer, loss, mask, trainables and gates are LPW03's
(lpw03_train.py)."""
import hashlib
import importlib.util
import json
import resource
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
ARMS = {"S11": 1, "W31": 3}
SEEDS = {1: 20261205, 2: 20261206, 3: 20261207}
WINDOW, LR, WARM, BUDGET_S = 8, 5e-5, 0.05, 5400
FAILS = []


def _lpw03():
    spec = importlib.util.spec_from_file_location("lpw03_train", HERE / "lpw03_train.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


T3 = _lpw03()


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name, detail, flush=True)
    if not ok:
        FAILS.append(name)


def lr_at(step, steps):
    frac = (step + 0.5) / steps
    return max(0.0, LR * (frac / WARM if frac < WARM else (1 - frac) / (1 - WARM)))


def plan(gen, seed):
    if seed not in SEEDS:
        raise SystemExit(f"seed {seed} is not one of {sorted(SEEDS)}")
    pair = json.loads((Path(gen) / "pairing.json").read_text())
    recs = {r: T3.records(gen, r) for r in (1, 3)}
    ids = sorted(pair["train_ids"], key=lambda i: hashlib.sha256(f"lpw07|{seed}|{i}".encode()).hexdigest())
    for r in (1, 3):
        for i in ids:
            x = recs[r][i]
            if x["truncated"] or x["finish"] != "stop" or x["output_token_ids"][-2:] != [200010, 200006]:
                raise SystemExit(f"{i} R{r}: not a stopped trajectory ending 200010 200006")
    windows = [ids[a:a + WINDOW] for a in range(0, len(ids), WINDOW)]
    tokens = {arm: sum(len(recs[r][i]["output_token_ids"]) for i in ids) for arm, r in ARMS.items()}
    return {"seed": seed, "torch_seed": SEEDS[seed], "paired": len(ids), "order": ids, "windows": windows, "steps": len(windows), "tokens": tokens}


def train(model_dir, gen, arm, seed, out):
    import torch
    import torch.nn.functional as F
    from torch.utils.checkpoint import checkpoint
    from safetensors.torch import load_file, save_file
    import lpw_model as L

    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    p = plan(gen, seed)
    recs = T3.records(gen, ARMS[arm])
    dev = json.loads((Path(gen) / "pairing.json").read_text())["dev_ids"]
    dev_recs = {r: T3.records(gen, r) for r in (1, 3)}

    def seq_of(x):
        return torch.tensor([x["prompt_token_ids"] + x["output_token_ids"]], device="cuda"), len(x["prompt_token_ids"])

    def masked_sum(model, seq, n, chunk=64):
        hidden = L.forward_hidden(model, seq)
        h, y = hidden[0, n - 1:-1], seq[0, n:]

        def piece(hh, yy):
            return F.cross_entropy(model.logit_softcap(model.lm_head(hh).float()), yy, reduction="sum")
        tot = hidden.new_zeros((), dtype=torch.float32)
        for b in range(0, h.shape[0], chunk):
            tot = tot + checkpoint(piece, h[b:b + chunk], y[b:b + chunk], use_reentrant=False)
        return tot, y.numel()

    def dev_nll(model):
        model.eval()
        res = {}
        with torch.no_grad():
            for r in (1, 3):
                s = n = 0
                for i in dev:
                    t, k = masked_sum(model, *seq_of(dev_recs[r][i]))
                    s += float(t)
                    n += k
                res[f"dev_R{r}_traj"] = s / n
        model.train()
        return res

    def full_hash(model):
        h = hashlib.sha256()
        for n2, t in sorted(list(model.named_parameters()) + list(model.named_buffers())):
            if not t.requires_grad:
                h.update(n2.encode())
                h.update(t.detach().contiguous().cpu().reshape(-1).view(torch.uint8).numpy().tobytes())
        for i, layer in enumerate(model.model.layers):
            for proj in ("w13", "w2"):
                w = getattr(layer.mlp.experts, proj)
                for t in (w.codes, w.scales) + ((w.factor,) if w.factor is not None else ()):
                    h.update(("%d%s" % (i, proj)).encode())
                    h.update(t.detach().contiguous().cpu().reshape(-1).view(torch.uint8).numpy().tobytes())
        return h.hexdigest()

    model = L.load_text_model(model_dir, passes=1)
    first = recs[p["windows"][0][0]]
    with torch.no_grad():
        base_loss = float(masked_sum(model, *seq_of(first))[0])
    torch.manual_seed(SEEDS[seed])
    params = L.attach_lora(model)
    check("trainables", sum(t.numel() for t in params) == 1032192, sum(t.numel() for t in params))
    a_sha = hashlib.sha256(b"".join(t.detach().float().cpu().contiguous().numpy().tobytes() for t in params)).hexdigest()
    with torch.no_grad():
        zero_loss = float(masked_sum(model, *seq_of(first))[0])
    check("zero LoRA reproduces the base loss exactly", zero_loss == base_loss, "%.9g vs %.9g" % (zero_loss, base_loss))
    model.train()
    model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
    before = full_hash(model)
    nll0 = dev_nll(model)
    print("dev NLL before", nll0, flush=True)
    opt = torch.optim.AdamW(params, lr=LR, betas=(0.9, 0.95), weight_decay=0.0)
    done, t_start, stopped, steps = 0, time.time(), False, p["steps"]
    log = open(out / "log.jsonl", "w")
    step = -1
    with T3.Peak() as pk:
        for step, win in enumerate(p["windows"]):
            if time.time() - t_start > BUDGET_S:
                stopped = True
                break
            t0 = time.time()
            wt = sum(len(recs[i]["output_token_ids"]) for i in win)
            lr = lr_at(step, steps)
            for g in opt.param_groups:
                g["lr"] = lr
            acc = 0.0
            for i in win:
                tot, _ = masked_sum(model, *seq_of(recs[i]))
                loss = tot / wt
                loss.backward()
                acc += float(loss)
            gn = float(torch.nn.utils.clip_grad_norm_(params, 1.0))
            ok = acc == acc and abs(acc) != float("inf") and gn == gn and abs(gn) != float("inf")
            if not ok:
                check("step %d finite" % step, False, "loss %r gradnorm %r" % (acc, gn))
                break
            opt.step()
            opt.zero_grad(set_to_none=True)
            done += wt
            row = {"step": step, "samples": len(win), "tokens": wt, "consumed": done, "lr": lr, "loss": acc, "gradnorm": gn, "s": round(time.time() - t0, 2)}
            log.write(json.dumps(row) + "\n")
            log.flush()
            if step % 8 == 0 or step == steps - 1:
                print("step %d/%d loss %.5f lr %.2e gradnorm %.4f tokens %d %.1f s" % (step, steps, acc, lr, gn, done, row["s"]), flush=True)
        peak = pk.peak
    train_s = time.time() - t_start
    steps_done = step + 1 - int(stopped) if step >= 0 else 0
    check("budget", not stopped, "training wall %.0f s (limit %d)" % (train_s, BUDGET_S))
    check("all steps", steps_done == steps, "%d of %d" % (steps_done, steps))
    nll1 = dev_nll(model)
    print("dev NLL after", nll1, flush=True)
    check("base bytes unchanged", full_hash(model) == before, before[:16])
    total = int(subprocess.run(["nvidia-smi", "--query-gpu=memory.total", "--format=csv,noheader,nounits"], capture_output=True, text=True).stdout.split()[0])
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024
    check("memory", total - peak >= 2048 and rss <= 49152, "device peak %d MiB of %d, RSS %d MiB" % (peak, total, rss))
    lora = {}
    cfg = model.config
    for li in range(cfg.loop_layer_index_start, cfg.loop_layer_index_end):
        attn = model.model.layers[li].self_attn
        for tag, holder in (("q", attn.q_proj), ("o", attn.o_proj)):
            lora[f"core.{li}.{tag}.A"] = holder.linear.A.detach().float().cpu().contiguous()
            lora[f"core.{li}.{tag}.B"] = holder.linear.B.detach().float().cpu().contiguous()
    lora["scale"] = torch.tensor([2.0])  # alpha / r, read by the engine sidecar (ASTRAL_LORA)
    save_file(lora, str(out / "lora.safetensors"), metadata={"rank": "8", "alpha": "16", "scale": "2.0", "arm": f"{arm}-s{seed}", "layers": "6-17", "targets": "q_proj.linear o_proj.linear"})
    back = load_file(str(out / "lora.safetensors"))
    check("export reloads bit-identical", set(back) == set(lora) and all(torch.equal(back[k], lora[k]) for k in lora), len(lora))
    summary = {"arm": arm, "seed": seed, "torch_seed": SEEDS[seed], "R_T": ARMS[arm], "init_sha256": a_sha, "order_sha256": hashlib.sha256(json.dumps(p["order"]).encode()).hexdigest(),
               "steps_planned": steps, "steps_done": steps_done, "samples": sum(map(len, p["windows"])), "tokens": done, "tokens_planned": p["tokens"][arm],
               "train_s": round(train_s, 1), "peak_mib": peak, "rss_mib": rss, "dev_nll_before": nll0, "dev_nll_after": nll1,
               "lora_sha256": hashlib.sha256((out / "lora.safetensors").read_bytes()).hexdigest(), "base_hash": before, "fails": FAILS}
    (out / "summary.json").write_text(json.dumps(summary, indent=1) + "\n")
    print("RESULT", "FAIL %s" % FAILS if FAILS else "PASS", flush=True)
    return 1 if FAILS else 0


def main():
    a = sys.argv[1:]
    if a[:1] == ["plan"] and len(a) == 3:
        p = plan(a[1], int(a[2]))
        print(json.dumps({k: v for k, v in p.items() if k not in ("order", "windows")} | {"order_sha256": hashlib.sha256(json.dumps(p["order"]).encode()).hexdigest()}, indent=1))
        return 0
    if a[:1] == ["train"] and len(a) == 6 and a[3] in ARMS:
        return train(a[1], a[2], a[3], int(a[4]), a[5])
    sys.exit(__doc__)


if __name__ == "__main__":
    sys.exit(main())
