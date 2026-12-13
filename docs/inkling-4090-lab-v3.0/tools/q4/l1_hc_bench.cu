// L1 microbench (v3.0.421): the HC decode step's two weight-bound kernels at t = 1, 2, 4, 8 tokens, against the fork's
// kernels compiled in the same unit: dz = n [t][8192] x W_dz^T (BF16 260 x 8192) and the s4r256 mix (up BF16 8192 x 256).
// 80 HC steps (40 layers x 2) in one CUDA graph over 16 weight sets (134 MB, past L2). Bit equality to the baseline.
// nvcc -O3 -arch=sm_89 -I <kernels-src/cu> l1_hc_bench.cu
#include "gemv.cu"
#include "qwen4.cu"
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>
#include <random>

// dz: a warp per row for all (up to B) tokens, the per-token order of gemv<1> (lane chain over i = lane + 32 j, xor tree),
// with the row's next U uint2 weight loads kept in flight. W warps a block.
template <unsigned B, unsigned U>
__global__ void __launch_bounds__(256) dz_deep(const u8* __restrict__ qs, const float* __restrict__ x, float* __restrict__ y, unsigned N, unsigned K,
                                               unsigned x_stride, unsigned slots) {
    const unsigned warp = threadIdx.x >> 5, lane = threadIdx.x & 31u;
    const unsigned n = blockIdx.x * (blockDim.x >> 5) + warp;
    if (n >= N) return;
    const unsigned s0 = blockIdx.y * B;
    const unsigned nb = min(B, slots - s0);
    const uint2* w = reinterpret_cast<const uint2*>(reinterpret_cast<const u16*>(qs) + (u64)n * K);
    const float* xs = x + (u64)s0 * x_stride;
    const unsigned iters = K >> 7;
    float acc[B];
#pragma unroll
    for (unsigned b = 0; b < B; ++b) acc[b] = 0.0f;
    uint2 wb[U];
#pragma unroll
    for (unsigned u = 0; u < U; ++u) wb[u] = u < iters ? __ldcg(w + lane + 32u * u) : make_uint2(0u, 0u);
    for (unsigned j0 = 0; j0 < iters; j0 += U) {
#pragma unroll
        for (unsigned u = 0; u < U; ++u) {
            const unsigned j = j0 + u;
            if (j < iters) {
                const uint2 a = wb[u];
                if (j + U < iters) wb[u] = __ldcg(w + lane + 32u * (j + U));
                const unsigned i = lane + 32u * j;
                const float w0 = bf16f(a.x & 0xffffu), w1 = bf16f(a.x >> 16), w2 = bf16f(a.y & 0xffffu), w3 = bf16f(a.y >> 16);
#pragma unroll
                for (unsigned b = 0; b < B; ++b) {
                    if (b < nb) {
                        const float4 v = __ldg(reinterpret_cast<const float4*>(xs + (u64)b * x_stride) + i);
                        acc[b] = fmaf(w0, v.x, acc[b]); acc[b] = fmaf(w1, v.y, acc[b]);
                        acc[b] = fmaf(w2, v.z, acc[b]); acc[b] = fmaf(w3, v.w, acc[b]);
                    }
                }
            }
        }
    }
#pragma unroll
    for (unsigned b = 0; b < B; ++b) {
        float v = acc[b];
        for (int o = 16; o > 0; o >>= 1) v += __shfl_xor_sync(0xffffffffu, v, o);
        if (lane == 0 && b < nb) y[(u64)(s0 + b) * N + n] = v;
    }
}

