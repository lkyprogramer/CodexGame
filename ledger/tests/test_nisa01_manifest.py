"""nisa01_manifest (tools/q4/nisa01_manifest.py): a binary whose fatbins are embedded, with sm_89 cubins and every requested
symbol present, passes; a fatbin not in the binary, a missing sm_89 cubin, BUILT_ARCHS without 89, a requested symbol
absent, and a Function line without a resource row each fail (a stub stands in for cuobjdump)."""
import json, os, stat, sys, tempfile, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "q4"))
import nisa01_hits as nh  # noqa: E402
import nisa01_manifest as nm  # noqa: E402

STUB = '''#!/usr/bin/env python3
import json, os, sys
spec = json.load(open(os.environ["STUB_SPEC"]))
mode, path = sys.argv[1], sys.argv[2]
m = spec[os.path.basename(path).split(".")[0]]
if mode == "-lelf":
    for i, a in enumerate(m["archs"], 1):
        print("ELF file    %d: %s.%s.cubin" % (i, m["name"], a))
else:
    for a in m["archs"]:
        print("\\nFatbin elf code:\\n================\\narch = %s\\ncode version = [1,7]\\n\\nResource usage:\\n Common:\\n  GLOBAL:0" % a)
        for f in m["funcs"]:
            print(" Function %s:" % f)
            if f not in m.get("norow", []):
                print("  REG:32 STACK:0 SHARED:%d LOCAL:0 CONSTANT[0]:400 TEXTURE:0 SURFACE:0 SAMPLER:0" % m.get("shared", 0))
'''


class Manifest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        self.out = t / "build" / "astral-kernels-src" / "abc" / "out"
        self.out.mkdir(parents=True)
        self.src = t / "src"
        (self.src / "crates" / "kernels" / "src").mkdir(parents=True)
        self.stub = t / "cuobjdump"
        self.stub.write_text(STUB)
        self.stub.chmod(self.stub.stat().st_mode | stat.S_IEXEC)
        self.spec = t / "spec.json"
        os.environ["STUB_SPEC"] = str(self.spec)
        self.bin = t / "astral"

    def tearDown(self):
        self.tmp.cleanup()
        os.environ.pop("STUB_SPEC", None)

    def make(self, archs=("89",), embed=("gemv", "qwen", "qwen4", "p0_basic"), cubin="sm_89", missing_sym=False, norow=False):
        mods = {"gemv": ["astral_gemv_f32", "astral_gemv_bf16"], "qwen": ["astral_qw_conv"], "qwen4": ["astral_q4_router", "astral_q4_swiglu"],
                "p0_basic": ["astral_rmsnorm_f32"]}
        lines, spec, blob = [], {}, b"\x7fELF head"
        for name, funcs in mods.items():
            data = ("FATBIN-%s-" % name).encode() * 7
            (self.out / (name + ".fatbin")).write_bytes(data)
            lines.append('    ("%s", include_bytes!("%s") as &[u8]),' % (name, self.out / (name + ".fatbin")))
            spec[name] = {"name": name, "archs": [cubin if name == "qwen4" else "sm_89"], "funcs": funcs, "norow": funcs[:1] if norow and name == "qwen" else []}
            if name in embed:
                blob += b"pad" + data
        (self.out / "fatbins.rs").write_text("pub static FATBINS: &[(&str, &[u8])] = &[\n%s\n];\npub const BUILT_ARCHS: &[&str] = &[%s];\npub const NVCC_VERSION: &str = \"Cuda compilation tools, release 12.8, V12.8.93\";\n"
                                             % ("\n".join(lines), ", ".join('"%s"' % a for a in archs)))
        self.spec.write_text(json.dumps(spec))
        self.bin.write_bytes(blob + b"tail")
        k = self.src / "crates" / "kernels" / "src"
        (k / "ops.rs").write_text('const BASIC: &str = "p0_basic";\nfn a(reg: &R) { reg.function(BASIC, "astral_rmsnorm_f32"); let f = |n: &str| reg.function("gemv", n); f("astral_gemv_f32"); }\n')
        (k / "qwen.rs").write_text('fn a(reg: &R) { let f = |n: &str| reg.function("qwen", n); f("astral_qw_conv"); }\n')
        (k / "qwen4.rs").write_text('fn a(reg: &R) { let f = |n: &str| reg.function("qwen4", n); f("astral_q4_router"); f("%s"); }\n' % ("astral_q4_gone" if missing_sym else "astral_q4_swiglu"))

    def run_it(self):
        return nm.manifest(str(self.bin), str(self.out.parent.parent.parent), str(self.src), str(self.stub))

    def test_legal(self):
        self.make()
        r = self.run_it()
        self.assertEqual(r["verdict"], "PASS", r["errors"])
        self.assertEqual(r["requested"]["ops.rs"]["modules"], ["gemv", "p0_basic"])
        self.assertEqual(r["report"]["not_requested_by_q4_files"], ["gemv.astral_gemv_bf16"])

    def test_each_break_fails(self):
        for kw, word in (({"embed": ("gemv", "qwen", "qwen4")}, "exactly once"), ({"cubin": "sm_80"}, "no sm_89 cubin"),
                         ({"archs": ("80",)}, "BUILT_ARCHS"), ({"missing_sym": True}, "absent"), ({"norow": True}, "resource rows")):
            self.tearDown(); self.setUp()
            self.make(**kw)
            r = self.run_it()
            self.assertEqual(r["verdict"], "FAIL", kw)
            self.assertTrue(any(word in e for e in r["errors"]), (kw, r["errors"]))


class Hits(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        self.bin, self.man, self.csv = t / "astral", t / "manifest.json", t / "kern_cuda_gpu_kern_sum.csv"
        self.bin.write_bytes(b"binary")

    def tearDown(self):
        self.tmp.cleanup()

    def make(self, names, verdict="PASS", other_binary=False):
        m = {"verdict": verdict, "binary_sha256": nh.sha_file(str(self.bin)) if not other_binary else "0" * 64,
             "modules": {"qwen4": {"functions": {"astral_q4_router": {}, "astral_q4_swiglu": {}}}, "gemv": {"functions": {"astral_gemv_f32": {}}}}}
        self.man.write_text(json.dumps(m))
        rows = ['"Time (%)","Total Time (ns)","Instances","Avg (ns)","Name"'] + ['"50.0","%d","%d","10.0","%s"' % (100 * (i + 1), 3, n) for i, n in enumerate(names)]
        self.csv.write_text("\n".join(rows) + "\n")
        return nh.check(str(self.man), str(self.csv), str(self.bin))

    def test_hits(self):
        r = self.make(["astral_q4_router", "astral_gemv_f32"])
        self.assertEqual(r["verdict"], "PASS", r["errors"])
        self.assertEqual(r["by_module"]["qwen4"]["instances"], 3)
        self.assertEqual(r["q4_module_symbols_not_hit"], ["qwen4.astral_q4_swiglu"])
        for kw, names in (({}, ["astral_q4_router", "void foreign_kernel<1>(float*)"]), ({}, []), ({"verdict": "FAIL"}, ["astral_q4_router"]),
                          ({"other_binary": True}, ["astral_q4_router"])):
            self.assertEqual(self.make(names, **kw)["verdict"], "FAIL", (kw, names))


if __name__ == "__main__":
    unittest.main()
