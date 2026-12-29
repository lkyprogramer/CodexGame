// B2, first step: the most that lossless packing of the BF16 hyper-connection matrices could save, before any unpacking is written.
// "full" is the engine's kernel (3f492902, included); "read75" does the same products but reads 3 of every 4 chunks of 16 values, from
// rows stored without the fourth (75 % of the bytes; the packing scan gave 73 %), with nothing spent on unpacking.
// 81 pairs (down 260 x 8192, up 8192 x 256) with their own weights in one CUDA graph, T = 1 is not here (its kernels are per token).
// Build: nvcc -O3 -std=c++17 --expt-relaxed-constexpr -gencode arch=compute_89,code=sm_89 -I <kernels-src/cu> b2_bound.cu
#include "gemv.cu"
#include "qwen4.cu"
#include <cstdio>
#include <cstdlib>
#include <vector>
#include <algorithm>
#define CK(x) do { cudaError_t e_ = (x); if (e_ != cudaSuccess) { fprintf(stderr, "%s:%d %s\n", __FILE__, __LINE__, cudaGetErrorString(e_)); exit(1); } } while (0)

template <bool SKIP> __global__ void __launch_bounds__(1024) down_b(const u8* __restrict__ qs, const float* __restrict__ x, float* __restrict__ y, unsigned N, unsigned K, unsigned x_stride, unsigned T) {
    __shared__ float red[32][16][8];
    const unsigned warp = threadIdx.x >> 5, lane = threadIdx.x & 31u, g = lane >> 2, t4 = lane & 3u, n0 = blockIdx.x * 16u;
    const unsigned ra = min(n0 + g, N - 1u), rb = min(n0 + g + 8u, N - 1u), KS = SKIP ? K / 4u * 3u : K;
    const unsigned short* pa = reinterpret_cast<const unsigned short*>(qs) + (u64)ra * KS + 4u * t4;
    const unsigned short* pb = reinterpret_cast<const unsigned short*>(qs) + (u64)rb * KS + 4u * t4;
    const bool tok = g < T;
    const float* xr = x + (u64)(tok ? g : 0u) * x_stride + 4u * t4;
    float acc[4] = {0.0f, 0.0f, 0.0f, 0.0f};
    const unsigned nc = K >> 4;
    const bool rd = !SKIP || (warp & 3u) != 3u;
#pragma unroll 4
    for (unsigned c = warp; c < nc; c += 32u) {
        const unsigned cw = SKIP ? c - (c >> 2) : c;
        uint2 wa = make_uint2(c, c), wb = wa;
        if (rd) { wa = __ldg(reinterpret_cast<const uint2*>(pa + 16u * cw)); wb = __ldg(reinterpret_cast<const uint2*>(pb + 16u * cw)); }
        unsigned b0 = 0u, b1 = 0u;
        if (tok) { const float4 xv = __ldg(reinterpret_cast<const float4*>(xr + 16u * c)); b0 = f16x2_rn(make_float2(xv.x, xv.y)); b1 = f16x2_rn(make_float2(xv.z, xv.w)); }
        const unsigned a[4] = {bf16x2_f16x2(wa.x), bf16x2_f16x2(wb.x), bf16x2_f16x2(wa.y), bf16x2_f16x2(wb.y)};
        mma_f16(acc, a, b0, b1);
    }
    red[warp][g][2u * t4] = acc[0]; red[warp][g][2u * t4 + 1u] = acc[1]; red[warp][g + 8u][2u * t4] = acc[2]; red[warp][g + 8u][2u * t4 + 1u] = acc[3];
    __syncthreads();
    if (threadIdx.x < 128u) {
        const unsigned r = threadIdx.x >> 3, t = threadIdx.x & 7u;
        float s = red[0][r][t];
#pragma unroll
        for (unsigned w = 1; w < 32u; ++w) s += red[w][r][t];
        if (n0 + r < N && t < T) y[(u64)t * N + n0 + r] = s;
    }
}
template <bool SKIP> __global__ void __launch_bounds__(256) up_b(const float* __restrict__ n, const float* __restrict__ dz, unsigned dz_stride, const u16* __restrict__ up, unsigned R, float* __restrict__ in, float* __restrict__ inj, unsigned S, unsigned H, unsigned T) {
    __shared__ __align__(16) __half at[8][264];
    __shared__ float dot[2][4][16][8];
    const unsigned warp = threadIdx.x >> 5, lane = threadIdx.x & 31u, g = lane >> 2, t4 = lane & 3u, i0 = blockIdx.x * 16u, RS = SKIP ? 192u : 256u;
    const float inv_s = 1.0f / (float)S;
    for (unsigned c = threadIdx.x; c < 8u * 256u; c += 256u) { const unsigned tt = c >> 8, r = c & 255u; at[tt][r] = __float2half_rn(tt < T ? silu(dz[(u64)tt * dz_stride + r] * inv_s) : 0.0f); }
    if (inj && blockIdx.x == 0 && threadIdx.x < 32u) { const unsigned tt = threadIdx.x >> 2, k = threadIdx.x & 3u; if (tt < T) inj[(u64)tt * S + k] = 2.0f * sigm(dz[(u64)tt * dz_stride + R + k] * inv_s); }
    __syncthreads();
    const unsigned k = warp >> 1, h = warp & 1u;
    const u16* ra = up + ((u64)k * H + i0 + g) * RS + RS / 2u * h;
    const u16* rb = ra + 8u * RS;
    float acc[4] = {0.0f, 0.0f, 0.0f, 0.0f};
#pragma unroll
    for (unsigned s = 0; s < 8u; ++s) {
        const unsigned c = 16u * s + 2u * t4, cb = 128u * h + c, cw = SKIP ? 16u * (s - (s >> 2)) + 2u * t4 : c;
        unsigned w[4] = {c, c + 1u, c + 2u, c + 3u};
        if (!SKIP || (s & 3u) != 3u) { w[0] = __ldg(reinterpret_cast<const unsigned*>(ra + cw)); w[1] = __ldg(reinterpret_cast<const unsigned*>(rb + cw)); w[2] = __ldg(reinterpret_cast<const unsigned*>(ra + cw + 8u)); w[3] = __ldg(reinterpret_cast<const unsigned*>(rb + cw + 8u)); }
        const unsigned a[4] = {hc_bf2h2(w[0]), hc_bf2h2(w[1]), hc_bf2h2(w[2]), hc_bf2h2(w[3])};
        hc_mma16816(acc, a, *reinterpret_cast<const unsigned*>(&at[g][cb]), *reinterpret_cast<const unsigned*>(&at[g][cb + 8u]));
    }
    dot[h][k][g][2u * t4] = acc[0]; dot[h][k][g][2u * t4 + 1u] = acc[1]; dot[h][k][g + 8u][2u * t4] = acc[2]; dot[h][k][g + 8u][2u * t4 + 1u] = acc[3];
    __syncthreads();
    if (threadIdx.x < 128u) {
        const unsigned r = threadIdx.x >> 3, t = threadIdx.x & 7u;
        if (t < T) {
            float o = 0.0f;
#pragma unroll
            for (unsigned kk = 0; kk < 4u; ++kk) o = fmaf(sigm(dot[0][kk][r][t] + dot[1][kk][r][t]), n[((u64)t * 4u + kk) * H + i0 + r], o);
            in[(u64)t * H + i0 + r] = o * inv_s;
        }
    }
}
__global__ void fill_bf(u16* p, u64 n) {   // normal-range BF16 around 2^-6
    for (u64 i = blockIdx.x * (u64)blockDim.x + threadIdx.x; i < n; i += (u64)blockDim.x * gridDim.x) { unsigned h = (unsigned)i * 2654435761u; h ^= h >> 15; h *= 2246822519u; h ^= h >> 13; p[i] = (u16)(((h & 1u) << 15) | ((118u + ((h >> 1) & 3u)) << 7) | ((h >> 3) & 127u)); }
}
__global__ void fill_f(float* p, u64 n) {
    for (u64 i = blockIdx.x * (u64)blockDim.x + threadIdx.x; i < n; i += (u64)blockDim.x * gridDim.x) { unsigned h = (unsigned)i * 2654435761u; h ^= h >> 15; p[i] = ((h & 0xffffu) / 65536.0f - 0.5f); }
}
int main() {
    const unsigned L = 81, H = 2048, R = 256, N = 260, K = 8192; const u64 DE = (u64)N * K, UE = (u64)4 * H * R;
    u16 *dn, *up; CK(cudaMalloc(&dn, DE * L * 2)); CK(cudaMalloc(&up, UE * L * 2)); fill_bf<<<4096, 256>>>(dn, DE * L); fill_bf<<<4096, 256>>>(up, UE * L);
    float *n, *dz, *in, *in2, *inj; CK(cudaMalloc(&n, 8ull * K * 4)); CK(cudaMalloc(&dz, 8ull * N * 4)); CK(cudaMalloc(&in, 8ull * H * 4)); CK(cudaMalloc(&in2, 8ull * H * 4)); CK(cudaMalloc(&inj, 32 * 4)); fill_f<<<64, 256>>>(n, 8ull * K);
    cudaStream_t st; CK(cudaStreamCreate(&st)); cudaEvent_t e0, e1; CK(cudaEventCreate(&e0)); CK(cudaEventCreate(&e1));
    // up: 0 the engine's, 1 this file's copy, 2 read75; down the same
    auto run = [&](int d, int u, unsigned T) {
        for (unsigned l = 0; l < L; ++l) {
            const u8* q = (const u8*)(dn + DE * l); const u16* p = up + UE * l;
            if (d == 0) astral_gemv_bf16_mma<<<(N + 15) / 16, 1024, 0, st>>>(q, n, dz, N, K, K, T, nullptr); else if (d == 1) down_b<false><<<(N + 15) / 16, 1024, 0, st>>>(q, n, dz, N, K, K, T); else if (d == 2) down_b<true><<<(N + 15) / 16, 1024, 0, st>>>(q, n, dz, N, K, K, T);
            if (u == 0) astral_q4_hc_mix_s4r256_tc<<<H / 16, 256, 0, st>>>(n, dz, N, p, R, in, inj, 4, H, T); else if (u == 1) up_b<false><<<H / 16, 256, 0, st>>>(n, dz, N, p, R, in, inj, 4, H, T); else if (u == 2) up_b<true><<<H / 16, 256, 0, st>>>(n, dz, N, p, R, in, inj, 4, H, T);
        }
    };
    struct A { const char* name; int d, u; }; const A V[] = {{"down engine", 0, -1}, {"down copy", 1, -1}, {"down read75", 2, -1}, {"up engine", -1, 0}, {"up copy", -1, 1}, {"up read75", -1, 2}, {"both engine", 0, 0}, {"both read75", 2, 2}};
    for (unsigned T : {3u, 5u, 8u}) {
        std::vector<cudaGraphExec_t> G;
        for (const A& a : V) { cudaGraph_t g; cudaGraphExec_t x; CK(cudaStreamBeginCapture(st, cudaStreamCaptureModeGlobal)); run(a.d, a.u, T); CK(cudaStreamEndCapture(st, &g)); CK(cudaGraphInstantiate(&x, g, 0)); G.push_back(x); }
        std::vector<std::vector<float>> t(G.size());
        for (int r = 0; r < 205; ++r) for (size_t i = 0; i < G.size(); ++i) { CK(cudaEventRecord(e0, st)); CK(cudaGraphLaunch(G[i], st)); CK(cudaEventRecord(e1, st)); CK(cudaEventSynchronize(e1)); float ms; CK(cudaEventElapsedTime(&ms, e0, e1)); if (r >= 5) t[i].push_back(ms); }
        for (size_t i = 0; i < G.size(); ++i) { std::sort(t[i].begin(), t[i].end()); const float m = t[i][t[i].size() / 2]; printf("T %u %-12s %.4f ms a round (p25 %.4f p75 %.4f), %.2f us a launch\n", T, V[i].name, m, t[i][t[i].size() / 4], t[i][t[i].size() * 3 / 4], m * 1000 / (V[i].d >= 0 && V[i].u >= 0 ? 2 * L : L)); }
        fflush(stdout);
    }
    return 0;
}
