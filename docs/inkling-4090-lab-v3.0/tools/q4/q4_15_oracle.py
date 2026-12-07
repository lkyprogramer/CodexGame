#!/usr/bin/env python3
"""Q4-15 G1 oracle: the release's chat template against the server's prompt ids.

usage: q4_15_oracle.py <model dir> <fixtures.json> <ids.json> <out.json>

<ids.json> is q4_15_e2e.py's A output ("g1": name -> ids from POST /tokenize). For each fixture the release's
tokenizer-compat/chat_template.jinja is rendered in a jinja2 sandbox (HF's tojson; the {% generation %} tags removed,
they only mark training spans) with add_generation_prompt, and compared with:
  layout   the ids decoded with the release tokenizer (special tokens kept) must equal the rendered text;
  controls the ids must hold exactly as many control tokens as the render of the same request with every
           control string in its data replaced by "X" (data never becomes a control token);
  flat     informational: whether the ids equal the rendered text tokenised in one piece. They need not: the
           release encoder tokenises scaffolding and data separately, so a data/scaffolding boundary such as
           "}" + "\n" differs from one-piece BPE (the template's own header says so).
Needs jinja2 and tokenizers (run with the lab's venv-convert python, -I).
"""
import json
import re
import sys
from pathlib import Path

import jinja2
from jinja2.sandbox import ImmutableSandboxedEnvironment
from tokenizers import Tokenizer

CONTROLS = ["<|im_start|>", "<|im_end|>", "<think>", "</think>", "<tool_call>", "</tool_call>", "<|endoftext|>"]


def raise_exception(message):
    raise jinja2.exceptions.TemplateError(message)


def tojson(x, ensure_ascii=False, indent=None, separators=None, sort_keys=False):
    return json.dumps(x, ensure_ascii=ensure_ascii, indent=indent, separators=separators, sort_keys=sort_keys)


def kwargs_of(body):
    out = {}
    extra = body.get("chat_template_kwargs") or {}
    for k in ("reasoning_effort", "enable_thinking", "preserve_thinking"):
        v = body.get(k)
        if v is None:
            v = extra.get(k)
        if v is not None:
            out[k] = v
    return out


def scrub(v):
    if isinstance(v, str):
        for c in CONTROLS:
            v = v.replace(c, "X")
        return v
    if isinstance(v, list):
        return [scrub(x) for x in v]
    if isinstance(v, dict):
        return {k: (x if k in ("role", "type", "id", "tool_call_id") else scrub(x)) for k, x in v.items()}
    return v


def main():
    model, fixtures, ids_path, out_path = map(Path, sys.argv[1:5])
    src = (model / "tokenizer-compat" / "chat_template.jinja").read_text(encoding="utf-8")
    src = re.sub(r"\{%-?\s*(?:end)?generation\s*-?%\}", "", src)
    env = ImmutableSandboxedEnvironment(trim_blocks=True, lstrip_blocks=True, extensions=["jinja2.ext.loopcontrols"])
    env.filters["tojson"] = tojson
    env.globals["raise_exception"] = raise_exception
    tpl = env.from_string(src)
    tok = Tokenizer.from_file(str(model / "tokenizer-compat" / "tokenizer.json"))
    control_ids = {tok.token_to_id(c) for c in CONTROLS}
    if None in control_ids or len(control_ids) != len(CONTROLS):
        raise SystemExit("tokenizer lacks a control token")
    got = json.loads(ids_path.read_text(encoding="utf-8"))["g1"]
    rows = []
    for fx in json.loads(fixtures.read_text(encoding="utf-8"))["fixtures"]:
        name, body = fx["name"], fx["body"]
        row = {"name": name}
        ids = got.get(name)
        if not isinstance(ids, list):
            row["error"] = "no ids from the server: %r" % (ids,)
            rows.append(row)
            continue

        def render(b):
            return tpl.render(messages=b["messages"], tools=b.get("tools"), add_generation_prompt=True, **kwargs_of(b))

        text = render(body)
        decoded = tok.decode(ids, skip_special_tokens=False)
        row["layout"] = decoded == text
        if not row["layout"]:
            i = next((k for k in range(min(len(text), len(decoded))) if text[k] != decoded[k]), min(len(text), len(decoded)))
            row["first_diff"] = {"at": i, "template": text[max(0, i - 40):i + 40], "server": decoded[max(0, i - 40):i + 40]}
        clean = render(scrub(body))
        want = sum(clean.count(c) for c in CONTROLS)
        have = sum(1 for t in ids if t in control_ids)
        row["controls"] = {"want": want, "have": have, "ok": want == have}
        row["flat"] = tok.encode(text, add_special_tokens=False).ids == ids
        row["tokens"] = len(ids)
        rows.append(row)
    ok = all(r.get("layout") is True and r.get("controls", {}).get("ok") is True for r in rows)
    res = {"fixtures": rows, "layout_ok": sum(1 for r in rows if r.get("layout") is True), "controls_ok": sum(1 for r in rows if r.get("controls", {}).get("ok")),
           "flat_equal": sum(1 for r in rows if r.get("flat") is True), "n": len(rows), "pass": ok, "jinja2": jinja2.__version__}
    out_path.write_text(json.dumps(res, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("G1", "PASS" if ok else "FAIL", "layout %d/%d controls %d/%d flat %d/%d" % (res["layout_ok"], res["n"], res["controls_ok"], res["n"], res["flat_equal"], res["n"]))


if __name__ == "__main__":
    main()
