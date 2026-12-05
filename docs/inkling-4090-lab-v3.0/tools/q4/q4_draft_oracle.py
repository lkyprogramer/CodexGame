"""Q4-11 fixture: SpecForge DFlash2DraftModel (9d585d67, eager attention, float32) on a tiny configuration with seeded
random weights, one block at two committed lengths, for the f64 reference in fork q4-m0 `qwen4/draft_ref.rs`.

Release structure kept: causal GQA (4 query heads on 2 KV heads), q/k norm per head before rotate-half RoPE, a sliding
window (10) shorter than the first case's context so the per-row cut is exercised, block 8, a grouped causal
convolution of kernel 2 around attention and MLP (group size 8 of hidden 16: 2 groups, so "group size" and "number of
groups" give different shapes), plain RMSNorm (weight offset 0), 2 target layers fused by fc and
hidden_norm, no softcap or output scaling, the low-rank candidate selector. Every parameter is random (norm weights
1 + noise, the successor codebook non-zero), so a dropped term shows. Weights are exported under the release checkpoint
names (the SGLang converter's renaming: backbone.layers. -> layers., backbone.final_norm. -> norm., fusion. -> ''),
plus the target's embed_tokens and lm_head. The script stops if a top-k cut, the order inside the top k or a selector
argmax is within 1e-4 of a tie (the choice would be implementation-defined).
usage: python -I q4_draft_oracle.py SPECFORGE_SRC OUT.json
"""
import hashlib, json, os, sys

src, out_path = sys.argv[1], sys.argv[2]
sys.path.insert(0, src)  # the SpecForge tree (read-only); -I keeps the working directory off sys.path
import torch
import transformers
from specforge.modeling.draft.hf_config import SpecForgeDraftConfig
from specforge.modeling.draft.models.dflash2 import DFlash2DraftModel
from specforge.modeling.draft.layers.inputs import LayerInputs
from specforge.modeling.draft.layers.attention.masks import AttentionLayout, ContextBlocks

H, TH, V, BLOCK, MASK, K, LAYERS = 16, 16, 20, 8, 19, 4, 2  # target_bindings require target hidden == draft hidden
CFG = {
    "schema_version": 1, "model_type": "specforge_draft", "architectures": ["DFlash2DraftModel"], "extensions": [],
    "hidden_size": H, "vocab_size": V, "draft_vocab_size": V, "max_position_embeddings": 256, "initializer_range": 0.02,
    "tie_word_embeddings": False,
    "attention_configs": {"swa": {
        "type": "gqa", "rope_parameters": None, "num_attention_heads": 4, "num_key_value_heads": 2, "head_dim": 8,
        "qk_norm": True, "attention_bias": False, "output_gate": False, "is_causal": True, "sliding_window": 10,
        "attention_dropout": 0.0, "qk_norm_position": "before_rope", "qk_norm_scope": "head", "qk_norm_config": None}},
    "mlp_configs": {"dense": {"type": "dense", "intermediate_size": 24, "hidden_act": "silu"}},
    "conv_configs": {"conv": {"type": "grouped_causal", "kernel_size": 2, "group_size": 8}},
    "layer_configs": {"swa_dense": {"attention": "swa", "mlp": "dense", "sublayer_conv": "conv"}},
    "layer_types": ["swa_dense"] * LAYERS, "num_hidden_layers": LAYERS,
    "norm_config": {"type": "rms", "eps": 1e-06, "weight_offset": 0, "has_weight": True},
    "residual_config": {"type": "standard"},
    "rope_parameters": {"rope_type": "default", "rope_theta": 10000, "partial_rotary_factor": 1.0, "interleaved": False},
    "spec_config": {
        "block": {"block_size": BLOCK},
        "target_features": {"hidden_size": TH, "mask_token_id": MASK, "target_layer_ids": [1, 3]},
        "mtp": None, "selector_rank": 3, "selector_top_k": K, "output_multiplier": 1.0, "final_logit_softcapping": None},
    "target_bindings": ["embed_tokens", "lm_head"], "target_logit_transform": {"type": "none"},
}
RENAME = (("backbone.layers.", "layers."), ("backbone.final_norm.", "norm."), ("fusion.", ""))
RELEASE = {f"layers.{i}.{n}" for i in range(LAYERS) for n in (
    "input_layernorm.weight", "post_attention_layernorm.weight", "self_attn.q_proj.weight", "self_attn.k_proj.weight",
    "self_attn.v_proj.weight", "self_attn.o_proj.weight", "self_attn.q_norm.weight", "self_attn.k_norm.weight",
    "mlp.gate_proj.weight", "mlp.up_proj.weight", "mlp.down_proj.weight", "attention_conv.base_kernel",
    "attention_conv.kernel_projection.weight", "mlp_conv.base_kernel", "mlp_conv.kernel_projection.weight")} | {
    "fc.weight", "hidden_norm.weight", "norm.weight", "candidate_selector.hidden_projection.weight",
    "candidate_selector.predecessor_codebook", "candidate_selector.successor_codebook",
    "embed_tokens.weight", "lm_head.weight"}


