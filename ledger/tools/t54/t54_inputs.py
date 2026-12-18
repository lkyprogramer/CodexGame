"""T54 inputs.

prompts: the prompt ids of the 22 groups (chat: frozen W2 V8 prompts; tool: one tool round trip
built with the native chat template; long: repository text from T17), plus inputs/prompts.json.
manifest: after generation, the dump-verify-logits manifests (one per group, its three settings)
and cases.json with the generated tokens, the stop position and the last length of each case.

usage: t54_inputs.py prompts CONTRACT RUN_DIR W2_T13_DIR TASKS_DIR TINY_JSON T17_INPUTS NATIVE_DIR
       t54_inputs.py manifest CONTRACT RUN_DIR
"""
import hashlib
import json
import sys
from pathlib import Path


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def write_ids(path, ids):
    text = " ".join(map(str, ids))
    path.write_text(text)
    return sha(text)


def prompts(contract, run, w2, tasks, tiny, t17, native):
    out = run / "inputs"
    out.mkdir(parents=True, exist_ok=False)
    rows = []
    for name in contract["groups"]["chat"]["names"]:
        ids = [int(t) for t in (w2 / f"{name}.ids").read_text().split()]
        rows.append({"group": name, "family": "chat", "prompt_len": len(ids), "sha256": write_ids(out / f"{name}.ids", ids), "source": f"W2 t13 {name}.ids"})
    from transformers import AutoTokenizer  # only the tool prompts need it

    tok = AutoTokenizer.from_pretrained(str(native))
    spec = contract["groups"]["tool"]
    by_id = {c["case_id"]: c for c in json.loads(tiny.read_text())["cases"]}
    tools = [{"type": "function", "function": t} for t in spec["tools"]]
    for name in spec["names"]:
        case = by_id[name]
        prompt = (tasks / name / "prompt.md").read_bytes()
        if hashlib.sha256(prompt).hexdigest() != case["sha256"]["prompt.md"]:
            sys.exit(f"{name}: prompt.md does not match tiny.json")
        target = case["allowed_changes"][0]
        body = (tasks / name / "workspace" / target).read_text()
        messages = [
            {"role": "system", "content": spec["system"]},
            {"role": "user", "content": prompt.decode()},
            {"role": "assistant", "content": "", "tool_calls": [{"id": "call_1", "type": "function", "function": {"name": "read", "arguments": {"path": target}}}]},
            {"role": "tool", "tool_call_id": "call_1", "content": body},
        ]
        text = tok.apply_chat_template(messages, tools=tools, reasoning_effort="none", add_generation_prompt=True, tokenize=False)
        ids = tok(text, add_special_tokens=False)["input_ids"]
        (out / f"{name}.txt").write_text(text)
        rows.append({"group": name, "family": "tool", "prompt_len": len(ids), "sha256": write_ids(out / f"{name}.ids", ids), "source": f"T60 tiny {name} + read {target}"})
    for name in contract["groups"]["long"]["names"]:
        line = (t17 / f"{name}.tsv").read_text().split("\n")[0]
        _, lens, ids = line.split("\t", 2)
        n = int(lens.split(",")[0])
        ids = [int(t) for t in ids.split()][:n]
        if len(ids) != n:
            sys.exit(f"{name}: short line")
        rows.append({"group": name, "family": "long", "prompt_len": n, "sha256": write_ids(out / f"{name}.ids", ids), "source": f"T17 {name}.tsv first length"})
    (out / "prompts.json").write_text(json.dumps(rows, indent=1) + "\n")
    for r in rows:
        print(r["group"], r["family"], r["prompt_len"], r["sha256"][:16])


def spec_tokens(path):
    for line in path.read_text().splitlines():
        if line.startswith("spec tokens: ["):
            return [int(t) for t in line[len("spec tokens: ["):-1].split(",")]
    return None


def manifest(contract, run):
    n, k = contract["generate_tokens"], contract["draft"]["k"]
    stops = set(contract["stop_tokens"])
    prompts = json.loads((run / "inputs" / "prompts.json").read_text())
    man = run / "man"
    man.mkdir(exist_ok=False)
    cases, bad = [], []
    for pr in prompts:
        g, l0 = pr["group"], pr["prompt_len"]
        prompt = (run / "inputs" / f"{g}.ids").read_text()
        if sha(prompt) != pr["sha256"]:
            sys.exit(f"{g}: prompt ids changed")
        lines = []
        for st in contract["settings"]:
            name = f"{g}_{st['id']}"
            rcf, txt = run / "gen" / f"{name}.rc", run / "gen" / f"{name}.txt"
            rc = rcf.read_text().strip() if rcf.exists() else "missing"
            gen = spec_tokens(txt) if txt.exists() else None
            if rc != "0" or gen is None or len(gen) != n:
                bad.append(f"{name}: rc {rc}, {None if gen is None else len(gen)} tokens")
                continue
            stop = next((i for i, t in enumerate(gen) if t in stops), None)
            lend = l0 + n - k - 1 if stop is None else min(l0 + stop, l0 + n - k - 1)
            case = {"name": name, "group": g, "family": pr["family"], "setting": st["id"], "T": st["temperature"], "top_p": st["top_p"],
                    "seed": contract["seed"], "prompt_len": l0, "prompt_sha256": pr["sha256"], "gen": gen, "stop": stop, "lend": lend}
            if lend - l0 < 2:
                case["skipped"] = "stops at once"
            else:
                lines.append(f"{name}\t{l0},{lend}\t{prompt} {' '.join(map(str, gen))}")
            cases.append(case)
        if lines:
            (man / f"{g}.tsv").write_text("\n".join(lines) + "\n")
    (run / "cases.json").write_text(json.dumps({"cases": cases}) + "\n")
    for c in cases:
        print(c["name"], "stop", c["stop"], "lend", c["lend"], c.get("skipped", ""))
    if bad:
        sys.exit(f"generation incomplete ({len(bad)} cases): " + "; ".join(bad[:8]))


def main():
    cmd, contract, run = sys.argv[1], json.loads(Path(sys.argv[2]).read_text()), Path(sys.argv[3])
    if cmd == "prompts":
        prompts(contract, run, *map(Path, sys.argv[4:9]))
    elif cmd == "manifest":
        manifest(contract, run)
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
