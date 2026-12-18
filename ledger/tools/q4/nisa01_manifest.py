#!/usr/bin/env python3
"""LQ-F03 / NISA-01 artifact manifest (zero GPU, v3.0.200): binary -> embedded fatbins -> cubins per SM -> kernel symbols,
with each symbol's resource usage, so a result names the machine code it ran.

Inputs: the astral binary, its cargo build dir (target/<profile>/build: astral-kernels-src/<hash>/out holds one fatbin per
cu/*.cu and fatbins.rs, the include_bytes! table with BUILT_ARCHS and NVCC_VERSION), the fork source tree (the symbols the
launchers request: string literals "astral_..." in crates/kernels/src/<file>.rs, looked up in the module(s) that file
names in reg.function("<module>", ...) or through a const), and cuobjdump. Names built with format! are not seen.
Gates:
  embedded   one out dir whose every fatbin occurs exactly once in the binary (byte search); its BUILT_ARCHS has ARCH;
  cubins     every module has an sm_ARCH cubin (cuobjdump -lelf);
  resources  every "Function" of the sm_ARCH code has a parsed resource row (REG, STACK, SHARED, LOCAL, CONSTANT[0]);
  symbols    every symbol requested by the launchers of FILES (the Qwen4 session's: gemv, qwen, qwen4 ops) exists in the
             sm_ARCH code of its module.
Report only: symbols with LOCAL (spill) or STACK > 0, the largest SHARED and REG, symbols no launcher requests.
Which symbols a Qwen4 request actually launches needs a GPU trace (nsys), recorded separately.
usage: nisa01_manifest.py BINARY BUILD_DIR SRC_ROOT --cuobjdump PATH [--arch 89] [--out FILE]; prints json, then PASS / FAIL.
"""
import glob, hashlib, json, os, re, subprocess, sys

FILES = ("ops.rs", "qwen.rs", "qwen4.rs")
TABLE = re.compile(r'\(\s*"([A-Za-z0-9_]+)"\s*,\s*include_bytes!\("([^"]+)"\)')
ARCHS = re.compile(r'BUILT_ARCHS:[^=]*=\s*&\[([^\]]*)\]')
NVCC = re.compile(r'NVCC_VERSION:[^=]*=\s*"([^"]*)"')
LELF = re.compile(r"ELF file\s+\d+:\s*(\S+)")
RES = re.compile(r"([A-Z]+(?:\[\d+\])?):(\d+)")
LIT = re.compile(r'"(astral_[A-Za-z0-9_]+)"')
MOD = re.compile(r'function\(\s*"([A-Za-z0-9_]+)"')
MOD_CONST = re.compile(r'function\(\s*([A-Z][A-Z0-9_]*)\s*,')
CONST = re.compile(r'const\s+([A-Z][A-Z0-9_]*)\s*:\s*&(?:\'static\s+)?str\s*=\s*"([A-Za-z0-9_]+)"')


def sha(b):
    return hashlib.sha256(b).hexdigest()


def parse_table(path):
    with open(path) as f:
        src = f.read()
    m, v = ARCHS.search(src), NVCC.search(src)
    archs = [a.strip().strip('"') for a in m.group(1).split(",") if a.strip()] if m else []
    return TABLE.findall(src), archs, v.group(1) if v else None


def res_usage(text):
    """{arch: {function: {REG: .., ...}}} and the number of Function lines seen per arch."""
    out, seen, arch, fn = {}, {}, None, None
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("arch = "):
            arch = s.split("=", 1)[1].strip()
            out.setdefault(arch, {})
            seen.setdefault(arch, 0)
            fn = None
        elif s.startswith("Function ") and s.endswith(":") and arch:
            fn = s[len("Function "):-1]
            seen[arch] += 1
        elif fn and arch and s.startswith("REG:"):
            out[arch][fn] = {k: int(x) for k, x in RES.findall(s)}
            fn = None
    return out, seen


def requested(src_root):
    """{file: (modules named in the file, symbols requested)}."""
    out = {}
    for name in FILES:
        p = os.path.join(src_root, "crates", "kernels", "src", name)
        with open(p) as f:
            src = f.read()
        consts = dict(CONST.findall(src))
        mods = set(MOD.findall(src)) | {consts[c] for c in MOD_CONST.findall(src) if c in consts}
        out[name] = (sorted(mods), sorted(set(LIT.findall(src))))
    return out


def run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=300)


