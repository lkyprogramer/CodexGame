// ktrace: minimal CUPTI activity tracer loaded through CUDA_INJECTION64_PATH (v3.0.475 deep dig).
// Records every kernel (eager and graph node) as "start end stream graphId graphNodeId gx gy gz bx by bz regs smem name" lines
// in $KTRACE_OUT, flushed every 200 ms. Timing only: no counters, no admin rights needed.
#include <cupti.h>
#include <cstdio>
#include <cstdlib>
#include <cstdint>
#include <mutex>

static FILE* out = nullptr;
static std::mutex mu;

static void CUPTIAPI requested(uint8_t** buf, size_t* size, size_t* maxRecords) {
    *size = 8 << 20;
    *buf = static_cast<uint8_t*>(aligned_alloc(8, *size));
    *maxRecords = 0;
}

static void CUPTIAPI completed(CUcontext, uint32_t, uint8_t* buf, size_t, size_t valid) {
    CUpti_Activity* rec = nullptr;
    std::lock_guard<std::mutex> g(mu);
    while (cuptiActivityGetNextRecord(buf, valid, &rec) == CUPTI_SUCCESS) {
        if (rec->kind == CUPTI_ACTIVITY_KIND_CONCURRENT_KERNEL || rec->kind == CUPTI_ACTIVITY_KIND_KERNEL) {
            auto* k = reinterpret_cast<CUpti_ActivityKernel9*>(rec);
            if (out) fprintf(out, "%llu %llu %u %u %llu %d %d %d %d %d %d %u %d %s\n", (unsigned long long)k->start, (unsigned long long)k->end,
                             k->streamId, k->graphId, (unsigned long long)k->graphNodeId, k->gridX, k->gridY, k->gridZ, k->blockX, k->blockY,
                             k->blockZ, (unsigned)k->registersPerThread, k->staticSharedMemory + k->dynamicSharedMemory, k->name ? k->name : "?");
        }
    }
    size_t dropped = 0;
    cuptiActivityGetNumDroppedRecords(nullptr, 0, &dropped);
    if (dropped && out) fprintf(out, "# dropped %zu\n", dropped);
    if (out) fflush(out);
    free(buf);
}

static void at_exit() {
    cuptiActivityFlushAll(1);
    std::lock_guard<std::mutex> g(mu);
    if (out) { fprintf(out, "# exit\n"); fclose(out); out = nullptr; }
}

extern "C" int InitializeInjection(void) {
    const char* path = getenv("KTRACE_OUT");
    out = fopen(path ? path : "ktrace.txt", "w");
    if (!out) return 0;
    fprintf(out, "# ktrace start\n");
    fflush(out);
    if (cuptiActivityRegisterCallbacks(requested, completed) != CUPTI_SUCCESS) { fprintf(out, "# register failed\n"); return 0; }
    if (cuptiActivityEnable(CUPTI_ACTIVITY_KIND_CONCURRENT_KERNEL) != CUPTI_SUCCESS) { fprintf(out, "# enable failed\n"); return 0; }
    cuptiActivityFlushPeriod(200);
    atexit(at_exit);
    return 1;
}
