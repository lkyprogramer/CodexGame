// v3.0.492 PERF-1: q4_v1_478_bench.cu with the 8-row form q6h. Below, the header of that file.
// v3.0.478 V1 exploration, window v1w2 form (ran as scratch/v1/q6bench.cu; v1w1 ran q4_v1_478_bench_w1.cu): six-bit dense
// multi-row GEMV variants against astral_gemv_q6_mma (bit-exact check + timing), with the persistent form Q.
// Build: nvcc -O3 -std=c++17 -lineinfo --expt-relaxed-constexpr -gencode arch=compute_89,code=sm_89 -I <fork cu dir> q6bench.cu
#include "gemv.cu"
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>
#include <algorithm>
#include <string>

#define CK(x) do { cudaError_t e_ = (x); if (e_ != cudaSuccess) { fprintf(stderr, "%s:%d %s: %s\n", __FILE__, __LINE__, #x, cudaGetErrorString(e_)); exit(1); } } while (0)

// P<RT, S, XS>: block = 16 RT rows, 8 warps; warp w takes Q8_0 blocks w, w + 8, ... (astral_gemv_q6_mma's chains) for all RT row
// tiles; 256-value chunks of the rows (and with XS of x) staged by cp.async in S stages; same fragments, mma, sums and warp-order
// fold as astral_gemv_q6_mma, so the outputs are its bits. K % 256 == 0, x 16-byte aligned, x_stride % 4 == 0.
template <unsigned RT, unsigned S, bool XS>
__global__ void __launch_bounds__(256) q6p(const u8* __restrict__ qs, const u8* __restrict__ aux, const float* __restrict__ x,
                                           float* __restrict__ y, unsigned N, unsigned K, unsigned x_stride, unsigned T,
                                           const float* __restrict__ mat_scale) {
    extern __shared__ __align__(16) u8 sm[];
    constexpr unsigned WR = 208u, XR = 1056u, WB = 16u * RT * WR;
    const unsigned SB = WB + (XS ? T * XR : 0u);
    float* red = reinterpret_cast<float*>(sm + S * SB);   // [8][16 RT][8]
    const unsigned warp = threadIdx.x >> 5, lane = threadIdx.x & 31u, g = lane >> 2, t4 = lane & 3u;
    const unsigned n0 = blockIdx.x * 16u * RT, kb = K >> 5, nch = K >> 8, rowb = 3u * (K >> 2);
    const bool tok = g < T;
    const unsigned nw = 16u * RT * 13u, ncp = nw + (XS ? T * 64u : 0u);
    auto stage = [&](unsigned buf, unsigned ch) {
        u8* sb = sm + buf * SB;
        for (unsigned c = threadIdx.x; c < ncp; c += 256u) {
            const u8* src;
            u8* dst;
            if (c < nw) {
                const unsigned r = c / 13u, p = c - 13u * r;
                const unsigned grow = min(n0 + r, N - 1u);
                src = p < 8u ? qs + (u64)grow * rowb + 128u * ch + 16u * p
                    : p < 12u ? qs + (u64)grow * rowb + (K >> 1) + 64u * ch + 16u * (p - 8u)
                              : aux + (u64)grow * kb * 2u + 16u * ch;
                dst = sb + r * WR + 16u * p;
            } else {
                const unsigned c2 = c - nw, t = c2 >> 6, p = c2 & 63u;
                src = reinterpret_cast<const u8*>(x + (u64)t * x_stride + 256u * ch + 4u * p);
                dst = sb + WB + t * XR + 16u * p;
            }
            tf_cp16(dst, src, true);
        }
        cp_async_commit();
    };
    float acc[RT][4];
#pragma unroll
    for (unsigned r = 0; r < RT; ++r) acc[r][0] = acc[r][1] = acc[r][2] = acc[r][3] = 0.0f;
    const float* xr = x + (u64)(tok ? g : 0u) * x_stride;
#pragma unroll
    for (unsigned s = 0; s + 1u < S; ++s) {
        if (s < nch) stage(s, s);
        else cp_async_commit();
    }
    for (unsigned ch = 0; ch < nch; ++ch) {
        cp_async_wait<S - 2>();
        __syncthreads();
        {
            const unsigned nx = ch + S - 1u;
            if (nx < nch) stage(nx % S, nx);
            else cp_async_commit();
        }
        const u8* sb = sm + (ch % S) * SB;
        const unsigned b = 8u * ch + warp;
        unsigned x0 = 0u, x1 = 0u, x2 = 0u, x3 = 0u;
        if (tok) {
            if constexpr (XS) {
                const float* xs = reinterpret_cast<const float*>(sb + WB + g * XR) + 32u * warp + 2u * t4;
                x0 = f16x2_rn(*reinterpret_cast<const float2*>(xs));
                x1 = f16x2_rn(*reinterpret_cast<const float2*>(xs + 8));
                x2 = f16x2_rn(*reinterpret_cast<const float2*>(xs + 16));
                x3 = f16x2_rn(*reinterpret_cast<const float2*>(xs + 24));
            } else {
                const float* xk = xr + 32u * b + 2u * t4;
                x0 = f16x2_rn(__ldg(reinterpret_cast<const float2*>(xk)));
                x1 = f16x2_rn(__ldg(reinterpret_cast<const float2*>(xk + 8)));
                x2 = f16x2_rn(__ldg(reinterpret_cast<const float2*>(xk + 16)));
                x3 = f16x2_rn(__ldg(reinterpret_cast<const float2*>(xk + 24)));
            }
        }
#pragma unroll
        for (unsigned r = 0; r < RT; ++r) {
            const u8* sa = sb + (16u * r + g) * WR;
            const u8* sbb = sa + 8u * WR;
            const uint2 la0 = *reinterpret_cast<const uint2*>(sa + 16u * warp), la1 = *reinterpret_cast<const uint2*>(sa + 16u * warp + 8u);
            const uint2 lb0 = *reinterpret_cast<const uint2*>(sbb + 16u * warp), lb1 = *reinterpret_cast<const uint2*>(sbb + 16u * warp + 8u);
            const uint2 ha = *reinterpret_cast<const uint2*>(sa + 128u + 8u * warp), hb = *reinterpret_cast<const uint2*>(sbb + 128u + 8u * warp);
            const float da = __half2float(*reinterpret_cast<const __half*>(sa + 192u + 2u * warp));
            const float db = __half2float(*reinterpret_cast<const __half*>(sbb + 192u + 2u * warp));
            float part[4] = {0.0f, 0.0f, 0.0f, 0.0f};
            const unsigned a0[4] = {q6_pair_f16(la0.x, ha.x & 0xffffu, t4), q6_pair_f16(lb0.x, hb.x & 0xffffu, t4),
                                    q6_pair_f16(la0.y, ha.x >> 16, t4), q6_pair_f16(lb0.y, hb.x >> 16, t4)};
            mma_f16(part, a0, x0, x1);
            const unsigned a1[4] = {q6_pair_f16(la1.x, ha.y & 0xffffu, t4), q6_pair_f16(lb1.x, hb.y & 0xffffu, t4),
                                    q6_pair_f16(la1.y, ha.y >> 16, t4), q6_pair_f16(lb1.y, hb.y >> 16, t4)};
            mma_f16(part, a1, x2, x3);
            acc[r][0] = __fmaf_rn(part[0], da, acc[r][0]);
            acc[r][1] = __fmaf_rn(part[1], da, acc[r][1]);
            acc[r][2] = __fmaf_rn(part[2], db, acc[r][2]);
            acc[r][3] = __fmaf_rn(part[3], db, acc[r][3]);
        }
    }
    constexpr unsigned R = 16u * RT;
#pragma unroll
    for (unsigned r = 0; r < RT; ++r) {
        red[(warp * R + 16u * r + g) * 8u + 2u * t4] = acc[r][0];
        red[(warp * R + 16u * r + g) * 8u + 2u * t4 + 1u] = acc[r][1];
        red[(warp * R + 16u * r + g + 8u) * 8u + 2u * t4] = acc[r][2];
        red[(warp * R + 16u * r + g + 8u) * 8u + 2u * t4 + 1u] = acc[r][3];
    }
    __syncthreads();
    for (unsigned i = threadIdx.x; i < R * 8u; i += 256u) {
        const unsigned r = i >> 3, t = i & 7u;
        float s = red[r * 8u + t];
#pragma unroll
        for (unsigned w = 1; w < 8u; ++w) s += red[(w * R + r) * 8u + t];
        if (n0 + r < N && t < T) y[(u64)t * N + n0 + r] = mat_scale ? s * mat_scale[0] : s;
    }
}