def manifest(binary, build_dir, src_root, cuobjdump, arch="89"):
    res = {"binary": binary, "arch": "sm_" + arch, "errors": []}
    with open(binary, "rb") as f:
        blob = f.read()
    res["binary_sha256"] = sha(blob)
    cands = []
    for tbl in sorted(glob.glob(os.path.join(build_dir, "astral-kernels-src", "*", "out", "fatbins.rs"))):
        mods, archs, nvcc = parse_table(tbl)
        found = {}
        for name, path in mods:
            try:
                with open(path, "rb") as f:
                    b = f.read()
            except OSError:
                found = None
                break
            found[name] = (path, b, blob.count(b))
        if found and all(c == 1 for _, _, c in found.values()):
            cands.append((tbl, archs, nvcc, found))
    res["candidates_embedded"] = [c[0] for c in cands]
    if not cands:
        res["errors"].append("no build out dir whose fatbins all occur exactly once in the binary")
        res["verdict"] = "FAIL"
        return res
    shas = {tuple(sorted((n, sha(b)) for n, (_, b, _) in c[3].items())) for c in cands}
    if len(shas) > 1:
        res["errors"].append("several out dirs match with different fatbins")
    tbl, archs, nvcc, found = cands[0]
    res.update(out_dir=os.path.dirname(tbl), built_archs=archs, nvcc=nvcc)
    if arch not in archs:
        res["errors"].append("BUILT_ARCHS %r lacks %s" % (archs, arch))
    target = "sm_" + arch
    res["modules"] = {}
    funcs = {}
    for name, (path, b, _) in sorted(found.items()):
        lelf = run([cuobjdump, "-lelf", path])
        cubins = LELF.findall(lelf.stdout)
        ru = run([cuobjdump, "-res-usage", path])
        usage, seen = res_usage(ru.stdout)
        mod = {"fatbin_sha256": sha(b), "bytes": len(b), "offset": blob.find(b), "cubins": cubins,
               "functions": usage.get(target, {}), "function_lines": seen.get(target, 0)}
        if lelf.returncode or ru.returncode:
            res["errors"].append("%s: cuobjdump rc %d / %d" % (name, lelf.returncode, ru.returncode))
        if not any(c.endswith("." + target + ".cubin") for c in cubins):
            res["errors"].append("%s: no %s cubin (%r)" % (name, target, cubins))
        if mod["function_lines"] != len(mod["functions"]) or not mod["functions"]:
            res["errors"].append("%s: %d Function lines, %d resource rows" % (name, mod["function_lines"], len(mod["functions"])))
        funcs[name] = mod["functions"]
        res["modules"][name] = mod
    res["requested"] = {}
    used = set()
    for fname, (mods, syms) in requested(src_root).items():
        missing = []
        for s in syms:
            hit = [m for m in (mods or funcs) if s in funcs.get(m, {})]
            used.update((m, s) for m in hit)
            if not hit:
                missing.append(s)
        res["requested"][fname] = {"modules": mods, "symbols": len(syms), "missing": missing}
        if missing:
            res["errors"].append("%s requests symbols absent from %s: %s" % (fname, target, missing))
    allf = [(m, f, r) for m, fs in funcs.items() for f, r in fs.items()]
    res["report"] = {
        "functions": len(allf),
        "spill_or_stack": sorted("%s.%s LOCAL %d STACK %d" % (m, f, r.get("LOCAL", 0), r.get("STACK", 0)) for m, f, r in allf if r.get("LOCAL", 0) or r.get("STACK", 0)),
        "max_shared": max(((r.get("SHARED", 0), "%s.%s" % (m, f)) for m, f, r in allf), default=None),
        "max_reg": max(((r.get("REG", 0), "%s.%s" % (m, f)) for m, f, r in allf), default=None),
        "not_requested_by_q4_files": sorted("%s.%s" % (m, f) for m, f, _ in allf if m in {x for v in res["requested"].values() for x in v["modules"]} and (m, f) not in used),
    }
    res["verdict"] = "PASS" if not res["errors"] else "FAIL"
    return res


def main():
    args = sys.argv[1:]
    opt = {"--arch": "89"}
    for k in ("--cuobjdump", "--arch", "--out"):
        if k in args:
            i = args.index(k)
            opt[k] = args[i + 1]
            del args[i:i + 2]
    res = manifest(args[0], args[1], args[2], opt["--cuobjdump"], opt["--arch"])
    text = json.dumps(res, indent=1, sort_keys=True)
    if opt.get("--out"):
        tmp = opt["--out"] + ".tmp"
        with open(tmp, "w") as f:
            f.write(text + "\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, opt["--out"])
    print(text)
    print(res["verdict"])
    return 0 if res["verdict"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
