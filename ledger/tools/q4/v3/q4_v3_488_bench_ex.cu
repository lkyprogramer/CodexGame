// v3.0.488 V3: routed-expert IQ3 GEMV microbenchmark (no model). Production's choice (astral_gemv_iq3_*_dq / _dq3{a,b,c} as
// Gemv::launch_ids_dq picks them under ASTRAL_Q4_IQ_DQ3=1, IQ_DQ3X off) against every astral_gemv_iq3_*_dq4_* variant (blocks
// packed by distinct expert) on the gate_up (1024 x 2048, xdiv 8) and down (2048 x 512, xdiv 1) shapes of 256 experts, 1 to 8
// tokens (8 to 64 slots). Routing: 8 distinct experts a token; a later token's pick repeats one of the earlier tokens' experts
// with probability q(T), fitted to the measured distinct experts a layer (14.18 / 24.40 / 36.88 at 2 / 4 / 8 tokens, verify477);
// one copy of the 256 experts (production leaves about 1 GB free); a launch's fresh picks avoid the experts of the A launches
// before it, A set so those launches read >= 100 MB (more than the 72 MB L2) where 256 experts allow, so reads come from DRAM.
// Output bits checked against production's kernel on 8 launches; CUDA graph of 240 launches, median of 7.
// -DUNPACKED: instead of the dq4 variants, iq3_grouped_dq3 (production's unpacked grid, early exit for non-first slots) at
// more (L, R, P); -DNO_DQ4: production's kernels only.
// Build: nvcc -O3 -std=c++17 -lineinfo -gencode arch=compute_89,code=sm_89 -I <fork cu dir> q4_v3_488_bench_ex.cu
#include "gemv.cu"
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>
#include <algorithm>
#include <random>
#include <cmath>
#define CK(x) do { cudaError_t e_ = (x); if (e_ != cudaSuccess) { fprintf(stderr, "%s:%d %s: %s\n", __FILE__, __LINE__, #x, cudaGetErrorString(e_)); exit(1); } } while (0)
#define UNP(T, F, L_, R_, P_) extern "C" __global__ void __launch_bounds__(256, 4) u_##T##_l##L_##r##R_##p##P_(const u8* __restrict__ qs, const signed char* __restrict__ xq, const float* __restrict__ xd, float* __restrict__ y, unsigned N, unsigned K, u64 mat_qs, unsigned xdiv, const int* __restrict__ ids, const float* __restrict__ mat_scale, unsigned n_mats, unsigned slots) { iq3_grouped_dq3<F, L_, R_, P_>(qs, xq, xd, y, N, K, mat_qs, xdiv, ids, mat_scale, n_mats, slots); }
#define UNP2(L_, R_, P_) UNP(iq3_s, 9, L_, R_, P_) UNP(iq3_xxs, 8, L_, R_, P_)
#ifdef UNPACKED
UNP2(32, 4, 3) UNP2(32, 2, 4) UNP2(32, 4, 2) UNP2(32, 4, 4) UNP2(16, 2, 2) UNP2(16, 2, 3) UNP2(16, 4, 2) UNP2(16, 1, 2) UNP2(8, 2, 2) UNP2(8, 2, 3) UNP2(8, 4, 2) UNP2(8, 2, 4) UNP2(8, 4, 1) UNP2(8, 1, 3) UNP2(8, 1, 4)
#endif
typedef void (*KFn)(const u8*, const signed char*, const float*, float*, unsigned, unsigned, u64, unsigned, const int*, const float*, unsigned, unsigned);
struct Var { char name[40]; KFn fn; unsigned rows; };
__global__ void fill_w(u8* p, size_t nblocks, unsigned B, unsigned seed) {
    for (size_t b = blockIdx.x * (size_t)blockDim.x + threadIdx.x; b < nblocks; b += (size_t)gridDim.x * blockDim.x) {
        u8* q = p + b * B;
        unsigned h = (unsigned)b * 2654435761u ^ seed;
        for (unsigned i = 0; i < B; ++i) { h ^= h << 13; h ^= h >> 17; h ^= h << 5; q[i] = (u8)(h >> 11); }
        const unsigned short d = (unsigned short)(((5u + (h & 3u)) << 10) | ((h >> 3) & 0x3ffu));   // 2^-10 .. 2^-6
        q[0] = (u8)d; q[1] = (u8)(d >> 8);
    }
}
__global__ void fill_x(signed char* xq, float* xd, size_t nq, size_t nd) {
    for (size_t i = blockIdx.x * (size_t)blockDim.x + threadIdx.x; i < nq; i += (size_t)gridDim.x * blockDim.x) xq[i] = (signed char)((int)((i * 2654435761u) >> 13) % 255 - 127);
    for (size_t i = blockIdx.x * (size_t)blockDim.x + threadIdx.x; i < nd; i += (size_t)gridDim.x * blockDim.x) xd[i] = 0.001f + 0.009f * (float)((i * 40503u) & 1023u) / 1024.0f;
}
int main() {
    const unsigned E = 256, L = 240, NCHK = 8;
    const double qT[9] = {0, 0, 0.220, 0.260, 0.298, 0.340, 0.380, 0.420, 0.464};
    struct Shape { const char* name; unsigned N, K, xdiv; } shapes[2] = {{"gate_up", 1024, 2048, 8}, {"down", 2048, 512, 1}};
    const double dexp[9] = {0, 8, 14.18, 19.6, 24.40, 28.4, 31.9, 34.6, 36.88};
    std::vector<Var> v4;
#define ADDV(T, L_, R_, P_) v4.push_back(Var{"", (KFn)astral_gemv_##T##_dq4_l##L_##r##R_##p##P_, 8u * (32u / L_) * R_}); snprintf(v4.back().name, 40, "dq4_l%ur%up%u", L_, R_, P_);
#define ADDALL(T) ADDV(T,32,2,2) ADDV(T,32,2,3) ADDV(T,32,4,3) ADDV(T,32,2,4) ADDV(T,32,1,2) ADDV(T,32,4,2) ADDV(T,16,2,2) ADDV(T,16,2,3) ADDV(T,16,1,3) ADDV(T,16,1,2) ADDV(T,8,1,2) ADDV(T,8,2,2) ADDV(T,8,1,3) ADDV(T,8,2,1)
    std::vector<Var> s4, x4;
#if defined(UNPACKED)
#define ADDU(T, L_, R_, P_) v4.push_back(Var{"", (KFn)u_##T##_l##L_##r##R_##p##P_, 8u * (32u / L_) * R_}); snprintf(v4.back().name, 40, "dq3_l%ur%up%u", L_, R_, P_);
#define ADDUALL(T) ADDU(T,32,4,3) ADDU(T,32,2,4) ADDU(T,32,4,2) ADDU(T,32,4,4) ADDU(T,16,2,2) ADDU(T,16,2,3) ADDU(T,16,4,2) ADDU(T,16,1,2) ADDU(T,8,2,2) ADDU(T,8,2,3) ADDU(T,8,4,2) ADDU(T,8,2,4) ADDU(T,8,4,1) ADDU(T,8,1,3) ADDU(T,8,1,4)
    ADDUALL(iq3_s) s4 = v4; v4.clear(); ADDUALL(iq3_xxs) x4 = v4;
#elif !defined(NO_DQ4)
    ADDALL(iq3_s) s4 = v4; v4.clear(); ADDALL(iq3_xxs) x4 = v4;
#endif
    cudaStream_t st; CK(cudaStreamCreate(&st)); cudaEvent_t e0, e1; CK(cudaEventCreate(&e0)); CK(cudaEventCreate(&e1));
    signed char* xq; float* xd; float *yr, *yv; int* dids;
    CK(cudaMalloc(&xq, 64ull * 2048)); CK(cudaMalloc(&xd, 64ull * 64 * 4)); fill_x<<<64, 256>>>(xq, xd, 64ull * 2048, 64ull * 64);
    CK(cudaMalloc(&yr, 64ull * 2048 * 4)); CK(cudaMalloc(&yv, 64ull * 2048 * 4)); CK(cudaMalloc(&dids, (size_t)L * 64 * 4));
    for (int F = 9; F >= 8; --F) {
        const unsigned B = F == 9 ? 110 : 98;
        const char* tn = F == 9 ? "iq3_s" : "iq3_xxs";
        const std::vector<Var>& vs = F == 9 ? s4 : x4;
        const KFn dq = F == 9 ? (KFn)astral_gemv_iq3_s_dq : (KFn)astral_gemv_iq3_xxs_dq;
        const KFn d3[3] = {F == 9 ? (KFn)astral_gemv_iq3_s_dq3a : (KFn)astral_gemv_iq3_xxs_dq3a, F == 9 ? (KFn)astral_gemv_iq3_s_dq3b : (KFn)astral_gemv_iq3_xxs_dq3b, F == 9 ? (KFn)astral_gemv_iq3_s_dq3c : (KFn)astral_gemv_iq3_xxs_dq3c};
        for (const Shape& sh : shapes) {
            const u64 mq = (u64)sh.N * (sh.K / 256) * B;   // one expert
            u8* w; CK(cudaMalloc(&w, mq * E)); fill_w<<<1024, 256>>>(w, mq * E / B, B, 0x488u + F * 7 + sh.N); CK(cudaDeviceSynchronize());
            for (unsigned T = 1; T <= 8; ++T) {
                const unsigned slots = 8 * T;
                std::mt19937 rng(1000 * F + T + sh.N);
                std::vector<int> ids((size_t)L * slots);
                double dsum = 0;
                const unsigned A = std::max(1, std::min((int)ceil(100e6 / (dexp[T] * mq)), (int)((E - slots - 16) / dexp[T])));
                for (unsigned i = 0; i < L; ++i) {
                    std::vector<int> avoid;
                    for (unsigned a = 1; a <= A && a <= i; ++a) avoid.insert(avoid.end(), ids.begin() + (size_t)(i - a) * slots, ids.begin() + (size_t)(i - a + 1) * slots);
                    std::vector<int> uni;
                    for (unsigned t = 0; t < T; ++t) {
                        std::vector<int> own;
                        while (own.size() < 8) {
                            int e;
                            if (t > 0 && std::uniform_real_distribution<double>(0, 1)(rng) < qT[T]) e = uni[rng() % uni.size()];
                            else { do e = rng() % E; while (std::find(avoid.begin(), avoid.end(), e) != avoid.end()); }
                            if (std::find(own.begin(), own.end(), e) == own.end()) own.push_back(e);
                        }
                        for (unsigned j = 0; j < 8; ++j) { const int e = own[j]; ids[(size_t)i * slots + t * 8 + j] = e; if (std::find(uni.begin(), uni.end(), e) == uni.end()) uni.push_back(e); }
                    }
                    dsum += uni.size();
                }
                const double dmean = dsum / L;
                CK(cudaMemcpy(dids, ids.data(), ids.size() * 4, cudaMemcpyHostToDevice));
                // production's kernel for this shape and slot count
                KFn prod; unsigned prows; const char* pname;
                const bool gate = sh.K >= 1024;
                if (F == 8) { prod = dq; prows = 16; pname = "prod dq"; }
                else if (gate) { if (slots <= 8) { prod = dq; prows = 16; pname = "prod dq"; } else if (slots <= 32) { prod = d3[0]; prows = 16; pname = "prod dq3a"; } else { prod = d3[1]; prows = 16; pname = "prod dq3b"; } }
                else { if (slots >= 9 && slots <= 16) { prod = d3[0]; prows = 16; pname = "prod dq3a"; } else { prod = d3[2]; prows = 32; pname = "prod dq3c"; } }
                std::vector<Var> runs; runs.push_back(Var{"", prod, prows}); snprintf(runs.back().name, 40, "%s", pname);
                if (F == 8) { // the dq3 rule (ASTRAL_Q4_IQ_DQ3X=1) for reference
                    KFn k3; unsigned r3;
                    if (gate) { if (slots <= 8) { k3 = dq; r3 = 16; } else if (slots <= 32) { k3 = d3[0]; r3 = 16; } else { k3 = d3[1]; r3 = 16; } }
                    else { if (slots >= 9 && slots <= 16) { k3 = d3[0]; r3 = 16; } else { k3 = d3[2]; r3 = 32; } }
                    runs.push_back(Var{"dq3x rule", k3, r3});
                }
                for (const Var& v : vs) if (sh.N % v.rows == 0) runs.push_back(v);
                auto launch = [&](const Var& v, unsigned i, float* y) {
                    const u8* q = w;
                    const int* id = dids + (size_t)i * slots;
                    unsigned N = sh.N, K = sh.K, xdiv = sh.xdiv, nm = E, sl = slots; u64 m = mq; const float* ms = nullptr;
                    void* args[] = {(void*)&q, (void*)&xq, (void*)&xd, (void*)&y, &N, &K, &m, &xdiv, (void*)&id, (void*)&ms, &nm, &sl};
                    CK(cudaLaunchKernel((const void*)v.fn, dim3(sh.N / v.rows, slots), dim3(256), args, 0, st));
                };
                for (const Var& v : runs) {
                    size_t bad = 0;
                    std::vector<unsigned> hr((size_t)slots * sh.N), hv((size_t)slots * sh.N);
                    for (unsigned i = 0; i < NCHK; ++i) {
                        CK(cudaMemsetAsync(yr, 0xff, 4ull * slots * sh.N, st)); CK(cudaMemsetAsync(yv, 0xff, 4ull * slots * sh.N, st));
                        launch(runs[0], i, yr); launch(v, i, yv); CK(cudaStreamSynchronize(st)); CK(cudaGetLastError());
                        CK(cudaMemcpy(hr.data(), yr, 4ull * slots * sh.N, cudaMemcpyDeviceToHost)); CK(cudaMemcpy(hv.data(), yv, 4ull * slots * sh.N, cudaMemcpyDeviceToHost));
                        for (size_t j = 0; j < hr.size(); ++j) bad += hr[j] != hv[j];
                    }
                    cudaGraph_t gr; cudaGraphExec_t ge;
                    CK(cudaStreamBeginCapture(st, cudaStreamCaptureModeGlobal));
                    for (unsigned i = 0; i < L; ++i) launch(v, i, yv);
                    CK(cudaStreamEndCapture(st, &gr)); CK(cudaGraphInstantiate(&ge, gr, 0));
                    std::vector<float> ts;
                    for (int r = 0; r < 9; ++r) { CK(cudaEventRecord(e0, st)); CK(cudaGraphLaunch(ge, st)); CK(cudaEventRecord(e1, st)); CK(cudaEventSynchronize(e1)); float ms; CK(cudaEventElapsedTime(&ms, e0, e1)); if (r >= 2) ts.push_back(ms); }
                    std::sort(ts.begin(), ts.end()); const double us = ts[ts.size() / 2] * 1e3 / L;
                    printf("%-7s %-7s T %u slots %2u distinct %5.2f gap %2u (%4.0f MB)  %-13s rows %3u  %7.2f us  %6.1f GB/s  mismatch %zu/%zu\n", tn, sh.name, T, slots, dmean, A, A * dmean * mq / 1e6, v.name, v.rows, us, dmean * mq / us / 1e3, bad, (size_t)NCHK * slots * sh.N);
                    CK(cudaGraphExecDestroy(ge)); CK(cudaGraphDestroy(gr));
                }
                fflush(stdout);
            }
            CK(cudaFree(w));
        }
    }
    return 0;
}