// Q<S>: persistent form of P<1, S, true>: block b takes row tiles b, b + grid, ...; the cp.async pipeline runs on across its
// tiles (stage j = tile j / nch, chunk j % nch). Same per-tile computation, so the same bits.
template <unsigned S>
__global__ void __launch_bounds__(256) q6q(const u8* __restrict__ qs, const u8* __restrict__ aux, const float* __restrict__ x,
                                           float* __restrict__ y, unsigned N, unsigned K, unsigned x_stride, unsigned T,
                                           const float* __restrict__ mat_scale) {
    extern __shared__ __align__(16) u8 sm[];
    constexpr unsigned WR = 208u, XR = 1056u, WB = 16u * WR;
    const unsigned SB = WB + T * XR;
    float* red = reinterpret_cast<float*>(sm + S * SB);   // [8][16][8]
    const unsigned warp = threadIdx.x >> 5, lane = threadIdx.x & 31u, g = lane >> 2, t4 = lane & 3u;
    const unsigned kb = K >> 5, nch = K >> 8, rowb = 3u * (K >> 2), ntiles = (N + 15u) >> 4;
    const unsigned mt = (ntiles - blockIdx.x + gridDim.x - 1u) / gridDim.x, total = mt * nch;
    const bool tok = g < T;
    const unsigned nw = 16u * 13u, ncp = nw + T * 64u;
    auto stage = [&](unsigned buf, unsigned j) {
        u8* sb = sm + buf * SB;
        const unsigned tile = blockIdx.x + (j / nch) * gridDim.x, ch = j % nch, n0 = tile * 16u;
        for (unsigned c = threadIdx.x; c < ncp; c += 256u) {
            const u8* src;
            u8* dst;
            if (c < nw) {
                const unsigned r = c / 13u, p = c - 13u * r;
                const unsigned grow = min(n0 + r, N - 1u);
                src = p < 8u ? qs + (u64)grow * rowb + 128u * ch + 16u * p
                    : p < 12u ? qs + (u64)grow * rowb + (K >> 1) + 64u * ch + 16u * (p - 8u)
                              : aux + (u64)grow * kb * 2u + 16u * ch;
                dst = sb + r * WR + 16u * p;
            } else {
                const unsigned c2 = c - nw, t = c2 >> 6, p = c2 & 63u;
                src = reinterpret_cast<const u8*>(x + (u64)t * x_stride + 256u * ch + 4u * p);
                dst = sb + WB + t * XR + 16u * p;
            }
            tf_cp16(dst, src, true);
        }
        cp_async_commit();
    };
    float acc[4] = {0.0f, 0.0f, 0.0f, 0.0f};
#pragma unroll
    for (unsigned s = 0; s + 1u < S; ++s) {
        if (s < total) stage(s, s);
        else cp_async_commit();
    }
    for (unsigned j = 0; j < total; ++j) {
        cp_async_wait<S - 2>();
        __syncthreads();
        {
            const unsigned nx = j + S - 1u;
            if (nx < total) stage(nx % S, nx);
            else cp_async_commit();
        }
        const u8* sb = sm + (j % S) * SB;
        const unsigned ch = j % nch;
        unsigned x0 = 0u, x1 = 0u, x2 = 0u, x3 = 0u;
        if (tok) {
            const float* xs = reinterpret_cast<const float*>(sb + WB + g * XR) + 32u * warp + 2u * t4;
            x0 = f16x2_rn(*reinterpret_cast<const float2*>(xs));
            x1 = f16x2_rn(*reinterpret_cast<const float2*>(xs + 8));
            x2 = f16x2_rn(*reinterpret_cast<const float2*>(xs + 16));
            x3 = f16x2_rn(*reinterpret_cast<const float2*>(xs + 24));
        }
        const u8* sa = sb + g * WR;
        const u8* sbb = sa + 8u * WR;
        const uint2 la0 = *reinterpret_cast<const uint2*>(sa + 16u * warp), la1 = *reinterpret_cast<const uint2*>(sa + 16u * warp + 8u);
        const uint2 lb0 = *reinterpret_cast<const uint2*>(sbb + 16u * warp), lb1 = *reinterpret_cast<const uint2*>(sbb + 16u * warp + 8u);
        const uint2 ha = *reinterpret_cast<const uint2*>(sa + 128u + 8u * warp), hb = *reinterpret_cast<const uint2*>(sbb + 128u + 8u * warp);
        const float da = __half2float(*reinterpret_cast<const __half*>(sa + 192u + 2u * warp));
        const float db = __half2float(*reinterpret_cast<const __half*>(sbb + 192u + 2u * warp));
        float part[4] = {0.0f, 0.0f, 0.0f, 0.0f};
        const unsigned a0[4] = {q6_pair_f16(la0.x, ha.x & 0xffffu, t4), q6_pair_f16(lb0.x, hb.x & 0xffffu, t4),
                                q6_pair_f16(la0.y, ha.x >> 16, t4), q6_pair_f16(lb0.y, hb.x >> 16, t4)};
        mma_f16(part, a0, x0, x1);
        const unsigned a1[4] = {q6_pair_f16(la1.x, ha.y & 0xffffu, t4), q6_pair_f16(lb1.x, hb.y & 0xffffu, t4),
                                q6_pair_f16(la1.y, ha.y >> 16, t4), q6_pair_f16(lb1.y, hb.y >> 16, t4)};
        mma_f16(part, a1, x2, x3);
        acc[0] = __fmaf_rn(part[0], da, acc[0]);
        acc[1] = __fmaf_rn(part[1], da, acc[1]);
        acc[2] = __fmaf_rn(part[2], db, acc[2]);
        acc[3] = __fmaf_rn(part[3], db, acc[3]);
        if (ch == nch - 1u) {   // the tile's last chunk: fold its eight warps' sums in warp order
            red[(warp * 16u + g) * 8u + 2u * t4] = acc[0];
            red[(warp * 16u + g) * 8u + 2u * t4 + 1u] = acc[1];
            red[(warp * 16u + g + 8u) * 8u + 2u * t4] = acc[2];
            red[(warp * 16u + g + 8u) * 8u + 2u * t4 + 1u] = acc[3];
            acc[0] = acc[1] = acc[2] = acc[3] = 0.0f;
            __syncthreads();
            if (threadIdx.x < 128u) {
                const unsigned r = threadIdx.x >> 3, t = threadIdx.x & 7u, n0 = (blockIdx.x + (j / nch) * gridDim.x) * 16u;
                float s = red[r * 8u + t];
#pragma unroll
                for (unsigned w = 1; w < 8u; ++w) s += red[(w * 16u + r) * 8u + t];
                if (n0 + r < N && t < T) y[(u64)t * N + n0 + r] = mat_scale ? s * mat_scale[0] : s;
            }
        }
    }
}


