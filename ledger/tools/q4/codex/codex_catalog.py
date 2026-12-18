"""v3.0.456: writes the Codex model catalog (GET /v1/codex/models, ASTRAL_CODEX_CATALOG) for the Qwen4 service. Codex
(0.178.0-alpha.5, protocol/src/openai_models.rs ModelInfo) needs base_instructions or model_messages.instructions_template; the
base instructions are Codex's own prompt for models it has no entry for (codex-rs/models-manager/prompt.md at the same tag),
given as a file so that the catalog follows the client version.
usage: python3 -IB codex_catalog.py PROMPT_MD OUT_JSON [SLUG] [CONTEXT_WINDOW]"""
import hashlib, json, os, sys

prompt_md, out = sys.argv[1], sys.argv[2]
slug = sys.argv[3] if len(sys.argv) > 3 else "openclaw/Qwen4-35B-A3B"
ctx = int(sys.argv[4]) if len(sys.argv) > 4 else 206848
base = open(prompt_md, encoding="utf-8").read()
model = {
    "slug": slug,
    "display_name": "Qwen4 35B-A3B (4090)",
    "description": "Qwen4-35B-A3B on the lab RTX 4090 (Astral engine, stateless Responses subset)",
    "default_reasoning_level": "xhigh",
    "supported_reasoning_levels": [
        {"effort": "low", "description": "Short thinking"},
        {"effort": "high", "description": "Thinking"},
        {"effort": "xhigh", "description": "Long thinking (the release's agent setting)"},
    ],
    "shell_type": "unified_exec",
    "visibility": "list",
    "supported_in_api": True,
    "priority": 1,
    "availability_nux": None,
    "upgrade": None,
    "base_instructions": base,
    # The engine returns its reasoning as reasoning_text (no summaries): no summary parameter is sent.
    "supports_reasoning_summary_parameter": False,
    "default_reasoning_summary": "none",
    "support_verbosity": False,
    "default_verbosity": None,
    # No freeform apply_patch tool (custom tools are refused); Codex still runs apply_patch given to its shell.
    "apply_patch_tool_type": None,
    "truncation_policy": {"mode": "bytes", "limit": 10000},
    "context_window": ctx,
    # Compaction before the window is full: at 170K tokens the room left (36K) still holds the default output cap (32,768).
    "auto_compact_token_limit": 170000,
    "experimental_supported_tools": [],
    "input_modalities": ["text"],
    "supports_search_tool": False,
}
tmp = out + ".tmp"
with open(tmp, "w", encoding="utf-8") as f:
    json.dump({"models": [model]}, f, ensure_ascii=False, indent=1)
    f.write("\n")
os.replace(tmp, out)
print("catalog %s: slug %s, context %d, base_instructions %d bytes sha256 %s" % (
    os.path.basename(out), slug, ctx, len(base.encode()), hashlib.sha256(base.encode()).hexdigest()[:16]))
