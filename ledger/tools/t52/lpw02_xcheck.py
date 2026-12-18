#!/usr/bin/env python3
"""T52 LPW02 cross-check: the loaded HF model (lpw_model) against the engine's final logits (independent implementation).
  manifest IDS.json OUT.tsv            8 sequences x lengths 64,128,256,512 taken from the token file
  compare MODEL_DIR IDS.json DUMPDIR   HF logits after each prefix vs the engine's `dump-final-logits` files
Gates set on 2026-12-01 before the first run: (a) mean KL(engine || HF) <= 0.05 and top-1 agreement >= 0.90 over the
engine prefill logits; (b) negative control: the same comparison with HF at passes = 2 must have a mean KL at least 5x
larger, and passes = 1 larger than passes = 2. Softcapped logits are the model output (gated); raw logits reported too.
"""
import json
import sys

import numpy as np
import torch
import torch.nn.functional as F

OFF = [0, 3000, 6000, 9000, 12000, 15000, 18000, 21000]
LENS = [64, 128, 256, 512]


def load_ids(path):
    ids = json.load(open(path))
    return ids if isinstance(ids[0], int) else [t for row in ids for t in row]


def manifest(ids_path, out):
    ids = load_ids(ids_path)
    with open(out, "w") as f:
        for n, o in enumerate(OFF):
            seq = ids[o:o + LENS[-1]]
            f.write("x%d\t%s\t%s\n" % (n, ",".join(map(str, LENS)), " ".join(map(str, seq))))


def kl(p_logits, q_logits):
    p = F.log_softmax(p_logits.double(), -1)
    q = F.log_softmax(q_logits.double(), -1)
    return float((p.exp() * (p - q)).sum())


def compare(model_dir, ids_path, dump):
    import lpw_model as L
    ids = load_ids(ids_path)
    model = L.load_text_model(model_dir)
    model.eval()
    res = {}
    for passes in (3, 2, 1):
        model.config.loop_num_passes = passes
        for kind in ("prefill", "step"):
            rows = []
            for n, o in enumerate(OFF):
                seq = torch.tensor(ids[o:o + LENS[-1]], device="cuda")[None]
                for length in LENS:
                    with torch.no_grad():
                        h = model.model(input_ids=seq[:, :length], use_cache=False).last_hidden_state[0, -1]
                        raw = model.lm_head(h[None]).float()[0]
                        cap = model.logit_softcap(raw)
                    path = "%s/x%d_%d.%s.f32" % (dump, n, length, kind)
                    try:
                        eng = torch.from_numpy(np.fromfile(path, dtype=np.float32)).cuda()
                    except FileNotFoundError:
                        continue
                    if eng.numel() != raw.numel():
                        raise SystemExit("vocab mismatch %d %d" % (eng.numel(), raw.numel()))
                    same = int(eng.argmax() == cap.argmax())
                    rows.append((n, length, same, kl(eng, cap), kl(eng, raw), float(cap.max())))
            res[(passes, kind)] = rows
            k_cap = np.mean([r[3] for r in rows]); k_raw = np.mean([r[4] for r in rows])
            print("passes %d vs engine %s: n=%d top-1 %.4f mean KL softcap %.5f (max %.4f) raw %.5f" %
                  (passes, kind, len(rows), np.mean([r[2] for r in rows]), k_cap, max(r[3] for r in rows), k_raw), flush=True)
    p3 = res[(3, "prefill")]
    kl3 = float(np.mean([r[3] for r in p3])); top1 = float(np.mean([r[2] for r in p3]))
    kl2 = float(np.mean([r[3] for r in res[(2, "prefill")]])); kl1 = float(np.mean([r[3] for r in res[(1, "prefill")]]))
    ok_a = kl3 <= 0.05 and top1 >= 0.90
    ok_b = kl2 >= 5 * kl3 and kl1 > kl2
    print("XCHECK (a) KL %.5f top-1 %.4f -> %s" % (kl3, top1, "PASS" if ok_a else "FAIL"))
    print("XCHECK (b) negative control KL passes2 %.5f passes1 %.5f -> %s" % (kl2, kl1, "PASS" if ok_b else "FAIL"))
    print("XCHECK", "PASS" if ok_a and ok_b else "FAIL")
    sys.exit(0 if ok_a and ok_b else 1)


if sys.argv[1] == "manifest":
    manifest(sys.argv[2], sys.argv[3])
else:
    compare(sys.argv[2], sys.argv[3], sys.argv[4])
