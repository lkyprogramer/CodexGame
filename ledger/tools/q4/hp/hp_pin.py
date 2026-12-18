"""Q4-24 (v3.0.460): page-locked host memory as the host tier takes it: n chunks of 256 MiB from cuMemAllocHost, each zero-filled
(as PinnedBuffer::zeroed), timed; MemAvailable and RLIMIT_MEMLOCK before and after; then freed. usage: python3 -I hp_pin.py <n>"""
import ctypes, json, resource, sys, time
cu = ctypes.CDLL("libcuda.so.1")
def ck(r, what):
    if r != 0:
        raise SystemExit(what + " failed: " + str(r))
def avail():
    for l in open("/proc/meminfo"):
        if l.startswith("MemAvailable:"):
            return int(l.split()[1]) * 1024
ck(cu.cuInit(0), "cuInit")
dev = ctypes.c_int()
ck(cu.cuDeviceGet(ctypes.byref(dev), 0), "cuDeviceGet")
ctx = ctypes.c_void_p()
ck(cu.cuDevicePrimaryCtxRetain(ctypes.byref(ctx), dev), "cuDevicePrimaryCtxRetain")
ck(cu.cuCtxSetCurrent(ctx), "cuCtxSetCurrent")
cu.cuMemAllocHost_v2.argtypes = [ctypes.POINTER(ctypes.c_void_p), ctypes.c_size_t]
cu.cuMemFreeHost.argtypes = [ctypes.c_void_p]
n, size = int(sys.argv[1]), 256 << 20
out = {"chunks_asked": n, "chunk_mib": 256, "memlock_soft_hard": resource.getrlimit(resource.RLIMIT_MEMLOCK), "avail_before": avail()}
ptrs, times = [], []
for i in range(n):
    p = ctypes.c_void_p()
    t = time.perf_counter()
    r = cu.cuMemAllocHost_v2(ctypes.byref(p), size)
    if r != 0:
        out["failed_at"], out["rc"] = i, r
        break
    ctypes.memset(p, 0, size)
    times.append((time.perf_counter() - t) * 1e3)
    ptrs.append(p)
out["chunks"] = len(ptrs)
out["gib"] = len(ptrs) * size / 2**30
out["avail_after_alloc"] = avail()
st = sorted(times)
if st:
    out["alloc_ms"] = {"p50": st[len(st) // 2], "p95": st[int(len(st) * 0.95)], "max": st[-1], "first": times[0]}
t = time.perf_counter()
for p in ptrs:
    cu.cuMemFreeHost(p)
out["free_ms_total"] = (time.perf_counter() - t) * 1e3
out["avail_after_free"] = avail()
print(json.dumps(out))
