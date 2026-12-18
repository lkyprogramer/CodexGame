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
#include <cmath>
#include <cuda_fp16.h>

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



// v3: tensor cores. The weights re-laid in mma.m16n8k16 A-fragment order: for m-tile mt (16 rows) and k-group kg (4 NVFP4 blocks,
// 64 values), lane (g = lane / 4, t4 = lane % 4) holds one uint4: for each of the 4 blocks, bytes 2 t4 and 2 t4 + 1 of row g and of
// row g + 8 (an NVFP4 byte j holds values j and j + 8, so those bytes are exactly the fragment's k = 2 t4, 2 t4 + 1, 2 t4 + 8,
// 2 t4 + 9). The block scales as one u32 (4 blocks) per row per (mt, kg). E2M1 codes (doubled: 0 1 2 3 4 6 8 12, exact in f16)
// become f16 pairs through one prmt on a byte table; the activations go in as an f16 hi + lo pair (two mma, ~22 bits); per block
// c = A x (f32 in the tensor core), acc = fmaf(d, c, acc) in block order; slot j is mma column j, so its bits do not depend on the
// other slots (t = 1 runs the same kernel with one live column).
__device__ __forceinline__ void mma_h16(float (&c)[4], unsigned a0, unsigned a1, unsigned a2, unsigned a3, unsigned b0, unsigned b1) {
    asm volatile("mma.sync.aligned.m16n8k16.row.col.f32.f16.f16.f32 {%0,%1,%2,%3}, {%4,%5,%6,%7}, {%8,%9}, {%0,%1,%2,%3};\n"
                 : "+f"(c[0]), "+f"(c[1]), "+f"(c[2]), "+f"(c[3])
                 : "r"(a0), "r"(a1), "r"(a2), "r"(a3), "r"(b0), "r"(b1));
}
__device__ __forceinline__ unsigned prmt(unsigned a, unsigned b, unsigned s) {
    unsigned d;
    asm("prmt.b32 %0, %1, %2, %3;" : "=r"(d) : "r"(a), "r"(b), "r"(s));
    return d;
}
// f16 pair of the low (HI = false) or high nibbles of the two bytes of w (low half: byte 0's), doubled E2M1 values.
template <bool HI>
__device__ __forceinline__ unsigned e2m1_f16x2(unsigned w) {
    const unsigned L0 = 0x42403C00u, L1 = 0x4A484644u;   // high bytes of f16 0, 1, 2, 3 | 4, 6, 8, 12
    if (HI) return prmt(L0, L1, w & 0x7070u) | ((w & 0x80u) << 8) | ((w & 0x8000u) << 16);
    return prmt(L0, L1, (w & 0x707u) << 4) | ((w & 0x8u) << 12) | ((w & 0x800u) << 20);
}
__device__ __forceinline__ void f16_split(float a, float b, unsigned& hi, unsigned& lo) {
    const __half ha = __float2half_rn(a), hb = __float2half_rn(b);
    const __half la = __float2half_rn(a - __half2float(ha)), lb = __float2half_rn(b - __half2float(hb));
    hi = (unsigned)__half_as_ushort(ha) | ((unsigned)__half_as_ushort(hb) << 16);
    lo = (unsigned)__half_as_ushort(la) | ((unsigned)__half_as_ushort(lb) << 16);
}

__global__ void retile_nv(const u8* __restrict__ qs, const u8* __restrict__ aux, uint4* __restrict__ tq, unsigned* __restrict__ ts, unsigned N, unsigned K) {
    const unsigned kgn = K >> 6, kb = K >> 4, mtn = N >> 4;
    for (size_t idx = blockIdx.x * (size_t)blockDim.x + threadIdx.x; idx < (size_t)mtn * kgn * 32; idx += (size_t)gridDim.x * blockDim.x) {
        const unsigned lane = idx & 31u, kg = (unsigned)((idx >> 5) % kgn), mt = (unsigned)((idx >> 5) / kgn);
        const unsigned g = lane >> 2, t4 = lane & 3u, r0 = mt * 16u + g, r1 = r0 + 8u;
        unsigned v[4];
        for (unsigned blk = 0; blk < 4u; ++blk) {
            const u8* p0 = qs + (u64)r0 * (K >> 1) + (kg * 4u + blk) * 8u + 2u * t4;
            const u8* p1 = qs + (u64)r1 * (K >> 1) + (kg * 4u + blk) * 8u + 2u * t4;
            v[blk] = p0[0] | (p0[1] << 8) | (p1[0] << 16) | ((unsigned)p1[1] << 24);
        }
        tq[idx] = make_uint4(v[0], v[1], v[2], v[3]);
        if (t4 == 0u)
            for (unsigned h = 0; h < 2u; ++h) {
                const unsigned r = r0 + 8u * h;
                const u8* a = aux + (u64)r * kb + kg * 4u;
                ts[((u64)mt * kgn + kg) * 16u + g + 8u * h] = a[0] | (a[1] << 8) | (a[2] << 16) | ((unsigned)a[3] << 24);
            }
    }
}

