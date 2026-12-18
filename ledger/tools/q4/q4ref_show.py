"""Summarise qwen4-ref outputs: per prompt, each position's next-token NLL and top-5 (gap to log-sum-exp)."""
import glob, json, os, sys
from tokenizers import Tokenizer
d = sys.argv[1]; tok = Tokenizer.from_file(sys.argv[2])
for f in sorted(glob.glob(os.path.join(d, "p*.json"))):
    r = json.load(open(f))
    nll = [p["next_nll"] for p in r["positions"] if p["next_nll"] is not None]
    print(os.path.basename(f), "seconds", round(r["seconds"], 1), "tokens", len(r["tokens"]), "mean next NLL", round(sum(nll) / len(nll), 4))
    for i, p in enumerate(r["positions"]):
        top = p["top"][:5]
        print(" ", i, repr(tok.decode([p["token"]])), "nll_next", None if p["next_nll"] is None else round(p["next_nll"], 3),
              [(tok.decode([t]), round(p["logsumexp"] - l, 3)) for t, l in top])
    print("  layer_rms last token", [round(x[-1], 3) for x in r["layer_rms"]][::4])
