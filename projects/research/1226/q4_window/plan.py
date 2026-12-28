"""Pinned 37de801 fourth-batch binaries. All previews exit before device creation."""
import json
import os
import subprocess
import sys
from pathlib import Path

from gates import HERE, digest, need, source_contract, write

HOME = Path.home()
LAB = HOME / "inkling-lab-v3"
Q4 = LAB / "runs/q4"
PROD = HOME / "qwen4-prod"
THIRD = LAB / "runs/host-third-20261227-1318"
FOURTH = LAB / "runs/host-fourth-20261227-1443"
SOURCE = HOME / "taskbench/runs/replay/set_v1.jsonl"
TOOLS = HERE / "inputs"
PLAN = HERE / "plan.json"
RUN = HERE / "run"
DRIVER = LAB / "evidence/driver-baseline.txt"
GUARD = LAB / "pkg/tools/driver_guard.sh"
BINS = {
    "legacy": THIRD / "bin/astral-window-main-control",
    "control": FOURTH / "bin/astral-window-control",
    "trials": FOURTH / "bin/astral-window-trials",
}
MODEL_ROOT = LAB / "models/qwen4"
MODEL = MODEL_ROOT / "radixark-qwen4-35b-a3b-nvfp4@7d83fac"
OVERLAY = MODEL_ROOT / "swift-attn-overlay@b4be5d4"
IQ = MODEL_ROOT / "ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
DRAFT = PROD / "draft/dflash2-ft-d2f2892f"
PRESET = "qwen4-rtx4090@1"
NAME = "openclaw/Qwen4-35B-A3B"
PORT = 18355
PF = "ASTRAL_Q4_PF_LAST_STATE"
MERGE = "ASTRAL_Q4_MERGE_GREEDY_AHEAD"
WINDOW = 180 * 60
RESERVE = 15 * 60
FULL_MIN = 110 * 60
TARGET_MAX = WINDOW - RESERVE - FULL_MIN
PRODUCTION = {
    PROD / "bin/astral": "eca7f6b879f4974ab5bdd0d49b3094cad23887d6e29634693f513d3d4506d79b",
    PROD / "run.sh": "ff3eef3a25ede17098ba7d1efae0d50c3b4f37ad11b93604550108e8bc8c6b1a",
    PROD / "IDENTITY.json": "c834fad54dbbbb15c987847fd6a40a839d0ca5be265820ab4f3e8834913176aa",
    PROD / "codex_catalog.json": "af5835df6119140743322ff19c3f3c86dc362efa218386b23265fe3eb4e5be95",
    PROD / "draft_vocab_freq64k.txt": "c6eef9bf1c8b7a05bbe3fd9ebf3949d27901fc30bef7de3b15a7ebbd97025dbb",
    DRAFT / "config.json": "a4c2da2f9d899b8c67761200f10ec2bd51e571e10bd1734207c6fa411cdc1288",
    DRAFT / "model.safetensors": "d2f2892fc7d5f63ee0b3789d3a82c6aeb5335bf3ea768f186c9e97ea7fa19189",
}
FIXED = {
    **PRODUCTION,
    BINS["legacy"]: "80056233b4f7497c533e9b9286acac96783aa725c31ebcf77292d4351bb70d35",
    BINS["control"]: "f90a1539ad17a4807a8c6b562f836a07572069ae2f105f0f337d9807d43c0939",
    BINS["trials"]: "43c35b2471aa8047ff35f83485aa16310952bf97fc223c2ff905f8b01c4f3f60",
    FOURTH / "bin/q4_assets": "211bc52cffbd7fe7911f87d6b32e273c7b1293d38229a6588e176ee6f538925b",
    MODEL / "config.json": "a8ef46632c62dbc4a69372d806da844df0a7add1da899a8c9d4b973666f684e7",
    SOURCE: "3bfb519a0236476d184be997828a69e45b8d64049c7a238faea61fb583060abf",
    GUARD: "2c1800455b252fa00718cd418a938fb42b6e0133d21d2516364c230d1eeecf79",
    DRIVER: "d1bdd9b71a74847f0a9435ff2d21ca71e0d8214ed15144c172672209c91b6823",
    TOOLS / "check_experiment.py": "b831a20f6b80c2d54693c5b0cb4726903c60fa6556189e199ecd403d8c7dbc5b",
    TOOLS / "q4_round_coverage.py": "4d060eab35426c519acbfc94b5d04b1e39cf8d644d24ae3b8bf997592b9740a8",
    TOOLS / "tb_preflight.py": "3095211ce8bd4f71bbb88d9e4be81c8144e66bc22b45003c2e0099af2ca4dda5",
    TOOLS / "http_probes.py": "37d4564565cd71b3af05c97c67b6609ca2b1e7b5202b1bcc1b205beaf5e24aa4",
    TOOLS / "tb_replay.py": "d8e3d9af7ed755e7d3c5e57eb63477e1591afc123489bc91c61176f12b964484",
}