// mix: astral_q4_hc_mix_s4r256 for up to T tokens a block, each warp's up values loaded once: per token the same arithmetic.
template <unsigned T>
__global__ void __launch_bounds__(256) mix_mt(const float* __restrict__ n, const float* __restrict__ dz, unsigned dz_stride, const u16* __restrict__ up,
                                              unsigned R, float* __restrict__ in, float* __restrict__ inj, unsigned S, unsigned H, unsigned ntok) {
    extern __shared__ float a[];  // [T][R]
    const unsigned lane = threadIdx.x & 31u, warp = threadIdx.x >> 5;
    const unsigned i = blockIdx.x * 8u + warp;
    const unsigned t0 = blockIdx.y * T, nt = min(T, ntok - t0);
    unsigned short wv[4][8];
    if (i < H) {
#pragma unroll
        for (unsigned k = 0; k < 4u; ++k) {
            const u16* row = up + ((u64)k * H + i) * 256u;
#pragma unroll
            for (unsigned j = 0; j < 8u; ++j) wv[k][j] = __ldg(row + lane + 32u * j);
        }
    }
    const float inv_s = 1.0f / (float)S;
    for (unsigned tt = 0; tt < nt; ++tt) {
        const float* d = dz + (u64)(t0 + tt) * dz_stride;
        for (unsigned r = threadIdx.x; r < R; r += blockDim.x) a[tt * R + r] = silu(d[r] * inv_s);
        if (inj && blockIdx.x == 0 && threadIdx.x < S) inj[(u64)(t0 + tt) * S + threadIdx.x] = 2.0f * sigm(d[R + threadIdx.x] * inv_s);
    }
    __syncthreads();
    if (i >= H) return;
    for (unsigned tt = 0; tt < nt; ++tt) {
        const unsigned t = t0 + tt;
        float acc = 0.0f;
#pragma unroll
        for (unsigned k = 0; k < 4u; ++k) {
            const float nv = n[((u64)t * 4u + k) * H + i];
            float dot = 0.0f;
#pragma unroll
            for (unsigned j = 0; j < 8u; ++j) dot = fmaf(bf16f(wv[k][j]), a[tt * R + lane + 32u * j], dot);
            dot = warp_sum(dot);
            acc = fmaf(sigm(dot), nv, acc);
        }
        if (lane == 0) in[(u64)t * H + i] = acc * inv_s;
    }
}

#define CK(x) do { cudaError_t err_ = (x); if (err_ != cudaSuccess) { printf("{\"error\":\"%s line %d\"}\n", cudaGetErrorString(err_), __LINE__); exit(1); } } while (0)
static const unsigned SETS = 40, STEPS = 80, H = 2048, S = 4, KD = 8192, ND = 260, R = 256;