// v3.0.492 PERF-1: astral_gemv_q6_mma_p over 8 rows a block (the fragment's other 8 rows are zeros), its sums folded in the stage
// buffers: twice the blocks, two or three of them an SM. XS false reads x from global memory.
template <unsigned S, bool XS>
__global__ void __launch_bounds__(256) q6h(const u8* __restrict__ qs, const u8* __restrict__ aux, const float* __restrict__ x,
                                           float* __restrict__ y, unsigned N, unsigned K, unsigned x_stride, unsigned T,
                                           const float* __restrict__ mat_scale) {
    extern __shared__ __align__(16) u8 sm[];
    constexpr unsigned WR = 208u, XR = 1056u, R = 8u, WB = R * WR, NW = R * 13u;
    const unsigned SB = WB + (XS ? T * XR : 0u);
    const unsigned warp = threadIdx.x >> 5, lane = threadIdx.x & 31u, g = lane >> 2, t4 = lane & 3u;
    const unsigned n0 = blockIdx.x * R, kb = K >> 5, nch = K >> 8, rowb = 3u * (K >> 2);
    const bool tok = g < T;
    const unsigned ncp = NW + (XS ? 64u * T : 0u);
    auto stage = [&](unsigned buf, unsigned ch) {
        u8* sb = sm + buf * SB;
        for (unsigned c = threadIdx.x; c < ncp; c += 256u) {
            const u8* src; u8* dst;
            if (c < NW) {
                const unsigned r = c / 13u, p = c - 13u * r, grow = min(n0 + r, N - 1u);
                src = p < 8u ? qs + (u64)grow * rowb + 128u * ch + 16u * p
                    : p < 12u ? qs + (u64)grow * rowb + (K >> 1) + 64u * ch + 16u * (p - 8u) : aux + (u64)grow * kb * 2u + 16u * ch;
                dst = sb + r * WR + 16u * p;
            } else {
                const unsigned t = (c - NW) >> 6, p = (c - NW) & 63u;
                src = reinterpret_cast<const u8*>(x + (u64)t * x_stride + 256u * ch + 4u * p);
                dst = sb + WB + t * XR + 16u * p;
            }
            tf_cp16(dst, src, true);
        }
        cp_async_commit();
    };
    float acc[2] = {0.0f, 0.0f};
#pragma unroll
    for (unsigned s = 0; s + 1u < S; ++s) { if (s < nch) stage(s, s); else cp_async_commit(); }
    for (unsigned ch = 0; ch < nch; ++ch) {
        cp_async_wait<S - 2>();
        __syncthreads();
        if (ch + S - 1u < nch) stage((ch + S - 1u) % S, ch + S - 1u); else cp_async_commit();
        const u8* sb = sm + (ch % S) * SB;
        unsigned x0 = 0u, x1 = 0u, x2 = 0u, x3 = 0u;
        if (tok) {
            const float* xs = XS ? reinterpret_cast<const float*>(sb + WB + g * XR) + 32u * warp + 2u * t4 : x + (u64)g * x_stride + 256u * ch + 32u * warp + 2u * t4;
            x0 = f16x2_rn(*reinterpret_cast<const float2*>(xs));
            x1 = f16x2_rn(*reinterpret_cast<const float2*>(xs + 8));
            x2 = f16x2_rn(*reinterpret_cast<const float2*>(xs + 16));
            x3 = f16x2_rn(*reinterpret_cast<const float2*>(xs + 24));
        }
        const u8* sa = sb + g * WR;
        const uint2 la0 = *reinterpret_cast<const uint2*>(sa + 16u * warp), la1 = *reinterpret_cast<const uint2*>(sa + 16u * warp + 8u);
        const uint2 ha = *reinterpret_cast<const uint2*>(sa + 128u + 8u * warp);
        const float da = __half2float(*reinterpret_cast<const __half*>(sa + 192u + 2u * warp));
        float part[4] = {0.0f, 0.0f, 0.0f, 0.0f};
        const unsigned a0[4] = {q6_pair_f16(la0.x, ha.x & 0xffffu, t4), 0u, q6_pair_f16(la0.y, ha.x >> 16, t4), 0u};
        mma_f16(part, a0, x0, x1);
        const unsigned a1[4] = {q6_pair_f16(la1.x, ha.y & 0xffffu, t4), 0u, q6_pair_f16(la1.y, ha.y >> 16, t4), 0u};
        mma_f16(part, a1, x2, x3);
        acc[0] = __fmaf_rn(part[0], da, acc[0]);
        acc[1] = __fmaf_rn(part[1], da, acc[1]);
    }
    __syncthreads();
    float* red = reinterpret_cast<float*>(sm);   // [8 warps][8 rows][8 tokens], 2048 bytes: within the stages
    red[(warp * 8u + g) * 8u + 2u * t4] = acc[0];
    red[(warp * 8u + g) * 8u + 2u * t4 + 1u] = acc[1];
    __syncthreads();
    if (threadIdx.x < 64u) {
        const unsigned r = threadIdx.x >> 3, t = threadIdx.x & 7u;
        float s = red[r * 8u + t];
#pragma unroll
        for (unsigned w = 1; w < 8u; ++w) s += red[(w * 8u + r) * 8u + t];
        if (n0 + r < N && t < T) y[(u64)t * N + n0 + r] = mat_scale ? s * mat_scale[0] : s;
    }
}

