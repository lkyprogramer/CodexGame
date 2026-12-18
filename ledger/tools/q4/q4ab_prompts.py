"""Q4-11 step 2 prompts (queue 2026-12-06a): three chat prompts rendered as Qwen4's encoder renders a
user turn with the default reasoning effort (system "Reasoning effort is set to high.", then the generation
prompt with <think>), written as whitespace-separated ids. The template is written out here, not imported.
Usage: q4ab_prompts.py <tokenizer.json> <out dir>
"""
import json, sys
from tokenizers import Tokenizer

tk, out = sys.argv[1:3]
T = Tokenizer.from_file(tk)
Q = {
    "a1": "A train leaves at 9:40 and arrives at 13:05. How many minutes is the trip? Explain briefly.",
    "a2": "Write a Python function that returns the n-th Fibonacci number iteratively, with a docstring.",
    "a3": "用三句话解释为什么天空是蓝色的。",
}
specials = [T.token_to_id(s) for s in ("<|im_start|>", "<|im_end|>", "<think>")]
assert all(x is not None for x in specials), specials
meta = {}
for k, q in Q.items():
    s = "<|im_start|>system\nReasoning effort is set to high.<|im_end|>\n<|im_start|>user\n" + q + "<|im_end|>\n<|im_start|>assistant\n<think>"
    ids = T.encode(s, add_special_tokens=False).ids
    assert T.decode(ids, skip_special_tokens=False) == s, k
    assert ids.count(specials[0]) == 3 and ids.count(specials[1]) == 2 and ids[-1] == specials[2], k
    assert len(ids) <= 128, (k, len(ids))
    with open(f"{out}/{k}.ids", "w") as f:
        f.write(" ".join(map(str, ids)) + "\n")
    meta[k] = {"text": q, "tokens": len(ids)}
json.dump({"specials": specials, "prompts": meta}, open(f"{out}/prompts.json", "w"), ensure_ascii=False)
print(json.dumps(meta, ensure_ascii=False))