int main(int argc, char** argv) {
    const char* only = argc > 1 ? argv[1] : nullptr;
    std::mt19937 g(77);
    std::uniform_real_distribution<float> uf(-1.f, 1.f);
    auto bf = [&](float v) { unsigned u; memcpy(&u, &v, 4); return (u16)(u >> 16); };
    std::vector<u16> hd((size_t)ND * KD), hu((size_t)S * H * R);
    u8* dW[SETS]; u16* uW[SETS];
    for (unsigned s = 0; s < SETS; ++s) {
        for (auto& v : hd) v = bf(uf(g) * 0.02f);
        for (auto& v : hu) v = bf(uf(g) * 0.05f);
        CK(cudaMalloc(&dW[s], hd.size() * 2)); CK(cudaMemcpy(dW[s], hd.data(), hd.size() * 2, cudaMemcpyHostToDevice));
        CK(cudaMalloc(&uW[s], hu.size() * 2)); CK(cudaMemcpy(uW[s], hu.data(), hu.size() * 2, cudaMemcpyHostToDevice));
    }
    const unsigned TM = 8;
    float *nx, *dz, *dz2, *in, *in2, *inj, *inj2;
    std::vector<float> hn((size_t)TM * S * H); for (auto& v : hn) v = uf(g);
    std::vector<float> hz((size_t)TM * ND); for (auto& v : hz) v = uf(g) * 3.f;
    CK(cudaMalloc(&nx, hn.size() * 4)); CK(cudaMemcpy(nx, hn.data(), hn.size() * 4, cudaMemcpyHostToDevice));
    CK(cudaMalloc(&dz, hz.size() * 4)); CK(cudaMemcpy(dz, hz.data(), hz.size() * 4, cudaMemcpyHostToDevice));
    CK(cudaMalloc(&dz2, hz.size() * 4)); CK(cudaMalloc(&in, (size_t)TM * H * 4)); CK(cudaMalloc(&in2, (size_t)TM * H * 4));
    CK(cudaMalloc(&inj, TM * S * 4)); CK(cudaMalloc(&inj2, TM * S * 4));
    cudaStream_t st; CK(cudaStreamCreateWithFlags(&st, cudaStreamNonBlocking));
    // kinds: 0 dz baseline (astral_gemv_bf16 per slot), 1 dz shared x8, 2.. dz_deep variants; mix: 10 baseline, 11.. mix_mt
    struct V { const char* name; int kind; };
    V vars[] = {{"dz_base", 0}, {"dz_x2", 20}, {"dz_x4", 21}, {"dz_x8", 1},
                {"mix_base", 10}, {"mix_mt8", 11}, {"mix_mt4", 12}, {"mix_mt2", 13}};
    auto launch = [&](int kind, unsigned s, unsigned t, float* odz, float* oin, float* oinj) {
        const u8* W = dW[s];
        switch (kind) {
        case 0: astral_gemv_bf16<<<dim3((ND + 7) / 8, t), 256, 0, st>>>(W, nullptr, nx, odz, ND, KD, 0, 0, KD, nullptr, nullptr, 1); break;
        case 1: astral_gemv_bf16_x8<<<dim3((ND + 7) / 8, 1), 256, 0, st>>>(W, nx, odz, ND, KD, KD, t, nullptr); break;
        case 20: astral_gemv_bf16_x2<<<dim3((ND + 7) / 8, (t + 1) / 2), 256, 0, st>>>(W, nx, odz, ND, KD, KD, t, nullptr); break;
        case 21: astral_gemv_bf16_x4<<<dim3((ND + 7) / 8, (t + 3) / 4), 256, 0, st>>>(W, nx, odz, ND, KD, KD, t, nullptr); break;
        case 2: dz_deep<8, 8><<<dim3((ND + 7) / 8, 1), 256, 0, st>>>(W, nx, odz, ND, KD, KD, t); break;
        case 3: dz_deep<8, 16><<<dim3((ND + 7) / 8, 1), 256, 0, st>>>(W, nx, odz, ND, KD, KD, t); break;
        case 4: dz_deep<8, 16><<<dim3((ND + 1) / 2, 1), 64, 0, st>>>(W, nx, odz, ND, KD, KD, t); break;
        case 5: dz_deep<8, 32><<<dim3((ND + 1) / 2, 1), 64, 0, st>>>(W, nx, odz, ND, KD, KD, t); break;
        case 6: dz_deep<8, 16><<<dim3(ND, 1), 32, 0, st>>>(W, nx, odz, ND, KD, KD, t); break;
        case 7: dz_deep<4, 16><<<dim3((ND + 1) / 2, (t + 3) / 4), 64, 0, st>>>(W, nx, odz, ND, KD, KD, t); break;
        case 10: astral_q4_hc_mix_s4r256<<<dim3(H / 8, t), 256, 4 * R, st>>>(nx, dz, ND, uW[s], R, oin, oinj, S, H); break;
        case 11: mix_mt<8><<<dim3(H / 8, (t + 7) / 8), 256, 4 * R * 8, st>>>(nx, dz, ND, uW[s], R, oin, oinj, S, H, t); break;
        case 12: mix_mt<4><<<dim3(H / 8, (t + 3) / 4), 256, 4 * R * 4, st>>>(nx, dz, ND, uW[s], R, oin, oinj, S, H, t); break;
        case 13: mix_mt<2><<<dim3(H / 8, (t + 1) / 2), 256, 4 * R * 2, st>>>(nx, dz, ND, uW[s], R, oin, oinj, S, H, t); break;
        }
    };
    for (unsigned t : {1u, 2u, 4u, 8u}) {
        for (const V& v : vars) {
            if (only && !strstr(v.name, only) && strcmp(v.name, "dz_base") && strcmp(v.name, "mix_base")) continue;
            const bool isdz = v.kind < 10 || v.kind >= 20;
            // bit check vs the baseline on set 3
            CK(cudaMemsetAsync(dz2, 0, hz.size() * 4, st)); CK(cudaMemsetAsync(in, 0, (size_t)TM * H * 4, st)); CK(cudaMemsetAsync(in2, 0, (size_t)TM * H * 4, st));
            bool same = true;
            if (isdz) {
                float* ref; CK(cudaMalloc(&ref, hz.size() * 4)); CK(cudaMemsetAsync(ref, 0, hz.size() * 4, st));
                launch(0, 3, t, ref, nullptr, nullptr); launch(v.kind, 3, t, dz2, nullptr, nullptr); CK(cudaStreamSynchronize(st)); CK(cudaGetLastError());
                std::vector<float> a((size_t)t * ND), b((size_t)t * ND);
                CK(cudaMemcpy(a.data(), ref, a.size() * 4, cudaMemcpyDeviceToHost)); CK(cudaMemcpy(b.data(), dz2, b.size() * 4, cudaMemcpyDeviceToHost));
                same = memcmp(a.data(), b.data(), a.size() * 4) == 0; cudaFree(ref);
            } else {
                launch(10, 3, t, nullptr, in, inj); launch(v.kind, 3, t, nullptr, in2, inj2); CK(cudaStreamSynchronize(st)); CK(cudaGetLastError());
                std::vector<float> a((size_t)t * H), b((size_t)t * H), c(t * S), d(t * S);
                CK(cudaMemcpy(a.data(), in, a.size() * 4, cudaMemcpyDeviceToHost)); CK(cudaMemcpy(b.data(), in2, b.size() * 4, cudaMemcpyDeviceToHost));
                CK(cudaMemcpy(c.data(), inj, c.size() * 4, cudaMemcpyDeviceToHost)); CK(cudaMemcpy(d.data(), inj2, d.size() * 4, cudaMemcpyDeviceToHost));
                same = memcmp(a.data(), b.data(), a.size() * 4) == 0 && memcmp(c.data(), d.data(), c.size() * 4) == 0;
            }
            cudaGraph_t gr; cudaGraphExec_t ge;
            CK(cudaStreamBeginCapture(st, cudaStreamCaptureModeThreadLocal));
            for (unsigned k = 0; k < STEPS; ++k) launch(v.kind, k % SETS, t, dz2, in2, inj2);
            CK(cudaStreamEndCapture(st, &gr)); CK(cudaGraphInstantiate(&ge, gr, 0));
            cudaEvent_t e0, e1; cudaEventCreate(&e0); cudaEventCreate(&e1);
            float best = 1e30f, sum = 0.f;
            for (int r = 0; r < 33; ++r) {
                cudaEventRecord(e0, st); cudaGraphLaunch(ge, st); cudaEventRecord(e1, st); cudaEventSynchronize(e1);
                float ms; cudaEventElapsedTime(&ms, e0, e1); if (r >= 3) { sum += ms; if (ms < best) best = ms; }
            }
            CK(cudaGetLastError());
            const double bytes = STEPS * (isdz ? (double)ND * KD * 2 : (double)S * H * R * 2);
            printf("{\"test\":\"hc\",\"t\":%u,\"var\":\"%s\",\"bit_equal\":%s,\"ms_80\":%.4f,\"us_each\":%.2f,\"gbs\":%.1f}\n", t, v.name, same ? "true" : "false", best, best * 1e3 / STEPS, bytes / best / 1e6);
            fflush(stdout);
            cudaGraphExecDestroy(ge); cudaGraphDestroy(gr);
        }
    }
    return 0;
}
