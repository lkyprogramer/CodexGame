// v3.0.487 V2 stage 1: HC mix microbenchmark (no model). astral_q4_hc_mix_s4r256_tc against astral_q4_hc_mix_s4r256_tcp (up and
// n loaded before the SiLU table): bit-exact check (inputs and inject scales) and timing at H 2048, rank 256, 4 streams, 1 to 8
// tokens; for reference the per-token astral_q4_hc_mix_s4r256 that widths 1-2 take in production. up rotates over enough copies to
// exceed L2; n and dz stay put (written by the previous kernel in the model, so in L2). CUDA graph of L launches, median of 7.
// Build: nvcc -O3 -std=c++17 -lineinfo -gencode arch=compute_89,code=sm_89 -I <fork cu dir> q4_v2_487_bench_mix.cu
#include "qwen4.cu"
#include <cstdio>
#include <cstdlib>
#include <vector>
#include <algorithm>
#define CK(x) do { cudaError_t e_ = (x); if (e_ != cudaSuccess) { fprintf(stderr, "%s:%d %s: %s\n", __FILE__, __LINE__, #x, cudaGetErrorString(e_)); exit(1); } } while (0)
__global__ void fill_rand(unsigned short* p, size_t n, unsigned seed) {
    for (size_t i = blockIdx.x * (size_t)blockDim.x + threadIdx.x; i < n; i += (size_t)gridDim.x * blockDim.x) {
        unsigned h = (unsigned)i * 2654435761u ^ seed; h ^= h >> 13; h *= 0x5bd1e995u; h ^= h >> 15;
        p[i] = (unsigned short)(__float_as_uint(((h & 0xffffu) / 65536.0f - 0.5f) * 0.5f) >> 16);
    }
}
__global__ void fill_f(float* p, size_t n, float a) { for (size_t i = blockIdx.x * (size_t)blockDim.x + threadIdx.x; i < n; i += (size_t)gridDim.x * blockDim.x) p[i] = a * sinf(0.731f * i + 0.1f); }
int main() {
    const unsigned H = 2048, R = 256, S = 4, DS = 260, COPIES = 24;
    const size_t upn = (size_t)S * H * R, mb = upn * 2;
    unsigned short* up; CK(cudaMalloc(&up, mb * COPIES)); fill_rand<<<256, 256>>>(up, upn * COPIES, 11u);
    float *n, *dz, *ir, *iv, *jr, *jv;
    CK(cudaMalloc(&n, 8ull * S * H * 4)); CK(cudaMalloc(&dz, 8ull * DS * 4));
    fill_f<<<64, 256>>>(n, 8ull * S * H, 1.0f); fill_f<<<4, 256>>>(dz, 8ull * DS, 2.0f);
    CK(cudaMalloc(&ir, 8ull * H * 4)); CK(cudaMalloc(&iv, 8ull * H * 4)); CK(cudaMalloc(&jr, 64 * 4)); CK(cudaMalloc(&jv, 64 * 4));
    CK(cudaDeviceSynchronize());
    cudaStream_t st; CK(cudaStreamCreate(&st)); cudaEvent_t e0, e1; CK(cudaEventCreate(&e0)); CK(cudaEventCreate(&e1));
    for (unsigned T = 1; T <= 8; ++T) {
        CK(cudaMemset(ir, 0xff, 8ull * H * 4)); CK(cudaMemset(jr, 0xff, 64 * 4));
        astral_q4_hc_mix_s4r256_tc<<<H / 16, 256, 0, st>>>(n, dz, DS, up, R, ir, jr, S, H, T);
        CK(cudaStreamSynchronize(st)); CK(cudaGetLastError());
        std::vector<unsigned> hr(T * H), hv(T * H), gr_(T * S), gv(T * S);
        CK(cudaMemcpy(hr.data(), ir, 4ull * T * H, cudaMemcpyDeviceToHost)); CK(cudaMemcpy(gr_.data(), jr, 4ull * T * S, cudaMemcpyDeviceToHost));
        for (int v = 0; v < 3; ++v) {
            auto launch = [&](unsigned c) {
                const u16* u = up + (size_t)c * upn;
                if (v == 0) astral_q4_hc_mix_s4r256_tc<<<H / 16, 256, 0, st>>>(n, dz, DS, u, R, iv, jv, S, H, T);
                else if (v == 1) astral_q4_hc_mix_s4r256_tcp<<<H / 16, 256, 0, st>>>(n, dz, DS, u, R, iv, jv, S, H, T);
                else astral_q4_hc_mix_s4r256<<<dim3(H / 8, T), 256, 4 * R, st>>>(n, dz, DS, u, R, iv, jv, S, H);
            };
            size_t bad = 0;
            if (v < 2) {
                CK(cudaMemset(iv, 0xff, 8ull * H * 4)); CK(cudaMemset(jv, 0xff, 64 * 4));
                launch(0); CK(cudaStreamSynchronize(st)); CK(cudaGetLastError());
                CK(cudaMemcpy(hv.data(), iv, 4ull * T * H, cudaMemcpyDeviceToHost)); CK(cudaMemcpy(gv.data(), jv, 4ull * T * S, cudaMemcpyDeviceToHost));
                for (size_t i = 0; i < hr.size(); ++i) bad += hr[i] != hv[i];
                for (size_t i = 0; i < gr_.size(); ++i) bad += gr_[i] != gv[i];
            }
            cudaGraph_t gr; cudaGraphExec_t ge; const unsigned L = 240;
            CK(cudaStreamBeginCapture(st, cudaStreamCaptureModeGlobal));
            for (unsigned i = 0; i < L; ++i) launch(i % COPIES);
            CK(cudaStreamEndCapture(st, &gr)); CK(cudaGraphInstantiate(&ge, gr, 0));
            std::vector<float> ts;
            for (int r = 0; r < 9; ++r) { CK(cudaEventRecord(e0, st)); CK(cudaGraphLaunch(ge, st)); CK(cudaEventRecord(e1, st)); CK(cudaEventSynchronize(e1)); float ms; CK(cudaEventElapsedTime(&ms, e0, e1)); if (r >= 2) ts.push_back(ms); }
            std::sort(ts.begin(), ts.end()); const double us = ts[ts.size() / 2] * 1e3 / L;
            const char* nm = v == 0 ? "tc" : v == 1 ? "tcp" : "pertok";
            if (v < 2) printf("mix H %u T %u  %-6s  %7.2f us  %6.1f GB/s  mismatch %zu/%zu\n", H, T, nm, us, mb / us / 1e3, bad, hr.size() + gr_.size());
            else printf("mix H %u T %u  %-6s  %7.2f us  %6.1f GB/s  (reference, not compared)\n", H, T, nm, us, mb / us / 1e3);
            CK(cudaGraphExecDestroy(ge)); CK(cudaGraphDestroy(gr));
        }
        fflush(stdout);
    }
    return 0;
}