template <unsigned MT>
__device__ __forceinline__ void head_tc(const uint4* __restrict__ tq, const unsigned* __restrict__ ts, const float* __restrict__ x,
                                        float* __restrict__ y, unsigned N, unsigned K, unsigned x_stride, unsigned slots,
                                        const float* __restrict__ mat_scale) {
    const unsigned warp = threadIdx.x >> 5, lane = threadIdx.x & 31u, g = lane >> 2, t4 = lane & 3u;
    const unsigned mt0 = (blockIdx.x * (blockDim.x >> 5) + warp) * MT, mtn = N >> 4;
    if (mt0 >= mtn) return;
    const unsigned kgn = K >> 6;
    const bool live = g < slots;
    const float* xg = x + (u64)min(g, slots - 1u) * x_stride + 2u * t4;
    float acc[MT][4];
#pragma unroll
    for (unsigned m = 0; m < MT; ++m) acc[m][0] = acc[m][1] = acc[m][2] = acc[m][3] = 0.0f;
    const uint4* tw[MT];
    const unsigned* tsc[MT];
#pragma unroll
    for (unsigned m = 0; m < MT; ++m) {
        const unsigned mt = min(mt0 + m, mtn - 1u);
        tw[m] = tq + (u64)mt * kgn * 32u + lane;
        tsc[m] = ts + (u64)mt * kgn * 16u + g;
    }
#pragma unroll 2
    for (unsigned kg = 0; kg < kgn; ++kg) {
        uint4 wv[MT];
        unsigned s0[MT], s1[MT];
#pragma unroll
        for (unsigned m = 0; m < MT; ++m) {
            wv[m] = __ldcs(tw[m] + kg * 32u);
            s0[m] = __ldcs(tsc[m] + kg * 16u);
            s1[m] = __ldcs(tsc[m] + kg * 16u + 8u);
        }
#pragma unroll
        for (unsigned blk = 0; blk < 4u; ++blk) {
            const unsigned kbase = (kg * 4u + blk) * 16u;
            float2 xa = make_float2(0.f, 0.f), xb = make_float2(0.f, 0.f);
            if (live) { xa = __ldg(reinterpret_cast<const float2*>(xg + kbase)); xb = __ldg(reinterpret_cast<const float2*>(xg + kbase + 8u)); }
            unsigned bh0, bl0, bh1, bl1;
            f16_split(xa.x, xa.y, bh0, bl0);
            f16_split(xb.x, xb.y, bh1, bl1);
#pragma unroll
            for (unsigned m = 0; m < MT; ++m) {
                const unsigned w = blk == 0 ? wv[m].x : blk == 1 ? wv[m].y : blk == 2 ? wv[m].z : wv[m].w;
                const unsigned a0 = e2m1_f16x2<false>(w & 0xffffu), a1 = e2m1_f16x2<false>(w >> 16);
                const unsigned a2 = e2m1_f16x2<true>(w & 0xffffu), a3 = e2m1_f16x2<true>(w >> 16);
                float c[4] = {0.f, 0.f, 0.f, 0.f};
                mma_h16(c, a0, a1, a2, a3, bh0, bh1);
                mma_h16(c, a0, a1, a2, a3, bl0, bl1);
                const float d0 = ue4m3_half((s0[m] >> (8u * blk)) & 0xffu), d1 = ue4m3_half((s1[m] >> (8u * blk)) & 0xffu);
                acc[m][0] = fmaf(d0, c[0], acc[m][0]);
                acc[m][1] = fmaf(d0, c[1], acc[m][1]);
                acc[m][2] = fmaf(d1, c[2], acc[m][2]);
                acc[m][3] = fmaf(d1, c[3], acc[m][3]);
            }
        }
    }
    const float ms = mat_scale ? mat_scale[0] : 1.0f;
#pragma unroll
    for (unsigned m = 0; m < MT; ++m) {
        if (mt0 + m >= mtn) break;
        const unsigned r0 = (mt0 + m) * 16u + g, c0 = 2u * t4;
        if (c0 < slots) { y[(u64)c0 * N + r0] = acc[m][0] * ms; y[(u64)c0 * N + r0 + 8u] = acc[m][2] * ms; }
        if (c0 + 1u < slots) { y[(u64)(c0 + 1u) * N + r0] = acc[m][1] * ms; y[(u64)(c0 + 1u) * N + r0 + 8u] = acc[m][3] * ms; }
    }
}
#define HEAD_TC(NAME, MT)                                                                                      \
    extern "C" __global__ void __launch_bounds__(256) NAME(const uint4* __restrict__ tq, const unsigned* __restrict__ ts, \
        const float* __restrict__ x, float* __restrict__ y, unsigned N, unsigned K, unsigned x_stride, unsigned slots, \
        const float* __restrict__ mat_scale) { head_tc<MT>(tq, ts, x, y, N, K, x_stride, slots, mat_scale); }