def verify(files):
    for path, expected in files.items():
        need(digest(path) == expected, "fingerprint mismatch " + path.name)


def environment(log, flag=None, *, cpu=False):
    need(flag in (None, PF, MERGE), "invalid treatment")
    env = {k: v for k, v in os.environ.items() if not k.startswith("ASTRAL_")}
    env.update(CUDA_MODULE_LOADING="EAGER", ASTRAL_Q4_EXPERTS_GGUF=str(IQ),
               ASTRAL_Q4_OVERLAY=str(OVERLAY), ASTRAL_Q4_DRAFT_VOCAB=str(PROD / "draft_vocab_freq64k.txt"),
               ASTRAL_CODEX_CATALOG=str(PROD / "codex_catalog.json"),
               ASTRAL_REQUEST_LOG=str(log), ASTRAL_REQUEST_LOG_ROUNDS="1")
    if flag:
        env[flag] = "1"
    if cpu:
        env.update(CUDA_VISIBLE_DEVICES="", NVIDIA_VISIBLE_DEVICES="void")
    return env


def command(binary):
    return [BINS[binary], "serve-qwen4", MODEL, "--draft", DRAFT, "--preset", PRESET,
            "--host", "127.0.0.1", "--port", str(PORT), "--name", NAME]


def previews():
    variants = {}
    for binary, flag in [("legacy", None), ("control", None), ("trials", None),
                         ("trials", PF), ("trials", MERGE)]:
        env = environment(HERE / "never-opened.jsonl", flag, cpu=True)
        raw = subprocess.check_output(command(binary) + ["--print-settings"], env=env, timeout=45)
        d = json.loads(raw)
        need(d["stage"] == "pre_device" and d["ctx"] == 206848 and d["tmax"] == 4096
             and d["preset"] == PRESET and d["draft"] and not d["looped"], "wrong service settings")
        settings = d["settings"]
        need(settings["ASTRAL_Q4_PF_NL0"] == "1" and settings["ASTRAL_Q4_MERGE"] == "8",
             "missing prerequisite")
        if flag is None:
            need(PF not in settings and MERGE not in settings, "unexpected optimization enabled")
            need(d == variants.get("legacy", d), "control settings changed")
        else:
            baseline = variants["trials"]
            need(settings == {**baseline["settings"], flag: "1"}, "not a single-variable trial")
            need(flag in d["startup"], "flag absent in startup")
        variants[flag or binary] = d
    actual = json.loads(subprocess.check_output(
        [FOURTH / "bin/q4_assets", MODEL, DRAFT, "--preset", PRESET],
        env=environment(HERE / "never-opened.jsonl", cpu=True), timeout=90))
    need(actual == json.loads((FOURTH / "logs/assets-final-real.log").read_text())
         and actual["plan"]["fingerprint"] == "fb932cbf9ed31136", "asset metadata changed")
    need(not (HERE / "never-opened.jsonl").exists(), "preview opened request log")
    return variants


def manifest():
    need(HERE == Q4 / "q4_fourth_20261228", "wrong experiment root")
    verify(FIXED)
    lengths = source_contract(SOURCE)
    files = [MODEL / f"model-{n:05}-of-00011.safetensors" for n in range(1, 12)]
    files += [IQ, OVERLAY / "model.safetensors"]
    stats = {}
    for path in files:
        s = path.stat()
        need(s.st_size > 0, "empty weight")
        stats[str(path.relative_to(MODEL_ROOT))] = [s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns]
    tokenizer = MODEL / "tokenizer-compat"
    metadata = [MODEL / "model.safetensors.index.json", OVERLAY / "MANIFEST.json",
                tokenizer / "tokenizer.json", tokenizer / "tokenizer_config.json",
                tokenizer / "chat_template.jinja"]
    scripts = ["lab_window.py", "trial.py", "gates.py", "plan.py"]
    return dict(schema=1, baseline="37de801", restore="52f00d6", limit_s=WINDOW, reserve_s=RESERVE,
                target_max_s=TARGET_MAX, replay_min_s=FULL_MIN, replay_treatment=PF,
                fixed={str(k.relative_to(HOME)): v for k, v in FIXED.items()},
                code={name: digest(HERE / name) for name in scripts},
                model_metadata={str(p.relative_to(MODEL_ROOT)): digest(p) for p in metadata},
                weight_file_stats=stats, settings=previews(), requests_per_block=len(lengths),
                max_tokens_per_block=sum(lengths), python=list(sys.version_info[:3]))


def check(pin):
    need(digest(PLAN) == pin, "wrong plan pin")
    frozen = json.loads(PLAN.read_text())
    need(frozen == manifest(), "window inputs changed since freeze")
    return frozen


def freeze():
    write(PLAN, manifest())
    print("plan sha256", digest(PLAN), flush=True)
