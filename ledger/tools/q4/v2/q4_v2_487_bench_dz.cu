// v3.0.487 V2 stage 1: HC dz projection microbenchmark (no model). astral_gemv_bf16_mma (32 warps, 17 blocks) against
// astral_gemv_bf16_mma_sk at 2 / 4 / 8 / 16 blocks per 16 rows: bit-exact check and timing on 260 x 8192 and 256 x 8192 bf16,
// 1 to 8 tokens. Weights rotate over enough copies to exceed L2 (each launch reads DRAM); CUDA graph of L launches, median of 7.
// Build: nvcc -O3 -std=c++17 -lineinfo -gencode arch=compute_89,code=sm_89 -I <fork cu dir> q4_v2_487_bench_dz.cu
#include "gemv.cu"
#include <cstdio>
#include <cstdlib>
#include <vector>
#include <algorithm>
#define CK(x) do { cudaError_t e_ = (x); if (e_ != cudaSuccess) { fprintf(stderr, "%s:%d %s: %s\n", __FILE__, __LINE__, #x, cudaGetErrorString(e_)); exit(1); } } while (0)
__global__ void fill_rand(unsigned short* p, size_t n, unsigned seed) {
    for (size_t i = blockIdx.x * (size_t)blockDim.x + threadIdx.x; i < n; i += (size_t)gridDim.x * blockDim.x) {
        unsigned h = (unsigned)i * 2654435761u ^ seed; h ^= h >> 13; h *= 0x5bd1e995u; h ^= h >> 15;
        const float v = ((h & 0xffffu) / 65536.0f - 0.5f) * 0.25f;
        p[i] = (unsigned short)(__float_as_uint(v) >> 16);
    }
}
__global__ void fill_x(float* p, size_t n) { for (size_t i = blockIdx.x * (size_t)blockDim.x + threadIdx.x; i < n; i += (size_t)gridDim.x * blockDim.x) p[i] = sinf(0.37f * i) ; }
int main() {
    const unsigned K = 8192, COPIES = 24;
    const unsigned Ns[2] = {260, 256};
    float* x; CK(cudaMalloc(&x, 8ull * K * 4)); fill_x<<<64, 256>>>(x, 8ull * K);
    float *yr, *yv, *part; unsigned* cnt;
    CK(cudaMalloc(&yr, 8ull * 512 * 4)); CK(cudaMalloc(&yv, 8ull * 512 * 4));
    CK(cudaMalloc(&part, 32ull * 32 * 128 * 4)); CK(cudaMalloc(&cnt, 32 * 4)); CK(cudaMemset(cnt, 0, 32 * 4));
    cudaStream_t st; CK(cudaStreamCreate(&st)); cudaEvent_t e0, e1; CK(cudaEventCreate(&e0)); CK(cudaEventCreate(&e1));
    for (unsigned N : Ns) {
        const size_t mb = (size_t)N * K * 2;
        unsigned short* w; CK(cudaMalloc(&w, mb * COPIES)); fill_rand<<<256, 256>>>(w, (size_t)N * K * COPIES, 7u + N); CK(cudaDeviceSynchronize());
        const unsigned nb = (N + 15) / 16;
        for (unsigned T = 1; T <= 8; ++T) {
            CK(cudaMemset(yr, 0xff, 8ull * 512 * 4));
            astral_gemv_bf16_mma<<<nb, 1024, 0, st>>>((const u8*)w, x, yr, N, K, K, T, nullptr);
            CK(cudaStreamSynchronize(st)); CK(cudaGetLastError());
            std::vector<unsigned> hr(T * N), hv(T * N);
            CK(cudaMemcpy(hr.data(), yr, 4ull * T * N, cudaMemcpyDeviceToHost));
            for (int vi = -1; vi < 4; ++vi) {
                const unsigned split = vi < 0 ? 1 : (2u << vi);   // 1 = reference; 2 4 8 16
                const unsigned thr = 1024 / split;
                auto launch = [&](unsigned c, float* y) {
                    const u8* q = (const u8*)(w + (size_t)c * N * K);
                    if (split == 1) astral_gemv_bf16_mma<<<nb, 1024, 0, st>>>(q, x, y, N, K, K, T, nullptr);
                    else astral_gemv_bf16_mma_sk<<<dim3(nb, split), thr, 0, st>>>(q, x, y, N, K, K, T, nullptr, part, cnt);
                };
                size_t bad = 0;
                for (int rep = 0; rep < 2; ++rep) {
                    CK(cudaMemset(yv, 0xff, 8ull * 512 * 4));
                    launch(0, yv); CK(cudaStreamSynchronize(st)); CK(cudaGetLastError());
                    CK(cudaMemcpy(hv.data(), yv, 4ull * T * N, cudaMemcpyDeviceToHost));
                    for (size_t i = 0; i < hr.size(); ++i) bad += hr[i] != hv[i];
                }
                cudaGraph_t gr; cudaGraphExec_t ge; const unsigned L = 240;
                CK(cudaStreamBeginCapture(st, cudaStreamCaptureModeGlobal));
                for (unsigned i = 0; i < L; ++i) launch(i % COPIES, yv);
                CK(cudaStreamEndCapture(st, &gr)); CK(cudaGraphInstantiate(&ge, gr, 0));
                std::vector<float> ts;
                for (int r = 0; r < 9; ++r) { CK(cudaEventRecord(e0, st)); CK(cudaGraphLaunch(ge, st)); CK(cudaEventRecord(e1, st)); CK(cudaEventSynchronize(e1)); float ms; CK(cudaEventElapsedTime(&ms, e0, e1)); if (r >= 2) ts.push_back(ms); }
                std::sort(ts.begin(), ts.end()); const double us = ts[ts.size() / 2] * 1e3 / L;
                printf("dz N %3u K %u T %u  %-6s split %2u grid %3u  %7.2f us  %6.1f GB/s  mismatch %zu/%zu\n", N, K, T, split == 1 ? "ref" : "sk", split, nb * split, us, mb / us / 1e3, bad, 2 * hr.size());
                CK(cudaGraphExecDestroy(ge)); CK(cudaGraphDestroy(gr));
            }
            fflush(stdout);
        }
        CK(cudaFree(w));
    }
    return 0;
}