HEAD_TC(tc_m1, 1) HEAD_TC(tc_m2, 2) HEAD_TC(tc_m4, 4)
typedef void (*TcFn)(const uint4*, const unsigned*, const float*, float*, unsigned, unsigned, unsigned, unsigned, const float*);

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
    // v3 (tensor cores): accuracy against gemv<3> (f32 FMAs), launch invariance against the t = 8 launch.
    {
        uint4* tq; unsigned* ts;
        CK(cudaMalloc(&tq, (size_t)N * K / 2)); CK(cudaMalloc(&ts, (size_t)N * K / 16));
        retile_nv<<<4096, 256>>>(nvq, nva, tq, ts, N, K);
        CK(cudaDeviceSynchronize());
        struct T3 { const char* name; TcFn f; unsigned MT; };
        const T3 ks[] = {{"tc_m1", tc_m1, 1}, {"tc_m2", tc_m2, 2}, {"tc_m4", tc_m4, 4}};
        for (const T3& k : ks) {
            const dim3 grid((N / 16 + 8 * k.MT - 1) / (8 * k.MT), 1);
            CK(cudaMemset(y2, 0, (size_t)TM * N * 4));
            k.f<<<grid, 256>>>(tq, ts, x, y2, N, K, K, 8, ms);
            CK(cudaDeviceSynchronize());
            std::vector<float> full((size_t)8 * N); CK(cudaMemcpy(full.data(), y2, full.size() * 4, cudaMemcpyDeviceToHost));
            double num = 0, den = 0, maxrel = 0;
            for (size_t i = 0; i < full.size(); ++i) {
                const double d = (double)full[i] - ref[i];
                num += d * d; den += (double)ref[i] * ref[i];
                maxrel = std::max(maxrel, std::fabs(d) / (std::fabs((double)ref[i]) + 1e-3));
            }
            int regs = 0; { cudaFuncAttributes a; CK(cudaFuncGetAttributes(&a, (const void*)k.f)); regs = a.numRegs; }
            for (unsigned t : {1u, 2u, 3u, 4u, 5u, 6u, 7u, 8u}) {
                CK(cudaMemset(y2, 0, (size_t)TM * N * 4));
                k.f<<<grid, 256>>>(tq, ts, x, y2, N, K, K, t, ms);
                CK(cudaDeviceSynchronize());
                std::vector<float> got((size_t)t * N); CK(cudaMemcpy(got.data(), y2, got.size() * 4, cudaMemcpyDeviceToHost));
                size_t diff = 0;
                for (size_t i = 0; i < got.size(); ++i) diff += memcmp(&got[i], &full[i], 4) != 0;
                const float us = timeit([&] { k.f<<<grid, 256>>>(tq, ts, x, y2, N, K, K, t, ms); });
                printf("{\"test\":\"head\",\"kernel\":\"%s\",\"t\":%u,\"us\":%.1f,\"gbs\":%.0f,\"regs\":%d,\"bits_differ_vs_t8\":%zu,\"rel_rms_vs_f32\":%.3e,\"max_rel\":%.3e}\n", k.name, t, us, nv_bytes / us / 1e3, regs, diff, std::sqrt(num / den), maxrel);
            }
        }
        const unsigned NV = 65536, t = 7;
        for (const T3& k : ks) {
            const dim3 grid((NV / 16 + 8 * k.MT - 1) / (8 * k.MT), 1);
            const float us = timeit([&] { k.f<<<grid, 256>>>(tq, ts, x, y2, NV, K, K, t, ms); });
            printf("{\"test\":\"draft_head\",\"kernel\":\"%s\",\"t\":%u,\"us\":%.1f}\n", k.name, t, us);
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
