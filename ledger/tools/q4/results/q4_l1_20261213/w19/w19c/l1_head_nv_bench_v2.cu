// L1 microbench (v3.0.427): the LM head (248320 x 2048) as NVFP4 instead of Q8_0, B class (ASTRAL_Q4_HEAD=nvfp4 candidate).
// Deployed: astral_gemv_q8_0 for one token (one warp a row), astral_gemv_q8_0_x{2,4,8}r4 for verify launches (4 rows a warp,
// the activations shared). Candidate: gemv_nvfp4_rows<B, R>, R rows a warp, B slots sharing every weight load; each slot sums a
// row exactly as astral_gemv_nvfp4 (gemv<3>: lane l takes the 16-value blocks l, l + 32, ..., the 16-term fmaf chain p, acc =
// fmaf(d, p, acc), the xor tree), so a slot's bits do not depend on B, R or the other slots (checked bitwise against gemv<3>).
// Launches of more than B slots run ceil(t / B) slot groups in adjacent blocks (the weights from L2 for the later groups).
// Weights 254 MB + 32 MB scales against Q8_0's 509 + 32 MB, both past L2. nvcc -O3 -arch=sm_89 -I <kernels-src/cu> l1_head_nv_bench.cu
#include "gemv.cu"
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>
#include <random>
#include <algorithm>

#define CK(x) do { cudaError_t e_ = (x); if (e_ != cudaSuccess) { fprintf(stderr, "%s:%d %s\n", __FILE__, __LINE__, cudaGetErrorString(e_)); exit(1); } } while (0)

template <unsigned B, unsigned R>
__device__ __forceinline__ void gemv_nvfp4_rows(const u8* __restrict__ qs, const u8* __restrict__ aux, const float* __restrict__ x,
                                                float* __restrict__ y, unsigned N, unsigned K, unsigned x_stride, unsigned slots,
                                                const float* __restrict__ mat_scale, unsigned groups) {
    // Slot group g of row block rb is block rb * groups + g: the groups reading the same rows run side by side, so the
    // weights come from DRAM once and from L2 for the other groups.
    const unsigned warp = threadIdx.x >> 5, lane = threadIdx.x & 31u;
    const unsigned rb = blockIdx.x / groups, grp = blockIdx.x - rb * groups;
    const unsigned n0 = (rb * (blockDim.x >> 5) + warp) * R;
    if (n0 >= N) return;
    const unsigned s0 = grp * B;
    const unsigned nb = min(B, slots - s0);
    const unsigned kb = K >> 4;
    const float* xs = x + (u64)s0 * x_stride;
    float acc[R][B];
#pragma unroll
    for (unsigned r = 0; r < R; ++r)
#pragma unroll
        for (unsigned b = 0; b < B; ++b) acc[r][b] = 0.0f;
    const uint2* wq[R];
    const u8* wd[R];
#pragma unroll
    for (unsigned r = 0; r < R; ++r) {
        const unsigned n = min(n0 + r, N - 1u);
        wq[r] = reinterpret_cast<const uint2*>(qs + (u64)n * (K >> 1));
        wd[r] = aux + (u64)n * kb;
    }
#pragma unroll 2
    for (unsigned sb = lane; sb < kb; sb += 32u) {
        uint2 q[R];
        unsigned dc[R];
#pragma unroll
        for (unsigned r = 0; r < R; ++r) { q[r] = __ldcs(wq[r] + sb); dc[r] = __ldcs(wd[r] + sb); }
        float wl[R][8], wh[R][8], d[R];
#pragma unroll
        for (unsigned r = 0; r < R; ++r) {
            d[r] = ue4m3_half(dc[r]);
            const unsigned w2[2] = {q[r].x, q[r].y};
#pragma unroll
            for (int j = 0; j < 8; ++j) {
                const unsigned byte = (w2[j >> 2] >> ((j & 3) * 8)) & 0xffu;
                wl[r][j] = e2m1_doubled(byte & 0xfu);
                wh[r][j] = e2m1_doubled(byte >> 4);
            }
        }
#pragma unroll
        for (unsigned b = 0; b < B; ++b) {
            if (b < nb) {
                const float4* xb = reinterpret_cast<const float4*>(xs + (u64)b * x_stride + (u64)sb * 16u);
                const float4 lo0 = __ldg(xb), lo1 = __ldg(xb + 1), hi0 = __ldg(xb + 2), hi1 = __ldg(xb + 3);
                const float lo[8] = {lo0.x, lo0.y, lo0.z, lo0.w, lo1.x, lo1.y, lo1.z, lo1.w};
                const float hi[8] = {hi0.x, hi0.y, hi0.z, hi0.w, hi1.x, hi1.y, hi1.z, hi1.w};
#pragma unroll
                for (unsigned r = 0; r < R; ++r) {
                    float p = 0.0f;
#pragma unroll
                    for (int j = 0; j < 8; ++j) {
                        p = fmaf(wl[r][j], lo[j], p);
                        p = fmaf(wh[r][j], hi[j], p);
                    }
                    acc[r][b] = fmaf(d[r], p, acc[r][b]);
                }
            }
        }
    }
#pragma unroll
    for (unsigned r = 0; r < R; ++r)
#pragma unroll
        for (unsigned b = 0; b < B; ++b) {
            float v = acc[r][b];
            for (int o = 16; o > 0; o >>= 1) v += __shfl_xor_sync(0xffffffffu, v, o);
            if (lane == 0 && b < nb && n0 + r < N) y[(u64)(s0 + b) * N + n0 + r] = mat_scale ? v * mat_scale[0] : v;
        }
}