def rename(n):
    for a, b in RENAME:
        if n.startswith(a):
            return b + n[len(a):]
    return n


def tied(v, k):
    """Smallest gap among the first k + 1 sorted values (the cut and the order inside the top k)."""
    s = torch.sort(v, descending=True).values[: k + 1]
    return float((s[:-1] - s[1:]).min())


def build(seed):
    torch.manual_seed(seed)
    model = DFlash2DraftModel(SpecForgeDraftConfig.from_dict(CFG), backend="eager", dtype=torch.float32).eval()
    with torch.no_grad():
        for name, p in model.named_parameters():
            if name.endswith("norm.weight"):
                p.copy_(1.0 + 0.3 * (2.0 * torch.rand(p.shape) - 1.0))
            else:
                p.copy_(0.5 * torch.randn(p.shape))
        # The target's embed_tokens and lm_head are bound modules: install them as the checkpoint loader would
        # (target_logit_transform "none" leaves them unchanged); they stay out of the draft state_dict.
        for m in (model.embed_tokens, model.lm_head):
            m.load_target_weight(m.weight.detach().clone())
    return model


def case(model, p, anchor):
    feats = torch.randn(1, p, 2 * TH)
    ids = torch.full((1, BLOCK), MASK, dtype=torch.long)
    ids[0, 0] = anchor
    query = torch.arange(p, p + BLOCK).unsqueeze(0)
    keys = torch.cat((torch.arange(p).unsqueeze(0), query), dim=1)
    layout = AttentionLayout(query_positions=query, key_positions=keys, context_blocks=ContextBlocks(
        block_size=BLOCK, context_lengths=torch.tensor([[p]]), context_valid=torch.ones(1, p, dtype=torch.bool),
        active_blocks=torch.tensor([[True]])))
    entries = tuple(LayerInputs(position_ids=keys, attention_layout=layout) for _ in range(LAYERS))
    with torch.no_grad():
        out = model(ids, feats, entries)
        hidden, logits = out.hidden_states[0], out.logits[0]
        rows = logits[1:]
        gaps = [tied(r, K) for r in rows]
        top = torch.topk(rows, K, dim=-1)
        sel = model.candidate_selector
        path, prev, sgaps = [], torch.tensor([anchor]), []
        for e in range(BLOCK - 1):
            sc = sel.score_candidates(candidate_ids=top.indices[e][None], unary_logits=top.values[e][None],
                                      hidden_states=hidden[e + 1][None], predecessor_ids=prev)[0]
            sgaps.append(tied(sc, 1))
            prev = top.indices[e][sc.argmax()][None]
            path.append(int(prev))
        ref = sel.greedy_path(candidate_ids=top.indices[None], unary_logits=top.values[None],
                              hidden_states=hidden[1:][None], anchor_token_ids=torch.tensor([anchor]))[0].tolist()
    assert ref == path, (ref, path)
    return {"p": p, "anchor": anchor, "feats": feats.flatten().tolist(), "hidden": hidden.flatten().tolist(),
            "candidates": top.indices.tolist(), "logits": top.values.tolist(), "path": path,
            "min_topk_gap": min(gaps), "min_select_gap": min(sgaps)}


def sha(rel):
    with open(os.path.join(src, rel), "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


for attempt in range(20):
    seed = 20261211 + attempt
    model = build(seed)
    cases = [case(model, 13, 7), case(model, 3, 2)]
    if all(c["min_topk_gap"] > 1e-4 and c["min_select_gap"] > 1e-4 for c in cases):
        break
else:
    sys.exit("every seed tied")
weights = {}
for n, t in list(model.state_dict().items()) + [("embed_tokens.weight", model.embed_tokens.weight), ("lm_head.weight", model.lm_head.weight)]:
    weights[rename(n)] = {"shape": list(t.shape), "data": t.detach().flatten().tolist()}
assert set(weights) == RELEASE, sorted(set(weights) ^ RELEASE)
files = ["specforge/modeling/draft/models/dflash2.py", "specforge/modeling/draft/layers/decoder.py",
         "specforge/modeling/draft/layers/attention/gqa.py", "specforge/modeling/draft/layers/attention/masks.py",
         "specforge/modeling/draft/layers/conv/grouped_causal.py", "specforge/modeling/draft/heads/candidate_selector.py"]
json.dump({"seed": seed, "torch": torch.__version__, "transformers": transformers.__version__,
           "specforge_sha256": {f: sha(f) for f in files}, "config": CFG, "weights": weights, "cases": cases},
          open(out_path, "w"))
print("seed", seed, "cases", [(c["p"], c["path"], round(c["min_topk_gap"], 4), round(c["min_select_gap"], 4)) for c in cases])
