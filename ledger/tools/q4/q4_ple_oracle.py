"""PLE n-gram ids from transformers Qwen4MoeTextNGramEmbedding (no table: the embedding returns the ids)."""
import json, sys, random, hashlib, inspect
import torch
from transformers.models.qwen4_moe import modeling_qwen4_moe as m
from transformers.models.qwen4_moe.configuration_qwen4_moe import Qwen4MoeTextConfig

cfg_path, out_path = sys.argv[1], sys.argv[2]
root = json.load(open(cfg_path))
t = dict(root.get("text_config", root))
cfg = Qwen4MoeTextConfig(**t)


class Ids(torch.nn.Module):
    def __init__(self, n, d):
        super().__init__()
        self.weight = torch.nn.Parameter(torch.zeros(1))
        self.rows = n

    def forward(self, ids):
        return ids.to(torch.float64).unsqueeze(-1)


orig = m.nn.Embedding
m.nn.Embedding = Ids
try:
    emb = m.Qwen4MoeTextNGramEmbedding(cfg, cfg.ple_embed_dim, layer_idx=cfg.ple_layer_ids[0] - 1, ple_layer_index=0)
finally:
    m.nn.Embedding = orig
EOS = emb.eos_token_id
V = cfg.vocab_size
rng = random.Random(1)
seqs = [
    [11, 220, 3, EOS, 5, 5, V - 1, EOS, EOS, 0, 7, 9],
    [EOS],
    [0],
    [V - 1, V - 2],
    [rng.randrange(V) for _ in range(64)],
]
seqs[4][10] = EOS
seqs[4][40] = EOS
seqs[4][41] = EOS
cases = []
with torch.no_grad():
    for s in seqs:
        ids = emb(torch.tensor([s], dtype=torch.long), None)[0]
        v = ids.to(torch.int64).tolist()
        assert all(float(x).is_integer() for row in ids.tolist() for x in row)
        cases.append({"tokens": s, "ids": v})
src = inspect.getsource(m).encode()
out = {
    "source": "transformers 4906c77ca06737ecc56649c731cf105848224877 Qwen4MoeTextNGramEmbedding",
    "modeling_sha256": hashlib.sha256(src).hexdigest(),
    "config": cfg_path.split("/models/")[-1],
    "eos": EOS,
    "multipliers": emb.layer_multipliers.tolist(),
    "head_sizes": emb.ngram_heads_vocab_sizes.tolist(),
    "head_offsets": emb.ngram_heads_offsets.tolist(),
    "padded_rows": emb.ngram_embedding.rows,
    "cases": cases,
}
json.dump(out, open(out_path, "w"), separators=(",", ":"))
print(json.dumps({k: v for k, v in out.items() if k != "cases"}))