#define NV_ROWS(NAME, B, R)                                                                                    \
    extern "C" __global__ void __launch_bounds__(256) NAME(const u8* __restrict__ qs, const u8* __restrict__ aux, \
        const float* __restrict__ x, float* __restrict__ y, unsigned N, unsigned K, unsigned x_stride, unsigned slots, \
        const float* __restrict__ mat_scale, unsigned groups) { gemv_nvfp4_rows<B, R>(qs, aux, x, y, N, K, x_stride, slots, mat_scale, groups); }
NV_ROWS(nv_b1r1, 1, 1) NV_ROWS(nv_b1r2, 1, 2) NV_ROWS(nv_b1r4, 1, 4)
NV_ROWS(nv_b2r1, 2, 1) NV_ROWS(nv_b2r2, 2, 2) NV_ROWS(nv_b2r4, 2, 4)
NV_ROWS(nv_b4r1, 4, 1) NV_ROWS(nv_b4r2, 4, 2) NV_ROWS(nv_b4r4, 4, 4)
NV_ROWS(nv_b8r1, 8, 1) NV_ROWS(nv_b8r2, 8, 2) NV_ROWS(nv_b8r4, 8, 4)


// v2: the slots' activations staged once per block into shared memory (float4 units, swizzled within each 128-byte row so the
// 8 lanes of an LDS.128 phase, which read units 4 i + c of 8 consecutive 16-value blocks, hit 8 distinct bank groups), and the
// block looping over row blocks (grid-stride; the slot groups of one row block stay adjacent). The same per-slot arithmetic as
// v1 and gemv<3>.
__device__ __forceinline__ unsigned xsw(unsigned u) { return (u & ~7u) | (((u & 7u) + ((u >> 3) & 3u)) & 7u); }

