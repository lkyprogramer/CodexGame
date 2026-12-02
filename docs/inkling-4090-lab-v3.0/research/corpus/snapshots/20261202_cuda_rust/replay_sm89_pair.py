"""Rebuild the upstream cp.async proof pair from a disposable cuda-rust source copy.

Usage: python3 replay_sm89_pair.py /path/to/cuda-rust /path/to/scratch
Requires the tagged Rust toolchain with rustc-dev, llvm-tools and the
x86_64-unknown-linux-gnu target, and the pinned lean/lake on PATH. CPU only.
"""

import importlib.util
from pathlib import Path
import subprocess
import sys


oxide = Path(sys.argv[1]).resolve() / "cuda-oxide"
scratch = Path(sys.argv[2]).resolve()
scratch.mkdir(parents=True, exist_ok=True)
proofs = oxide / "oxide-proofs-preview"
pair = proofs / "sync-bugs/pairs/cp-async-wait-group-leaves-consumed-tile-in-flight"
spec = importlib.util.spec_from_file_location("upstream", proofs / "check-sync-bugs.py")
upstream = importlib.util.module_from_spec(spec)
spec.loader.exec_module(upstream)
backend, _, _, env = upstream.build_compiler_and_device_deps(scratch)

host_target = "x86_64-unknown-linux-gnu"
mir_flags = ["-Zmir-enable-passes=-JumpThreading", "-Zalways-encode-mir", "-Csymbol-mangling-version=v0"]
device_target = scratch / "crossdeps"
subprocess.run(
    ["cargo", "build", "--locked", "--release", "-p", "cuda-device", "--target",
     host_target, "--target-dir", str(device_target)],
    cwd=oxide, env={**env, "RUSTC_BOOTSTRAP": "1", "RUSTFLAGS": " ".join(mir_flags)}, check=True,
)
deps = device_target / host_target / "release/deps"
host_deps = device_target / "release/deps"  # proc-macro dylibs execute on the build host
device, = deps.glob("libcuda_device-*.rlib")
for variant in ("fixed", "bad"):
    out = scratch / variant
    out.mkdir()  # use a new output directory so a rejected run cannot inherit old IR
    command = [
        "rustc", "--edition=2024", "--crate-type=lib", "--crate-name=inkling_cpu_probe",
        "--target", host_target, "-C", "opt-level=3", "-C", "panic=abort",
        "-Z", f"codegen-backend={backend}", *mir_flags, "-L", f"dependency={deps}",
        "-L", f"dependency={host_deps}",
        "--extern", f"cuda_device={device}", str(pair / f"{variant}.rs"), "--out-dir", str(out),
    ]
    result = subprocess.run(
        command, cwd=oxide, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        env={**env, "RUSTC_BOOTSTRAP": "1", "CUDA_OXIDE_TARGET": "sm_89",
             "CUDA_OXIDE_EMIT_NVVM_IR": "1", "CUDA_OXIDE_PTX_DIR": str(out),
             "CUDA_OXIDE_LEAN_DIR": str(proofs), "CUDA_OXIDE_REQUIRE_LEAN": "1",
             "CUDA_OXIDE_NO_LEAN_CACHE": "1", "CUDA_OXIDE_LEAN_EXPORT_ONLY": "0",
             "CUDA_OXIDE_LEAN_EXPORT_FILE": str(out / "captured.txt")},
    )
    (out / "build.log").write_text(result.stdout)
    print(f"{variant}: rustc exit={result.returncode}", flush=True)
    ir = out / "inkling_cpu_probe.ll"
    if variant == "fixed":
        valid = (result.returncode == 0 and "[lean-verifier] Verified kernel" in result.stdout
                 and ir.is_file() and "cp.async.wait_group" in ir.read_text()
                 and (out / "inkling_cpu_probe.target").read_text().splitlines()[0] == "sm_89")
    else:
        valid = (result.returncode != 0 and "lean proof check failed" in result.stdout
                 and "checkUniformBarriersWith" in result.stdout and not ir.exists())
    if not valid:
        sys.exit(f"Unexpected result; see {out / 'build.log'}")