__device__ __forceinline__ unsigned hsh(unsigned long long i, unsigned seed) {
    unsigned long long z = i * 0x9E3779B97F4A7C15ull + seed * 0xD1B54A32D192ED03ull;
    z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9ull; z = (z ^ (z >> 27)) * 0x94D049BB133111EBull;
    return (unsigned)(z ^ (z >> 31));
}
__global__ void fill_u32(unsigned* p, size_t n, unsigned seed) {
    for (size_t i = blockIdx.x * 256ull + threadIdx.x; i < n; i += gridDim.x * 256ull) p[i] = hsh(i, seed);
}
__global__ void fill_scales(u16* p, size_t n, unsigned seed) {
    for (size_t i = blockIdx.x * 256ull + threadIdx.x; i < n; i += gridDim.x * 256ull) { const unsigned h = hsh(i, seed); p[i] = (u16)((h & 0x8000u) | (0x1800u + (h & 0x3ffu))); }
}
__global__ void fill_x(float* p, size_t n, unsigned seed) {
    for (size_t i = blockIdx.x * 256ull + threadIdx.x; i < n; i += gridDim.x * 256ull) p[i] = ((hsh(i, seed) & 0xffffu) / 32768.0f - 1.0f) * 2.0f;
}
__global__ void fill_nan(unsigned* p, size_t n) {
    for (size_t i = blockIdx.x * 256ull + threadIdx.x; i < n; i += gridDim.x * 256ull) p[i] = 0x7fc0dead;
}
__global__ void stream_rd(const uint4* __restrict__ a, size_t na, const uint4* __restrict__ b, size_t nb, unsigned* out) {
    unsigned v = 0;
    for (size_t i = blockIdx.x * 256ull + threadIdx.x; i < na; i += gridDim.x * 256ull) { const uint4 q = __ldcg(a + i); v ^= q.x ^ q.y ^ q.z ^ q.w; }
    for (size_t i = blockIdx.x * 256ull + threadIdx.x; i < nb; i += gridDim.x * 256ull) { const uint4 q = __ldcg(b + i); v ^= q.x ^ q.y ^ q.z ^ q.w; }
    if (v == 0x9e3779b9u) out[0] = v;
}