template <unsigned B, unsigned R>
__device__ __forceinline__ void gemv_nvfp4_rows2(const u8* __restrict__ qs, const u8* __restrict__ aux, const float* __restrict__ x,
                                                 float* __restrict__ y, unsigned N, unsigned K, unsigned x_stride, unsigned slots,
                                                 const float* __restrict__ mat_scale, unsigned groups) {
    extern __shared__ __align__(16) float4 xsm[];   // [B][K / 4], swizzled by xsw
    const unsigned warp = threadIdx.x >> 5, lane = threadIdx.x & 31u, nw = blockDim.x >> 5;
    const unsigned grp = blockIdx.x % groups, rb0 = blockIdx.x / groups, rbs = gridDim.x / groups;
    const unsigned s0 = grp * B, nb = min(B, slots - s0);
    const unsigned k4 = K >> 2, kb = K >> 4;
    for (unsigned i = threadIdx.x; i < B * k4; i += blockDim.x) {
        const unsigned b = i / k4, u = i - b * k4;
        float4 v = make_float4(0.f, 0.f, 0.f, 0.f);
        if (b < nb) v = __ldg(reinterpret_cast<const float4*>(x + (u64)(s0 + b) * x_stride) + u);
        xsm[b * k4 + xsw(u)] = v;
    }
    __syncthreads();
    const float ms = mat_scale ? mat_scale[0] : 1.0f;
    const unsigned nbk = (N + nw * R - 1) / (nw * R);
    for (unsigned rb = rb0; rb < nbk; rb += rbs) {
        const unsigned n0 = (rb * nw + warp) * R;
        if (n0 >= N) continue;
        float acc[R][B];
#pragma unroll
        for (unsigned r = 0; r < R; ++r)
#pragma unroll
            for (unsigned b = 0; b < B; ++b) acc[r][b] = 0.0f;
        const uint2* wq[R];
        const u8* wd[R];
#pragma unroll
        for (unsigned r = 0; r < R; ++r) {
            const unsigned n = min(n0 + r, N - 1u);
            wq[r] = reinterpret_cast<const uint2*>(qs + (u64)n * (K >> 1));
            wd[r] = aux + (u64)n * kb;
        }
#pragma unroll 2
        for (unsigned sb = lane; sb < kb; sb += 32u) {
            uint2 q[R];
            unsigned dc[R];
#pragma unroll
            for (unsigned r = 0; r < R; ++r) { q[r] = __ldcs(wq[r] + sb); dc[r] = __ldcs(wd[r] + sb); }
            float wl[R][8], wh[R][8], d[R];
#pragma unroll
            for (unsigned r = 0; r < R; ++r) {
                d[r] = ue4m3_half(dc[r]);
                const unsigned w2[2] = {q[r].x, q[r].y};
#pragma unroll
                for (int j = 0; j < 8; ++j) {
                    const unsigned byte = (w2[j >> 2] >> ((j & 3) * 8)) & 0xffu;
                    wl[r][j] = e2m1_doubled(byte & 0xfu);
                    wh[r][j] = e2m1_doubled(byte >> 4);
                }
            }
            const unsigned u0 = sb * 4u;
#pragma unroll
            for (unsigned b = 0; b < B; ++b) {
                if (b < nb) {
                    const float4* xb = xsm + b * k4;
                    const float4 lo0 = xb[xsw(u0)], lo1 = xb[xsw(u0 + 1u)], hi0 = xb[xsw(u0 + 2u)], hi1 = xb[xsw(u0 + 3u)];
                    const float lo[8] = {lo0.x, lo0.y, lo0.z, lo0.w, lo1.x, lo1.y, lo1.z, lo1.w};
                    const float hi[8] = {hi0.x, hi0.y, hi0.z, hi0.w, hi1.x, hi1.y, hi1.z, hi1.w};
#pragma unroll
                    for (unsigned r = 0; r < R; ++r) {
                        float p = 0.0f;
#pragma unroll
                        for (int j = 0; j < 8; ++j) {
                            p = fmaf(wl[r][j], lo[j], p);
                            p = fmaf(wh[r][j], hi[j], p);
                        }
                        acc[r][b] = fmaf(d[r], p, acc[r][b]);
                    }
                }
            }
        }
#pragma unroll
        for (unsigned r = 0; r < R; ++r)
#pragma unroll
            for (unsigned b = 0; b < B; ++b) {
                float v = acc[r][b];
                for (int o = 16; o > 0; o >>= 1) v += __shfl_xor_sync(0xffffffffu, v, o);
                if (lane == 0 && b < nb && n0 + r < N) y[(u64)(s0 + b) * N + n0 + r] = mat_scale ? v * ms : v;
            }
    }
}

#define NV_ROWS2(NAME, B, R)                                                                                   \
    extern "C" __global__ void __launch_bounds__(256) NAME(const u8* __restrict__ qs, const u8* __restrict__ aux, \
        const float* __restrict__ x, float* __restrict__ y, unsigned N, unsigned K, unsigned x_stride, unsigned slots, \
        const float* __restrict__ mat_scale, unsigned groups) { gemv_nvfp4_rows2<B, R>(qs, aux, x, y, N, K, x_stride, slots, mat_scale, groups); }
NV_ROWS2(v2_b1r2, 1, 2) NV_ROWS2(v2_b1r4, 1, 4) NV_ROWS2(v2_b2r2, 2, 2) NV_ROWS2(v2_b2r4, 2, 4)
NV_ROWS2(v2_b4r2, 4, 2) NV_ROWS2(v2_b4r4, 4, 4) NV_ROWS2(v2_b8r2, 8, 2) NV_ROWS2(v2_b8r4, 8, 4)

