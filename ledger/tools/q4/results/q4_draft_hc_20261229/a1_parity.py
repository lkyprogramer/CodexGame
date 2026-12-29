#!/usr/bin/env python3
"""rules_a1.txt, part (1): a1_parity.py <request log> <data dir> <records> <draft> <base> <target> <vocabulary>"""
import json, os, sys, importlib.util
import numpy as np, torch, torch.nn.functional as F
s = importlib.util.spec_from_file_location("t2", os.path.expanduser("~/inkling-lab-v3/scratch/n24/train2.py")); t2 = importlib.util.module_from_spec(s); s.loader.exec_module(t2)
log, data, rec, draft, base, target, vocab = sys.argv[1:]; dev = "cuda"; BL = t2.BL
cfg = json.load(open(base + "/config.json")); d = t2.load(base + "/model.safetensors"); fc = d.pop("fc.weight").double().to(dev); net = t2.Draft(d, cfg).to(dev)
i = t2.load(draft + "/model.safetensors"); g = i.pop("fc.weight").double().to(dev)
with torch.no_grad():
    net.map.copy_(torch.linalg.solve(fc @ fc.T, fc @ g.T).T.float())
    for k, v in i.items(): net.p[k.replace(".", "/")].copy_(v.float())
big = {}
for f in sorted(os.listdir(target)):
    if f.endswith(".safetensors"): big |= t2.load(f"{target}/{f}", {"model.language_model.embed_tokens.weight", "lm_head.weight"})
emb = big["model.language_model.embed_tokens.weight"].to(dev); ids = torch.tensor(sorted({int(x) for x in open(vocab).read().split()})).to(dev); full = big["lm_head.weight"].to(dev)[ids].float().to(torch.bfloat16); del big
mask = emb[cfg["dflash_config"]["mask_token_id"]]; lines = [x["data"] for x in map(json.loads, open(log)) if x.get("event") == "request_end" and "round_log" in x["data"]]
allr = np.array(np.load(data + "/req.npy")); seqs = np.load(data + "/seq.npy", mmap_mode="r"); H = {}; dropped = 0
for n, x in enumerate(lines):
    q = allr[n]; assert x["prompt_tokens"] == q[1], (n, x["prompt_tokens"], int(q[1])); seq = np.asarray(seqs[q[0] : q[0] + q[2]]); R = {}; P = int(q[1]); got = x["tokens"]
    end = P + next((k for k, (u, w) in enumerate(zip(got, seq[P:])) if u != w), min(len(got), len(seq) - P))  # from here on the answer is another one than the record's
    for r in x["round_log"] or []:
        p, dr, acc = r[0], r[1], r[2]
        if p >= end: dropped += 1; break
        if dr and not r[6] and p + len(dr) < len(seq): R[p] = (dr, acc)
    H[int(q[0])] = R
print("requests", len(lines), "that left the record's text", dropped, "rounds", sum(map(len, H.values())))
D = [t2.Data([data], [rec], h, 64, 5) for h in (True, False)]; T = {k: [0, 0, 0, 0, 0] for k in ("q6", "full")}; eng = n = asked = 0
@torch.no_grad()
def walk(h, prev, m, head):
    out = []
    for t in range(1, m + 1):
        v, c = F.linear(h[t], head).float().topk(16); g = net.w("candidate_selector.predecessor_codebook")[prev] * F.linear(h[t], net.w("candidate_selector.hidden_projection.weight"))
        prev = int(ids[c[(v + (net.w("candidate_selector.successor_codebook")[ids[c]] @ g).float()).argmax()]]); out.append(prev)
    return out
same = lambda a, b: next((k for k, (u, w) in enumerate(zip(a, b)) if u != w), min(len(a), len(b)))
for S in D:
    for i, j, s0, m in S.segs:
        q = S.parts[i][2][j]; R = H.get(int(q[0]))
        if not R or not any(int(q[1]) + s0 <= p < int(q[1]) + s0 + m for p in R): continue
        if n > 40000: break
        b = [torch.from_numpy(v[None]).to(dev) for v in S.seg(i, j, s0, m)]; x = mask.expand(1, 64, BL, -1).clone(); x[:, :, 0] = emb[b[4][:, :, 0]]; seq = np.asarray(seqs[q[0] : q[0] + q[2]])
        for name in T:
            net.q = t2.levels("6") if name == "q6" else {}; head = t2.Fq.apply(full, 31).to(torch.bfloat16) if name == "q6" else full
            with torch.no_grad(), torch.autocast("cuda", torch.bfloat16):
                h = net(b[0].view(torch.bfloat16), b[1], x.float(), b[3], b[2])[0]
                for k in range(m):
                    p = int(b[3][0, k])
                    if p not in R: continue
                    dr, acc = R[p]; o = walk(h[k], int(b[4][0, k, 0]), len(dr), head); true = list(seq[p + 1 : p + 1 + len(dr)]); z = T[name]; e, a = same(dr, true), same(o, true)
                    z[0] += same(o, dr); z[1] += o == dr; z[2] += a; z[3] += a > e; z[4] += a < e
                    if name == "q6": eng += e; asked += len(dr); n += 1
print("rounds compared", n, "drafts", asked, "engine: tokens a round %.4f" % (1 + eng / n))
for k, z in T.items(): print("%-4s same drafts %.4f, whole rounds %.4f; tokens a round %.4f, against the engine %+.3f %%; rounds better %d worse %d" % (k, z[0] / asked, z[1] / n, 1 + z[2] / n, 100 * ((n + z[2]) / (n + eng) - 1), z[3], z[4]))
