"""Q4-24 (v3.0.461): page-locked host chunks two ways, n chunks of 256 MiB each: host = cuMemAllocHost + zero fill (as the fork's
PinnedBuffer::zeroed), reg = anonymous mmap touched by the CPU, then cuMemHostRegister. Per way: time per chunk (touch / pin parts),
/proc/vmstat deltas (reclaim, compaction), page cache residency of the model's safetensors (fincore), and the latency other threads
see meanwhile: a CUDA thread (4 MiB host-to-device copy, 2 MiB cuMemAlloc + cuMemFree, synchronized) and an mmap thread (8 MiB
anonymous map, one page touched, unmapped). usage: python3 -I hp_pinlat.py <n> <safetensors dir>"""
import ctypes, glob, json, mmap, subprocess, sys, threading, time
cu = ctypes.CDLL("libcuda.so.1")
def ck(r, what):
    if r != 0:
        raise SystemExit(what + " failed: " + str(r))
n, md = int(sys.argv[1]), sys.argv[2]
SIZE = 256 << 20
VM = ("pgsteal_kswapd", "pgsteal_direct", "pgscan_kswapd", "pgscan_direct", "compact_stall", "compact_fail", "allocstall_normal", "allocstall_movable", "workingset_refault_file")
def vmstat():
    d = {}
    for l in open("/proc/vmstat"):
        k, v = l.split()
        if k in VM:
            d[k] = int(v)
    return d
def meminfo(k):
    for l in open("/proc/meminfo"):
        if l.startswith(k + ":"):
            return int(l.split()[1]) * 1024
def resident():
    out = subprocess.run(["fincore", "-b", "-n", "-o", "RES"] + sorted(glob.glob(md + "/*.safetensors")), capture_output=True, text=True).stdout
    return sum(int(x) for x in out.split())
ck(cu.cuInit(0), "cuInit")
dev = ctypes.c_int(); ck(cu.cuDeviceGet(ctypes.byref(dev), 0), "cuDeviceGet")
ctx = ctypes.c_void_p(); ck(cu.cuDevicePrimaryCtxRetain(ctypes.byref(ctx), dev), "cuDevicePrimaryCtxRetain")
ck(cu.cuCtxSetCurrent(ctx), "cuCtxSetCurrent")
for f, a in (("cuMemAllocHost_v2", [ctypes.POINTER(ctypes.c_void_p), ctypes.c_size_t]), ("cuMemFreeHost", [ctypes.c_void_p]),
             ("cuMemHostRegister_v2", [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_uint]), ("cuMemHostUnregister", [ctypes.c_void_p]),
             ("cuMemAlloc_v2", [ctypes.POINTER(ctypes.c_uint64), ctypes.c_size_t]), ("cuMemFree_v2", [ctypes.c_uint64]),
             ("cuMemcpyHtoD_v2", [ctypes.c_uint64, ctypes.c_void_p, ctypes.c_size_t])):
    getattr(cu, f).argtypes = a
small = ctypes.c_void_p(); ck(cu.cuMemAllocHost_v2(ctypes.byref(small), 4 << 20), "small pinned")
dbuf = ctypes.c_uint64(); ck(cu.cuMemAlloc_v2(ctypes.byref(dbuf), 4 << 20), "device buffer")
stop = threading.Event()
probes = {"cuda": [], "mmap": []}
def cuda_probe():
    cu.cuCtxSetCurrent(ctx)
    while not stop.is_set():
        t = time.perf_counter()
        cu.cuMemcpyHtoD_v2(dbuf, small, 4 << 20)
        p = ctypes.c_uint64(); cu.cuMemAlloc_v2(ctypes.byref(p), 2 << 20); cu.cuMemFree_v2(p)
        cu.cuCtxSynchronize()
        probes["cuda"].append((t, time.perf_counter() - t))
        time.sleep(0.002)
def mmap_probe():
    while not stop.is_set():
        t = time.perf_counter()
        m = mmap.mmap(-1, 8 << 20); m[0] = 1; m.close()
        probes["mmap"].append((t, time.perf_counter() - t))
        time.sleep(0.002)
def quiet(sec):
    t0 = time.perf_counter(); time.sleep(sec); return t0, time.perf_counter()
def worst(kind, a, b):
    v = [d for t, d in probes[kind] if t + d >= a and t <= b]
    return max(v) * 1e3 if v else None
ths = [threading.Thread(target=cuda_probe, daemon=True), threading.Thread(target=mmap_probe, daemon=True)]
for t in ths:
    t.start()
out = {"chunks": n, "chunk_mib": 256, "memfree_start": meminfo("MemFree")}
a, b = quiet(2.0)
out["baseline_ms"] = {"cuda": worst("cuda", a, b), "mmap": worst("mmap", a, b)}
for way in ("reg", "host"):
    if meminfo("MemFree") < (n * SIZE) + (6 << 30):
        out[way] = {"skipped": "MemFree %d too low" % meminfo("MemFree")}
        continue
    v0, r0, f0 = vmstat(), resident(), meminfo("MemFree")
    rows, keep = [], []
    for i in range(n):
        t0 = time.perf_counter()
        if way == "host":
            p = ctypes.c_void_p(); ck(cu.cuMemAllocHost_v2(ctypes.byref(p), SIZE), "cuMemAllocHost")
            t1 = time.perf_counter(); ctypes.memset(p, 0, SIZE); t2 = time.perf_counter()
            keep.append(("host", p)); pin, touch = t1 - t0, t2 - t1
        else:
            m = mmap.mmap(-1, SIZE, flags=mmap.MAP_PRIVATE | mmap.MAP_ANONYMOUS)
            addr = ctypes.addressof(ctypes.c_char.from_buffer(m))
            ctypes.memset(addr, 0, SIZE); t1 = time.perf_counter()
            ck(cu.cuMemHostRegister_v2(addr, SIZE, 0), "cuMemHostRegister"); t2 = time.perf_counter()
            keep.append(("reg", m, addr)); touch, pin = t1 - t0, t2 - t1
        t3 = time.perf_counter()
        rows.append({"pin_ms": pin * 1e3, "touch_ms": touch * 1e3, "cuda_worst_ms": worst("cuda", t0, t3), "mmap_worst_ms": worst("mmap", t0, t3)})
        time.sleep(0.3)
    v1, r1, f1 = vmstat(), resident(), meminfo("MemFree")
    def pct(k, p):
        s = sorted(x[k] for x in rows if x[k] is not None)
        return s[min(len(s) - 1, int(round(p / 100 * (len(s) - 1))))] if s else None
    out[way] = {"pin_ms_p50_max": [pct("pin_ms", 50), pct("pin_ms", 100)], "touch_ms_p50": pct("touch_ms", 50),
                "cuda_worst_ms_p50_max": [pct("cuda_worst_ms", 50), pct("cuda_worst_ms", 100)],
                "mmap_worst_ms_p50_max": [pct("mmap_worst_ms", 50), pct("mmap_worst_ms", 100)],
                "vmstat_delta": {k: v1[k] - v0[k] for k in v0}, "resident_gib": [r0 / 2**30, r1 / 2**30], "memfree_gib": [f0 / 2**30, f1 / 2**30], "rows": rows}
    t = time.perf_counter()
    for k in keep:
        if k[0] == "host":
            cu.cuMemFreeHost(k[1])
        else:
            cu.cuMemHostUnregister(k[2]); k[1].close()
    out[way]["free_ms_total"] = (time.perf_counter() - t) * 1e3
    time.sleep(2)
stop.set()
for t in ths:
    t.join()
print(json.dumps(out))