typedef void (*NvFn)(const u8*, const u8*, const float*, float*, unsigned, unsigned, unsigned, unsigned, const float*, unsigned);

__global__ void fill_bytes(u8* p, size_t n, unsigned seed, unsigned lo, unsigned span) {
    for (size_t i = blockIdx.x * (size_t)blockDim.x + threadIdx.x; i < n; i += (size_t)gridDim.x * blockDim.x) {
        unsigned h = (unsigned)i * 2654435761u ^ seed;
        h ^= h >> 15; h *= 2246822519u; h ^= h >> 13; h *= 3266489917u; h ^= h >> 16;
        p[i] = (u8)(span ? lo + h % span : h);
    }
}

int main() {
    const unsigned N = 248320, K = 2048, TM = 8;
    std::mt19937 gen(91);
    std::uniform_real_distribution<float> uf(-1.f, 1.f);
    u8 *q8q, *q8a, *nvq, *nva;
    float *x, *y, *y2, *ms;
    CK(cudaMalloc(&q8q, (size_t)N * K)); CK(cudaMalloc(&q8a, (size_t)N * K / 16));
    CK(cudaMalloc(&nvq, (size_t)N * K / 2)); CK(cudaMalloc(&nva, (size_t)N * K / 16));
    fill_bytes<<<4096, 256>>>(q8q, (size_t)N * K, 1u, 0, 0);
    // Q8_0 scales: f16 bits 0x2000..0x23ff (about 0.008..0.016), two bytes each.
    { std::vector<u16> h((size_t)N * K / 32); for (auto& v : h) v = (u16)(0x2000u + gen() % 0x400u);
      CK(cudaMemcpy(q8a, h.data(), h.size() * 2, cudaMemcpyHostToDevice)); }
    fill_bytes<<<4096, 256>>>(nvq, (size_t)N * K / 2, 2u, 0, 0);
    fill_bytes<<<4096, 256>>>(nva, (size_t)N * K / 16, 3u, 0x28u, 0x20u);   // UE4M3 0x28..0x47, never 0 or 0x7f
    std::vector<float> hx((size_t)TM * K); for (auto& v : hx) v = uf(gen);
    CK(cudaMalloc(&x, hx.size() * 4)); CK(cudaMemcpy(x, hx.data(), hx.size() * 4, cudaMemcpyHostToDevice));
    CK(cudaMalloc(&y, (size_t)TM * N * 4)); CK(cudaMalloc(&y2, (size_t)TM * N * 4));
    // gemv<3> reads mat_scale[slot] when ids is null: one equal factor per slot.
    { std::vector<float> h(TM, 0.0123f); CK(cudaMalloc(&ms, TM * 4)); CK(cudaMemcpy(ms, h.data(), TM * 4, cudaMemcpyHostToDevice)); }
    CK(cudaDeviceSynchronize());
    cudaEvent_t e0, e1; CK(cudaEventCreate(&e0)); CK(cudaEventCreate(&e1));
    auto timeit = [&](auto launch) {
        for (int i = 0; i < 3; ++i) launch();
        CK(cudaEventRecord(e0));
        const int reps = 20;
        for (int i = 0; i < reps; ++i) launch();
        CK(cudaEventRecord(e1)); CK(cudaEventSynchronize(e1));
        float t; CK(cudaEventElapsedTime(&t, e0, e1));
        CK(cudaGetLastError());
        return t * 1000.0f / reps;
    };
    const double q8_bytes = (double)N * K * (1.0 + 2.0 / 32), nv_bytes = (double)N * K * (0.5 + 1.0 / 16);
    // Reference: gemv<3> (astral_gemv_nvfp4), slots via ids == null with mat_qs = 0 (every slot reads the one matrix).
    astral_gemv_nvfp4<<<dim3(N / 8, TM), 256>>>(nvq, nva, x, y, N, K, 0, 0, K, nullptr, ms, 1);
    CK(cudaDeviceSynchronize());
    std::vector<float> ref((size_t)TM * N); CK(cudaMemcpy(ref.data(), y, ref.size() * 4, cudaMemcpyDeviceToHost));
    // Q8 deployed kernels.
    const float q8_t1 = timeit([&] { astral_gemv_q8_0<<<dim3(N / 8, 1), 256>>>(q8q, q8a, x, y2, N, K, 0, 0, K, nullptr, nullptr, 1); });
    printf("{\"test\":\"head\",\"kernel\":\"q8_0\",\"t\":1,\"us\":%.1f,\"gbs\":%.0f}\n", q8_t1, q8_bytes / q8_t1 / 1e3);
    const float nv_t1 = timeit([&] { astral_gemv_nvfp4<<<dim3(N / 8, 1), 256>>>(nvq, nva, x, y2, N, K, 0, 0, K, nullptr, ms, 1); });
    printf("{\"test\":\"head\",\"kernel\":\"nvfp4_gemv3\",\"t\":1,\"us\":%.1f,\"gbs\":%.0f}\n", nv_t1, nv_bytes / nv_t1 / 1e3);
    for (unsigned t : {2u, 4u, 8u}) {
        auto q8r = t == 2 ? astral_gemv_q8_0_x2r4 : t == 4 ? astral_gemv_q8_0_x4r4 : astral_gemv_q8_0_x8r4;
        const float us = timeit([&] { q8r<<<dim3(N / 32, 1), 256>>>(q8q, q8a, x, y2, N, K, K, t, nullptr); });
        printf("{\"test\":\"head\",\"kernel\":\"q8_0_x%ur4\",\"t\":%u,\"us\":%.1f,\"gbs\":%.0f}\n", t, t, us, q8_bytes / us / 1e3);
    }
    NvFn fns[4][3] = {{nv_b1r1, nv_b1r2, nv_b1r4}, {nv_b2r1, nv_b2r2, nv_b2r4}, {nv_b4r1, nv_b4r2, nv_b4r4}, {nv_b8r1, nv_b8r2, nv_b8r4}};
    const unsigned Bs[4] = {1, 2, 4, 8}, Rs[3] = {1, 2, 4};
    // (B, R, t): the kernel shapes a dispatcher could pick for t slots, groups = ceil(t / B) side by side.
    const unsigned cases[][3] = {{1, 1, 1}, {2, 2, 2}, {4, 4, 4}, {4, 4, 8}};
    for (auto& c : cases) {
        const unsigned B = c[0], R = c[1], t = c[2];
        unsigned bi = 0, ri = 0;
        while (Bs[bi] != B) ++bi;
        while (Rs[ri] != R) ++ri;
        NvFn f = fns[bi][ri];
        const unsigned groups = (t + B - 1) / B;
        if (t > TM) {   // 16 slots: two copies of the 8 activations, compared against ref modulo 8
            continue;
        }
        const dim3 grid(((N + 8 * R - 1) / (8 * R)) * groups, 1);
        CK(cudaMemset(y2, 0, (size_t)TM * N * 4));
        f<<<grid, 256>>>(nvq, nva, x, y2, N, K, K, t, ms, groups);
        CK(cudaDeviceSynchronize());
        std::vector<float> got((size_t)t * N); CK(cudaMemcpy(got.data(), y2, got.size() * 4, cudaMemcpyDeviceToHost));
        size_t diff = 0;
        for (size_t i = 0; i < got.size(); ++i) diff += memcmp(&got[i], &ref[i], 4) != 0;
        int regs = 0; { cudaFuncAttributes a; CK(cudaFuncGetAttributes(&a, (const void*)f)); regs = a.numRegs; }
        const float us = timeit([&] { f<<<grid, 256>>>(nvq, nva, x, y2, N, K, K, t, ms, groups); });
        printf("{\"test\":\"head\",\"kernel\":\"nv_b%ur%u\",\"t\":%u,\"groups\":%u,\"us\":%.1f,\"gbs\":%.0f,\"regs\":%d,\"bits_differ\":%zu}\n", B, R, t, groups, us, nv_bytes / us / 1e3, regs, diff);
    }
    // v2 kernels: (B, R, t, blocks per slot group).
    {
        struct V2 { const char* name; NvFn f; unsigned B, R; };
        const V2 ks[] = {{"v2_b1r2", v2_b1r2, 1, 2}, {"v2_b1r4", v2_b1r4, 1, 4}, {"v2_b2r2", v2_b2r2, 2, 2}, {"v2_b2r4", v2_b2r4, 2, 4},
                         {"v2_b4r2", v2_b4r2, 4, 2}, {"v2_b4r4", v2_b4r4, 4, 4}, {"v2_b8r2", v2_b8r2, 8, 2}, {"v2_b8r4", v2_b8r4, 8, 4}};
        for (const V2& k : ks) CK(cudaFuncSetAttribute((const void*)k.f, cudaFuncAttributeMaxDynamicSharedMemorySize, (int)(k.B * K * 4)));
        const unsigned v2c[][3] = {{1, 2, 1}, {1, 4, 1}, {2, 2, 2}, {2, 4, 2}, {4, 2, 3}, {4, 4, 3}, {4, 2, 4}, {4, 4, 4}, {4, 4, 5}, {4, 4, 6},
                                   {4, 4, 8}, {4, 2, 8}, {8, 2, 5}, {8, 2, 6}, {8, 2, 7}, {8, 2, 8}, {8, 4, 8}};
        for (unsigned rbl : {256u, 512u, 1024u}) {
            for (auto& c : v2c) {
                const V2* k = nullptr;
                for (const V2& kk : ks) if (kk.B == c[0] && kk.R == c[1]) k = &kk;
                const unsigned t = c[2], groups = (t + k->B - 1) / k->B;
                const unsigned nbk = (N + 8 * k->R - 1) / (8 * k->R);
                const dim3 grid(std::min(nbk, rbl) * groups, 1);
                const size_t sm = (size_t)k->B * K * 4;
                CK(cudaMemset(y2, 0, (size_t)TM * N * 4));
                k->f<<<grid, 256, sm>>>(nvq, nva, x, y2, N, K, K, t, ms, groups);
                CK(cudaDeviceSynchronize());
                std::vector<float> got((size_t)t * N); CK(cudaMemcpy(got.data(), y2, got.size() * 4, cudaMemcpyDeviceToHost));
                size_t diff = 0;
                for (size_t i = 0; i < got.size(); ++i) diff += memcmp(&got[i], &ref[i], 4) != 0;
                int regs = 0; { cudaFuncAttributes a; CK(cudaFuncGetAttributes(&a, (const void*)k->f)); regs = a.numRegs; }
                const float us = timeit([&] { k->f<<<grid, 256, sm>>>(nvq, nva, x, y2, N, K, K, t, ms, groups); });
                printf("{\"test\":\"head\",\"kernel\":\"%s\",\"t\":%u,\"groups\":%u,\"row_blocks\":%u,\"us\":%.1f,\"gbs\":%.0f,\"regs\":%d,\"bits_differ\":%zu}\n", k->name, t, groups, std::min(nbk, rbl), us, nv_bytes / us / 1e3, regs, diff);
            }
        }
        const unsigned NV = 65536, t = 7;
        for (unsigned bi : {5u, 6u}) {   // v2_b4r4 (2 groups), v2_b8r2
            const V2& k = ks[bi];
            const unsigned groups = (t + k.B - 1) / k.B, nbk = NV / (8 * k.R);
            const dim3 grid(std::min(nbk, 512u) * groups, 1);
            const float us = timeit([&] { k.f<<<grid, 256, (size_t)k.B * K * 4>>>(nvq, nva, x, y2, NV, K, K, t, ms, groups); });
            printf("{\"test\":\"draft_head\",\"kernel\":\"%s\",\"t\":%u,\"groups\":%u,\"us\":%.1f}\n", k.name, t, groups, us);
        }
    }
    // The draft's proposal head: 65536 rows of the same matrix, 7 slots.
    {
        const unsigned NV = 65536, t = 7;
        const float q8us = timeit([&] { astral_gemv_q8_0_x8r4<<<dim3(NV / 32, 1), 256>>>(q8q, q8a, x, y2, NV, K, K, t, nullptr); });
        printf("{\"test\":\"draft_head\",\"kernel\":\"q8_0_x8r4\",\"t\":%u,\"us\":%.1f}\n", t, q8us);
        const float b4 = timeit([&] { nv_b4r4<<<dim3(NV / 32 * 2, 1), 256>>>(nvq, nva, x, y2, NV, K, K, t, ms, 2u); });
        printf("{\"test\":\"draft_head\",\"kernel\":\"nv_b4r4\",\"t\":%u,\"groups\":2,\"us\":%.1f}\n", t, b4);
        const float b8 = timeit([&] { nv_b8r4<<<dim3(NV / 32, 1), 256>>>(nvq, nva, x, y2, NV, K, K, t, ms, 1u); });
        printf("{\"test\":\"draft_head\",\"kernel\":\"nv_b8r4\",\"t\":%u,\"groups\":1,\"us\":%.1f}\n", t, b8);
    }
    return 0;
}