typedef void (*KFn)(const u8*, const u8*, const float*, float*, unsigned, unsigned, unsigned, unsigned, const float*);
struct Var { std::string name; KFn f; unsigned rt, s; bool xs; int kind; };   // kind 0: 16-row ref grid, no dynamic smem
static size_t smem_of(const Var& v, unsigned T) { return v.kind == 0 ? 0 : v.kind == 3 ? std::max<size_t>(2048, v.s * (8u * 208u + (v.xs ? T * 1056u : 0u))) : v.s * (16u * v.rt * 208u + (v.xs ? T * 1056u : 0u)) + 8u * 16u * v.rt * 8u * 4u; }
static int g_sms = 128;
static unsigned cur_T = 8;
static unsigned grid_of(const Var& v, unsigned N) {
    if (v.kind == 2) {
        int per = 0; CK(cudaOccupancyMaxActiveBlocksPerMultiprocessor(&per, v.f, 256, smem_of(v, cur_T)));
        return std::min<unsigned>((N + 15u) / 16u, (unsigned)(std::max(per, 1) * g_sms));
    }
    if (v.kind == 3) return (N + 7u) / 8u;
    return v.kind == 0 ? (N + 15u) / 16u : (N + 16u * v.rt - 1u) / (16u * v.rt);
}
#define QV(S) Var{"Q" #S, q6q<S>, 1, S, true, 2}
#define HV(S, XS) Var{std::string("H8s" #S) + (XS ? "x" : "g"), q6h<S, XS>, 1, S, XS, 3}
#define PV(RT, S, XS) Var{std::string("P" #RT "s" #S) + (XS ? "x" : "g"), q6p<RT, S, XS>, RT, S, XS, 1}

