// v3.0.492 PERF-6: what the per-round host-to-device uploads cost, as wall time of (uploads, one kernel that reads them, sync)
// minus the same without uploads. Arms: a = today (pageable cuMemcpyHtoD + legacy stream sync each); r = a with only row 0 of
// xin; p = pinned staging + cuMemcpyHtoDAsync on the stream; h = pageable cuMemcpyHtoDAsync on the stream (staged by the driver).
#include <cuda.h>
#include <cuda_runtime.h>
#include <algorithm>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <random>
#include <vector>
#define CK(x) do { auto e_ = (x); if (e_ != 0) { fprintf(stderr, "%s:%d %s -> %d\n", __FILE__, __LINE__, #x, (int)e_); exit(1); } } while (0)
__global__ void work(const unsigned* in, unsigned n, unsigned* out, int iters) {
    unsigned s = in[(blockIdx.x * 256u + threadIdx.x) % n];
    for (int i = 0; i < iters; i++) s = s * 1664525u + 1013904223u + (s >> 13);
    if (s == 12345u) out[threadIdx.x] = s;
}
// Checks what the kernel saw: the sum of all words of a buffer.
__global__ void sum(const unsigned* in, unsigned n, unsigned long long* out) {
    unsigned long long t = 0;
    if (threadIdx.x == 0) { for (unsigned i = 0; i < n; i++) t += in[i]; *out = t; }
}
struct Up { CUdeviceptr dev; char* page; char* pin; size_t bytes, small; };
static double now() { return std::chrono::duration<double, std::micro>(std::chrono::steady_clock::now().time_since_epoch()).count(); }
int main(int argc, char** argv) {
    int ple = argc > 1 ? atoi(argv[1]) : 10240, reps = argc > 2 ? atoi(argv[2]) : 4000;
    cudaStream_t cs;
    CK(cudaStreamCreateWithFlags(&cs, cudaStreamNonBlocking));
    CUstream st = (CUstream)cs;
    unsigned* out; CK(cudaMalloc(&out, 4096));
    auto mk = [&](size_t b, size_t small) {
        Up u{}; u.bytes = b; u.small = small;
        CK(cuMemAlloc(&u.dev, (b + 255) / 256 * 256)); CK(cuMemsetD8(u.dev, 0, (b + 255) / 256 * 256));
        u.page = (char*)malloc(b); void* p; CK(cuMemAllocHost(&p, b)); u.pin = (char*)p;
        for (size_t i = 0; i < b; i++) u.page[i] = (char)(i * 7 + 1);
        return u;
    };
    const size_t K = 1024;
    struct Group { const char* name; std::vector<Up> u; };
    std::vector<Group> gs;
    gs.push_back({"propose", {mk(64 * K, 8 * K), mk(4, 4), mk(32, 32)}});
    for (int t : {2, 5, 8}) {
        static char nm[3][16]; int i = t == 2 ? 0 : t == 5 ? 1 : 2; snprintf(nm[i], 16, "upload_t%d", t);
        gs.push_back({nm[i], {mk(t * 4096, t * 4096), mk((size_t)t * ple, (size_t)t * ple), mk(4, 4)}});
    }
    gs.push_back({"ingest", {mk(4, 4)}});
    const char* arms = "narph";
    auto once = [&](Group& g, char arm, int iters) {
        double t0 = now();
        for (Up& u : g.u) {
            size_t b = arm == 'r' ? u.small : u.bytes;
            if (arm == 'a' || arm == 'r') { CK(cuMemcpyHtoD(u.dev, u.page, b)); CK(cuStreamSynchronize(nullptr)); }
            else if (arm == 'p') { memcpy(u.pin, u.page, b); CK(cuMemcpyHtoDAsync(u.dev, u.pin, b, st)); }
            else if (arm == 'h') { CK(cuMemcpyHtoDAsync(u.dev, u.page, b, st)); }
        }
        work<<<128, 256, 0, cs>>>((const unsigned*)g.u[0].dev, (unsigned)(g.u[0].bytes / 4), out, iters);
        CK(cuStreamSynchronize(st));
        return now() - t0;
    };
    // Warm clocks; find iterations for a kernel of about 150 us.
    int iters = 1000; double w0 = now(); while (now() - w0 < 2e6) once(gs[0], 'n', 20000);
    double t1 = once(gs[0], 'n', 20000); for (int i = 0; i < 20; i++) t1 = std::min(t1, once(gs[0], 'n', 20000));
    iters = std::max(100, (int)(20000 * 150.0 / t1));
    // Correctness of every arm: the kernel after the uploads must see the bytes just written (new bytes each time).
    long bad = 0; unsigned long long* res; CK(cudaMalloc(&res, 8));
    for (int r = 0; r < 2000; r++) for (char arm : {'a', 'p', 'h'}) {
        Up& u = gs[0].u[0]; unsigned* w = (unsigned*)u.page; unsigned long long want = 0;
        for (size_t i = 0; i < u.bytes / 4; i++) { w[i] = (unsigned)(i * 2654435761u + r * 31 + arm); want += w[i]; }
        if (arm == 'a') { CK(cuMemcpyHtoD(u.dev, u.page, u.bytes)); CK(cuStreamSynchronize(nullptr)); }
        else if (arm == 'p') { memcpy(u.pin, u.page, u.bytes); CK(cuMemcpyHtoDAsync(u.dev, u.pin, u.bytes, st)); }
        else { CK(cuMemcpyHtoDAsync(u.dev, u.page, u.bytes, st)); memset(u.page, 0xA5, u.bytes); }
        if (r % 20 == 0) {
            sum<<<1, 1, 0, cs>>>((const unsigned*)u.dev, (unsigned)(u.bytes / 4), res); CK(cuStreamSynchronize(st));
            unsigned long long got; CK(cuMemcpyDtoH(&got, (CUdeviceptr)res, 8)); bad += got != want;
        } else CK(cuStreamSynchronize(st));
    }
    printf("ple %d reps %d iters %d contents_wrong %ld\n", ple, reps, iters, bad);
    std::mt19937 rng(7);
    for (Group& g : gs) {
        std::vector<std::vector<double>> t(5);
        std::vector<int> ord = {0, 1, 2, 3, 4};
        for (int r = 0; r < reps; r++) {
            std::shuffle(ord.begin(), ord.end(), rng);
            for (int a : ord) t[a].push_back(once(g, arms[a], iters));
        }
        printf("%-10s", g.name);
        double base = 0;
        for (int a = 0; a < 5; a++) {
            auto& v = t[a]; std::sort(v.begin(), v.end());
            double med = v[v.size() / 2]; if (a == 0) base = med;
            printf("  %c med %.1f (+%.1f) p90 %.1f", arms[a], med, med - base, v[v.size() * 9 / 10]);
        }
        printf("\n");
    }
}