int main(int argc, char** argv) {
    const bool ncu = argc > 1 && !strcmp(argv[1], "ncu");
    std::vector<Var> V = {Var{"ref", astral_gemv_q6_mma, 1, 0, false, 0}, PV(1, 4, true), HV(4, true), HV(3, true), HV(2, true), HV(4, false), HV(3, false)};
    CK(cudaDeviceGetAttribute(&g_sms, cudaDevAttrMultiProcessorCount, 0));
    for (auto& v : V) if (v.kind) CK(cudaFuncSetAttribute(v.f, cudaFuncAttributeMaxDynamicSharedMemorySize, 101376));
    for (auto& v : V) { cudaFuncAttributes a; CK(cudaFuncGetAttributes(&a, v.f)); printf("# %-8s regs %d local %zu\n", v.name.c_str(), a.numRegs, a.localSizeBytes); }
    struct Shape { unsigned N, K; const char* name; };
    std::vector<Shape> shapes = {{2048, 4096, "gdn_out/attn_out"}, {2048, 512, "shared_down"}, {1025, 2048, "shared_gate_up"}};
    std::vector<unsigned> Ts = {2, 4, 5, 8};
    if (ncu) { shapes = {{(unsigned)atoi(argv[2]), (unsigned)atoi(argv[3]), "ncu"}}; Ts = {(unsigned)atoi(argv[4])}; }
    float* x; CK(cudaMalloc(&x, 8ull * 4096 * 4)); fill_x<<<256, 256>>>(x, 8ull * 4096, 7);
    float *yr, *yv; CK(cudaMalloc(&yr, 8ull * 12288 * 4)); CK(cudaMalloc(&yv, 8ull * 12288 * 4));
    unsigned* sink; CK(cudaMalloc(&sink, 4));
    u8* flush; const size_t FL = (ncu ? 192ull : 1ull) << 20; CK(cudaMalloc(&flush, FL)); fill_u32<<<1024, 256>>>((unsigned*)flush, FL / 4, 99);
    cudaStream_t st; CK(cudaStreamCreateWithFlags(&st, cudaStreamNonBlocking));
    cudaEvent_t e0, e1; CK(cudaEventCreate(&e0)); CK(cudaEventCreate(&e1));
    for (const auto& sh : shapes) {
        const unsigned N = sh.N, K = sh.K;
        const size_t qsb = ((size_t)N * 3 * K / 4 + 255) & ~255ull, auxb = ((size_t)N * K / 16 + 255) & ~255ull, mb = (size_t)N * 3 * K / 4 + (size_t)N * K / 16;
        const unsigned copies = ncu ? (unsigned)V.size() + 2 : std::max<unsigned>(2, (unsigned)((160e6 + qsb + auxb - 1) / (qsb + auxb)));
        u8 *qp, *ap; CK(cudaMalloc(&qp, qsb * copies)); CK(cudaMalloc(&ap, auxb * copies));
        fill_u32<<<1024, 256>>>((unsigned*)qp, qsb * copies / 4, 1); fill_scales<<<1024, 256>>>((u16*)ap, auxb * copies / 2, 2);
        CK(cudaDeviceSynchronize());
        // streaming floor: the matrix bytes read once, rotating copies
        if (!ncu) {
            cudaGraph_t gr; cudaGraphExec_t ge; const unsigned L = std::max(copies, 120u) / copies * copies;
            CK(cudaStreamBeginCapture(st, cudaStreamCaptureModeGlobal));
            for (unsigned i = 0; i < L; ++i) stream_rd<<<std::min<size_t>(512, (qsb / 16 + 1023) / 1024), 256, 0, st>>>((const uint4*)(qp + (i % copies) * qsb), qsb / 16, (const uint4*)(ap + (i % copies) * auxb), auxb / 16, sink);
            CK(cudaStreamEndCapture(st, &gr)); CK(cudaGraphInstantiate(&ge, gr, 0));
            std::vector<float> ts;
            for (int r = 0; r < 9; ++r) { CK(cudaEventRecord(e0, st)); CK(cudaGraphLaunch(ge, st)); CK(cudaEventRecord(e1, st)); CK(cudaEventSynchronize(e1)); float ms; CK(cudaEventElapsedTime(&ms, e0, e1)); if (r >= 2) ts.push_back(ms); }
            std::sort(ts.begin(), ts.end()); const double us = ts[ts.size() / 2] * 1e3 / L;
            printf("%-16s N %5u K %4u  stream            %7.2f us  %6.1f GB/s  (%.2f MB, %u copies)\n", sh.name, N, K, us, mb / us / 1e3, mb / 1e6, copies);
            CK(cudaGraphExecDestroy(ge)); CK(cudaGraphDestroy(gr));
        }
        for (unsigned T : Ts) {
            cur_T = T;
            if (ncu) {   // evict the fill from L2, then every variant once on its own copy (DRAM-cold weights, x hot)
                stream_rd<<<512, 256, 0, st>>>((const uint4*)flush, FL / 16, (const uint4*)flush, 0, sink);
                for (unsigned i = 0; i < V.size(); ++i) {
                    const Var& v = V[i]; if (v.kind == 0 && i == 1 && K % 256) continue;
                    v.f<<<grid_of(v, N), 256, smem_of(v, T), st>>>(qp + (i + 1) * qsb, ap + (i + 1) * auxb, x, yv, N, K, K, T, nullptr);
                }
                CK(cudaStreamSynchronize(st));
                continue;
            }
            fill_nan<<<64, 256, 0, st>>>((unsigned*)yr, 8ull * N);
            V[0].f<<<grid_of(V[0], N), 256, 0, st>>>(qp, ap, x, yr, N, K, K, T, nullptr);
            CK(cudaStreamSynchronize(st));
            std::vector<unsigned> hr(T * N), hv(T * N);
            CK(cudaMemcpy(hr.data(), yr, 4ull * T * N, cudaMemcpyDeviceToHost));
            for (const auto& v : V) {
                const size_t sm = smem_of(v, T);
                fill_nan<<<64, 256, 0, st>>>((unsigned*)yv, 8ull * N);
                v.f<<<grid_of(v, N), 256, sm, st>>>(qp, ap, x, yv, N, K, K, T, nullptr);
                CK(cudaStreamSynchronize(st)); CK(cudaGetLastError());
                CK(cudaMemcpy(hv.data(), yv, 4ull * T * N, cudaMemcpyDeviceToHost));
                size_t bad = 0; for (size_t i = 0; i < hr.size(); ++i) bad += hr[i] != hv[i];
                cudaGraph_t gr; cudaGraphExec_t ge; const unsigned L = std::max(copies, 120u) / copies * copies;
                CK(cudaStreamBeginCapture(st, cudaStreamCaptureModeGlobal));
                for (unsigned i = 0; i < L; ++i) v.f<<<grid_of(v, N), 256, sm, st>>>(qp + (i % copies) * qsb, ap + (i % copies) * auxb, x, yv, N, K, K, T, nullptr);
                CK(cudaStreamEndCapture(st, &gr)); CK(cudaGraphInstantiate(&ge, gr, 0));
                std::vector<float> ts;
                for (int r = 0; r < 9; ++r) { CK(cudaEventRecord(e0, st)); CK(cudaGraphLaunch(ge, st)); CK(cudaEventRecord(e1, st)); CK(cudaEventSynchronize(e1)); float ms; CK(cudaEventElapsedTime(&ms, e0, e1)); if (r >= 2) ts.push_back(ms); }
                std::sort(ts.begin(), ts.end()); const double us = ts[ts.size() / 2] * 1e3 / L;
                printf("%-16s N %5u K %4u T %u  %-8s smem %6zu grid %4u  %7.2f us  %6.1f GB/s  mismatch %zu/%zu\n", sh.name, N, K, T, v.name.c_str(), sm, grid_of(v, N), us, mb / us / 1e3, bad, hr.size());
                CK(cudaGraphExecDestroy(ge)); CK(cudaGraphDestroy(gr));
            }
            fflush(stdout);
        }
        CK(cudaFree(qp)); CK(cudaFree(ap));
    }
    return 0;
}
