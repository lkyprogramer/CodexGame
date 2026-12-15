// L4 window 38 (v3.0.436): the deployed routed-expert int8-activation IQ3_S GEMV (astral_gemv_iq3_s_dq, ASTRAL_Q4_IQ_DQ) at
// the verify shapes (gate_up N 1024 K 2048 with x row s / 8, down N 2048 K 512 with x row s; 256 experts; 1, 2, 4, 8 tokens of
// top-8) against variants with the same per-output arithmetic (so the same bits): the IQ3_S grid table in shared memory (SG),
// grid.y over the distinct experts only (CMP: block y takes the first slot of distinct expert y; host oracle list here, a device
// list in the real kernel), R rows per warp and P slots per pass. 40 layers of distinct weights (no L2 reuse) in one CUDA graph.
// nvcc -O3 -arch=sm_89 -I <kernels-src/cu> l4_iq_dq2_bench.cu
#include "gemv.cu"
#include <cstdio>
#include <cstdlib>
#include <vector>
#include <cstring>
#include <cmath>
#include <algorithm>
#include <random>

template <bool SG, bool FAST = false>
__device__ __forceinline__ float u3s(const u8* b, unsigned g, unsigned h, int* wq, const unsigned* tab) {
    const unsigned sb = __ldg(b + 106u + (g >> 1));
    const float scale = iq_f16(iq_u16(b, 0)) * (float)(1u + 2u * ((g & 1u) ? sb >> 4 : sb & 0xfu));
    const unsigned qh = __ldg(b + 66u + g);
    const unsigned s2 = iq_u16(b, 74u + 4u * g + 2u * h);
    unsigned g1[2], g2[2], sg[2];
#pragma unroll
    for (unsigned i = 0; i < 2u; ++i) {
        const unsigned l = 2u * h + i;
        const unsigned q2 = iq_u16(b, 2u + 8u * g + 2u * l);
        const unsigned i1 = (q2 & 0xffu) | ((qh << (8u - 2u * l)) & 256u);
        const unsigned i2 = (q2 >> 8) | ((qh << (7u - 2u * l)) & 256u);
        if constexpr (SG) { g1[i] = tab[i1]; g2[i] = tab[i2]; } else { g1[i] = __ldg(iq3s_grid + i1); g2[i] = __ldg(iq3s_grid + i2); }
        sg[i] = (s2 >> (8u * i)) & 0xffu;
    }
if constexpr (FAST) {
        // sign bit j of a byte -> 1 in byte j (no carries: bytes <= 0x80 + 0x7f), then (g ^ 0xff) + 1 = -g per byte (grid bytes
        // are never 0, so no carry out of a byte): the bytes of __vsub4(g ^ m, m) with m = __vcmpne4(...).
#pragma unroll
        for (unsigned i = 0; i < 2u; ++i) {
            const unsigned t = sg[i] * 0x01010101u;
            const unsigned lo = (((t & 0x08040201u) + 0x7f7f7f7fu) >> 7) & 0x01010101u;
            const unsigned hi = (((t & 0x80402010u) + 0x7f7f7f7fu) >> 7) & 0x01010101u;
            wq[2u * i] = (int)((g1[i] ^ (lo * 0xffu)) + lo);
            wq[2u * i + 1u] = (int)((g2[i] ^ (hi * 0xffu)) + hi);
        }
        return scale;
    }
#pragma unroll
    for (unsigned i = 0; i < 2u; ++i) {
        const unsigned m1 = __vcmpne4(((sg[i] & 0xfu) * 0x01010101u) & 0x08040201u, 0u);
        const unsigned m2 = __vcmpne4(((sg[i] >> 4) * 0x01010101u) & 0x08040201u, 0u);
        wq[2u * i] = (int)__vsub4(g1[i] ^ m1, m1);
        wq[2u * i + 1u] = (int)__vsub4(g2[i] ^ m2, m2);
    }
    return scale;
}

template <int R, int P, bool SG, int MB, bool FAST = false>
__global__ void __launch_bounds__(256, MB) vdq(const u8* __restrict__ qs, const signed char* __restrict__ xq, const float* __restrict__ xd,
                                               float* __restrict__ y, unsigned N, unsigned K, u64 mat_qs, unsigned xdiv,
                                               const int* __restrict__ ids, unsigned n_mats, unsigned slots, const int* __restrict__ uq) {
    __shared__ unsigned tab[SG ? 512 : 1];
    const unsigned warp = threadIdx.x >> 5, lane = threadIdx.x & 31u;
    const unsigned s = uq ? (unsigned)uq[blockIdx.y] : blockIdx.y, top = n_mats - 1u;
    const unsigned e = min((unsigned)ids[s], top);
    const bool in_a = lane < slots && min((unsigned)ids[lane], top) == e;
    const bool in_b = lane + 32u < slots && min((unsigned)ids[lane + 32u], top) == e;
    u64 m = (u64)__ballot_sync(0xffffffffu, in_a) | ((u64)__ballot_sync(0xffffffffu, in_b) << 32);
    if ((unsigned)(__ffsll((long long)m) - 1) != s) return;  // uniform over the block
    if constexpr (SG) {
        for (unsigned i = threadIdx.x; i < 512u; i += blockDim.x) tab[i] = iq3s_grid[i];
        __syncthreads();
    }
    const unsigned n0 = (blockIdx.x * (blockDim.x >> 5) + warp) * R;
    if (n0 >= N) return;
    const unsigned bpr = K >> 8, kb = K >> 5;
    const u64 rb = (u64)bpr * IqBlock<9>::B;
    const u8* row = qs + e * mat_qs + (u64)n0 * rb;
    const unsigned nr = min((unsigned)R, N - n0);
    while (m) {
        unsigned sl[P], xr[P], rc = 0u;
#pragma unroll
        for (int i = 0; i < P; ++i) {
            if (m) { sl[i] = (unsigned)(__ffsll((long long)m) - 1); m &= m - 1ull; rc = (unsigned)i + 1u; } else { sl[i] = sl[0]; }
            xr[i] = sl[i] / xdiv;
        }
        float acc[R][P];
#pragma unroll
        for (int r = 0; r < R; ++r)
#pragma unroll
            for (int i = 0; i < P; ++i) acc[r][i] = 0.0f;
        for (unsigned u = lane; u < 16u * bpr; u += 32u) {
            int4 xv[P];
            float dx[P];
#pragma unroll
            for (int i = 0; i < P; ++i) {
                xv[i] = (unsigned)i < rc ? __ldg(reinterpret_cast<const int4*>(xq + (u64)xr[i] * K + (u64)u * 16u)) : make_int4(0, 0, 0, 0);
                dx[i] = (unsigned)i < rc ? __ldg(xd + (u64)xr[i] * kb + (u >> 1)) : 0.0f;
            }
#pragma unroll
            for (int r = 0; r < R; ++r) {
                if ((unsigned)r < nr) {
                    int wq[4];
                    const float scale = u3s<SG, FAST>(row + r * rb + (u >> 4) * IqBlock<9>::B, (u >> 1) & 7u, u & 1u, wq, tab);
#pragma unroll
                    for (int i = 0; i < P; ++i) {
                        if ((unsigned)i < rc) {
                            int sm = __dp4a(wq[0], xv[i].x, 0);
                            sm = __dp4a(wq[1], xv[i].y, sm);
                            sm = __dp4a(wq[2], xv[i].z, sm);
                            sm = __dp4a(wq[3], xv[i].w, sm);
                            acc[r][i] = fmaf(scale * dx[i], (float)sm, acc[r][i]);
                        }
                    }
                }
            }
        }
#pragma unroll
        for (int r = 0; r < R; ++r)
#pragma unroll
            for (int i = 0; i < P; ++i) {
                if ((unsigned)i < rc) {
                    float a = acc[r][i];
                    for (int o = 16; o > 0; o >>= 1) a += __shfl_xor_sync(0xffffffffu, a, o);
                    if (lane == 0 && (unsigned)r < nr) y[(u64)sl[i] * N + n0 + r] = a;
                }
            }
    }
}


// Round 4: per-lane invariant offsets hoisted (lane j's units are j + L t + 32 k: g, h and the block in each 32-unit step do
// not change with k), FAST signs, and L lanes per row (32 / L rows a warp per row set): lane j keeps prod's per-lane chains of
// the virtual lanes v = j + L t (units v, v + 32, ...: the same fmaf order), and the reduction is prod's xor butterfly
// (offsets >= L inside the lane, < L by shuffles; IEEE adds commute), so every output keeps the deployed kernel's bits.
__device__ __forceinline__ float u3h(const u8* p, unsigned ob, unsigned oq, unsigned oqh, unsigned os, unsigned osc, unsigned scsh,
                                     unsigned qsh, int* wq) {
    const unsigned sb = __ldg(p + osc);
    const float scale = iq_f16(iq_u16(p, ob)) * (float)(1u + 2u * ((sb >> scsh) & 0xfu));
    const unsigned qhs = (unsigned)__ldg(p + oqh) >> qsh;
    const unsigned s2 = iq_u16(p, os);
    const unsigned qa = iq_u16(p, oq), qb = iq_u16(p, oq + 2u);
    const unsigned g1a = __ldg(iq3s_grid + ((qa & 0xffu) | ((qhs << 8) & 256u)));
    const unsigned g2a = __ldg(iq3s_grid + ((qa >> 8) | ((qhs << 7) & 256u)));
    const unsigned g1b = __ldg(iq3s_grid + ((qb & 0xffu) | ((qhs << 6) & 256u)));
    const unsigned g2b = __ldg(iq3s_grid + ((qb >> 8) | ((qhs << 5) & 256u)));
    const unsigned ta = (s2 & 0xffu) * 0x01010101u, tb = (s2 >> 8) * 0x01010101u;
    const unsigned la = (((ta & 0x08040201u) + 0x7f7f7f7fu) >> 7) & 0x01010101u, ha = (((ta & 0x80402010u) + 0x7f7f7f7fu) >> 7) & 0x01010101u;
    const unsigned lb = (((tb & 0x08040201u) + 0x7f7f7f7fu) >> 7) & 0x01010101u, hb = (((tb & 0x80402010u) + 0x7f7f7f7fu) >> 7) & 0x01010101u;
    wq[0] = (int)((g1a ^ (la * 0xffu)) + la);
    wq[1] = (int)((g2a ^ (ha * 0xffu)) + ha);
    wq[2] = (int)((g1b ^ (lb * 0xffu)) + lb);
    wq[3] = (int)((g2b ^ (hb * 0xffu)) + hb);
    return scale;
}

// grid (N / (8 (32 / L) R), slots); N % (8 (32 / L) R) == 0, K % 512 == 0.
template <int L, int R, int P, int MB>
__global__ void __launch_bounds__(256, MB) vdq3(const u8* __restrict__ qs, const signed char* __restrict__ xq, const float* __restrict__ xd,
                                                float* __restrict__ y, unsigned N, unsigned K, u64 mat_qs, unsigned xdiv,
                                                const int* __restrict__ ids, unsigned n_mats, unsigned slots, const int* __restrict__ uq) {
    constexpr int G = 32 / L, T = 32 / L;
    const unsigned warp = threadIdx.x >> 5, lane = threadIdx.x & 31u, j = lane % (unsigned)L, grp = lane / (unsigned)L;
    const unsigned s = uq ? (unsigned)uq[blockIdx.y] : blockIdx.y, top = n_mats - 1u;
    const unsigned e = min((unsigned)ids[s], top);
    const bool in_a = lane < slots && min((unsigned)ids[lane], top) == e;
    const bool in_b = lane + 32u < slots && min((unsigned)ids[lane + 32u], top) == e;
    u64 m = (u64)__ballot_sync(0xffffffffu, in_a) | ((u64)__ballot_sync(0xffffffffu, in_b) << 32);
    if ((unsigned)(__ffsll((long long)m) - 1) != s) return;
    const unsigned n0 = (blockIdx.x * 8u + warp) * (unsigned)(G * R) + grp * (unsigned)R;
    const unsigned bpr = K >> 8, kb = K >> 5, nk = bpr >> 1;
    const u64 rb = (u64)bpr * IqBlock<9>::B;
    const u8* row = qs + e * mat_qs + (u64)n0 * rb;
    unsigned ob[T], oq[T], oqh[T], os[T], osc[T], scsh[T], qsh[T];
#pragma unroll
    for (int t = 0; t < T; ++t) {
        const unsigned v = j + (unsigned)(L * t), g = (v >> 1) & 7u, h = v & 1u, base = (v >> 4) * IqBlock<9>::B;
        ob[t] = base; oq[t] = base + 2u + 8u * g + 4u * h; oqh[t] = base + 66u + g; os[t] = base + 74u + 4u * g + 2u * h;
        osc[t] = base + 106u + (g >> 1); scsh[t] = (g & 1u) * 4u; qsh[t] = 4u * h;
    }
    while (m) {
        unsigned sl[P], xr[P], rc = 0u;
#pragma unroll
        for (int i = 0; i < P; ++i) {
            if (m) { sl[i] = (unsigned)(__ffsll((long long)m) - 1); m &= m - 1ull; rc = (unsigned)i + 1u; } else { sl[i] = sl[0]; }
            xr[i] = sl[i] / xdiv;
        }
        float acc[T][R][P];
#pragma unroll
        for (int t = 0; t < T; ++t)
#pragma unroll
            for (int r = 0; r < R; ++r)
#pragma unroll
                for (int i = 0; i < P; ++i) acc[t][r][i] = 0.0f;
        for (unsigned k = 0; k < nk; ++k) {
            const u8* pk = row + (u64)k * (2u * IqBlock<9>::B);
#pragma unroll
            for (int t = 0; t < T; ++t) {
                const unsigned u = j + (unsigned)(L * t) + 32u * k;
                int4 xv[P];
                float dx[P];
#pragma unroll
                for (int i = 0; i < P; ++i) {
                    xv[i] = (unsigned)i < rc ? __ldg(reinterpret_cast<const int4*>(xq + (u64)xr[i] * K + (u64)u * 16u)) : make_int4(0, 0, 0, 0);
                    dx[i] = (unsigned)i < rc ? __ldg(xd + (u64)xr[i] * kb + (u >> 1)) : 0.0f;
                }
#pragma unroll
                for (int r = 0; r < R; ++r) {
                    int wq[4];
                    const float scale = u3h(pk + r * rb, ob[t], oq[t], oqh[t], os[t], osc[t], scsh[t], qsh[t], wq);
#pragma unroll
                    for (int i = 0; i < P; ++i) {
                        if ((unsigned)i < rc) {
                            int sm = __dp4a(wq[0], xv[i].x, 0);
                            sm = __dp4a(wq[1], xv[i].y, sm);
                            sm = __dp4a(wq[2], xv[i].z, sm);
                            sm = __dp4a(wq[3], xv[i].w, sm);
                            acc[t][r][i] = fmaf(scale * dx[i], (float)sm, acc[t][r][i]);
                        }
                    }
                }
            }
        }
#pragma unroll
        for (int r = 0; r < R; ++r)
#pragma unroll
            for (int i = 0; i < P; ++i) {
                if ((unsigned)i < rc) {
#pragma unroll
                    for (int st = T / 2; st > 0; st >>= 1)
#pragma unroll
                        for (int t = 0; t < T; ++t)
                            if ((t & st) == 0) acc[t][r][i] = acc[t][r][i] + acc[t + st][r][i];
                    float a = acc[0][r][i];
#pragma unroll
                    for (int o = L / 2; o > 0; o >>= 1) a += __shfl_xor_sync(0xffffffffu, a, o);
                    if (j == 0) y[(u64)sl[i] * N + n0 + r] = a;
                }
            }
    }
}

// Persistent form: block b walks items b, b + gridDim.x, ... of (distinct expert k, row block j), expert-major; the distinct
// experts' first slots come from one warp per block (slot l is a first occurrence when no slot j < l has its expert).
template <int R, int P, int MB>
__global__ void __launch_bounds__(256, MB) vdqp(const u8* __restrict__ qs, const signed char* __restrict__ xq, const float* __restrict__ xd,
                                                float* __restrict__ y, unsigned N, unsigned K, u64 mat_qs, unsigned xdiv,
                                                const int* __restrict__ ids, unsigned n_mats, unsigned slots, const int* __restrict__ uq_unused) {
    __shared__ unsigned char suq[64];
    __shared__ unsigned su;
    const unsigned warp = threadIdx.x >> 5, lane = threadIdx.x & 31u, top = n_mats - 1u;
    const unsigned ea = lane < slots ? min((unsigned)ids[lane], top) : 0xffffffffu;
    const unsigned eb = lane + 32u < slots ? min((unsigned)ids[lane + 32u], top) : 0xfffffffeu;
    if (warp == 0) {
        bool fa = lane < slots, fb = lane + 32u < slots;
        for (unsigned j = 0; j < 63u && j + 1u < slots; ++j) {
            const unsigned v = __shfl_sync(0xffffffffu, j < 32u ? ea : eb, j & 31u);
            fa &= !(lane > j && ea == v);
            fb &= !(lane + 32u > j && eb == v);
        }
        const unsigned ba = __ballot_sync(0xffffffffu, fa), bb = __ballot_sync(0xffffffffu, fb);
        if (fa) suq[__popc(ba & ((1u << lane) - 1u))] = (unsigned char)lane;
        if (fb) suq[__popc(ba) + __popc(bb & ((1u << lane) - 1u))] = (unsigned char)(lane + 32u);
        if (lane == 0) su = __popc(ba) + __popc(bb);
    }
    __syncthreads();
    const unsigned U = su, rpb = 8u * R, nrb = (N + rpb - 1u) / rpb;
    const unsigned bpr = K >> 8, kb = K >> 5;
    const u64 rb = (u64)bpr * IqBlock<9>::B;
    for (unsigned it = blockIdx.x; it < U * nrb; it += gridDim.x) {
        const unsigned k = it / nrb, j = it - k * nrb;
        const unsigned s = suq[k];
        const unsigned e = min((unsigned)ids[s], top);
        u64 m = (u64)__ballot_sync(0xffffffffu, ea == e) | ((u64)__ballot_sync(0xffffffffu, eb == e) << 32);
        const unsigned n0 = (j * 8u + warp) * R;
        if (n0 >= N) continue;
        const u8* row = qs + e * mat_qs + (u64)n0 * rb;
        const unsigned nr = min((unsigned)R, N - n0);
        while (m) {
            unsigned sl[P], xr[P], rc = 0u;
#pragma unroll
            for (int i = 0; i < P; ++i) {
                if (m) { sl[i] = (unsigned)(__ffsll((long long)m) - 1); m &= m - 1ull; rc = (unsigned)i + 1u; } else { sl[i] = sl[0]; }
                xr[i] = sl[i] / xdiv;
            }
            float acc[R][P];
#pragma unroll
            for (int r = 0; r < R; ++r)
#pragma unroll
                for (int i = 0; i < P; ++i) acc[r][i] = 0.0f;
            for (unsigned u = lane; u < 16u * bpr; u += 32u) {
                int4 xv[P];
                float dx[P];
#pragma unroll
                for (int i = 0; i < P; ++i) {
                    xv[i] = (unsigned)i < rc ? __ldg(reinterpret_cast<const int4*>(xq + (u64)xr[i] * K + (u64)u * 16u)) : make_int4(0, 0, 0, 0);
                    dx[i] = (unsigned)i < rc ? __ldg(xd + (u64)xr[i] * kb + (u >> 1)) : 0.0f;
                }
#pragma unroll
                for (int r = 0; r < R; ++r) {
                    if ((unsigned)r < nr) {
                        int wq[4];
                        const float scale = u3s<false>(row + r * rb + (u >> 4) * IqBlock<9>::B, (u >> 1) & 7u, u & 1u, wq, nullptr);
#pragma unroll
                        for (int i = 0; i < P; ++i) {
                            if ((unsigned)i < rc) {
                                int sm = __dp4a(wq[0], xv[i].x, 0);
                                sm = __dp4a(wq[1], xv[i].y, sm);
                                sm = __dp4a(wq[2], xv[i].z, sm);
                                sm = __dp4a(wq[3], xv[i].w, sm);
                                acc[r][i] = fmaf(scale * dx[i], (float)sm, acc[r][i]);
                            }
                        }
                    }
                }
            }
#pragma unroll
            for (int r = 0; r < R; ++r)
#pragma unroll
                for (int i = 0; i < P; ++i) {
                    if ((unsigned)i < rc) {
                        float a = acc[r][i];
                        for (int o = 16; o > 0; o >>= 1) a += __shfl_xor_sync(0xffffffffu, a, o);
                        if (lane == 0 && (unsigned)r < nr) y[(u64)sl[i] * N + n0 + r] = a;
                    }
                }
        }
    }
}

#define CK(x) do { cudaError_t err_ = (x); if (err_ != cudaSuccess) { printf("{\"error\":\"%s line %d\"}\n", cudaGetErrorString(err_), __LINE__); exit(1); } } while (0)
static const unsigned SETS = 40, LAYERS = 40, NE = 256, B9 = 110, SL = 64;
struct Mat { unsigned N, K; u64 mq; unsigned xdiv; signed char* xq; float* xd; u8* d[SETS]; };
typedef void (*KV)(const u8*, const signed char*, const float*, float*, unsigned, unsigned, u64, unsigned, const int*, unsigned, unsigned, const int*);
struct Var { const char* name; KV k; unsigned rpw; bool cmp; unsigned pg; };

static void fill(u8* h, size_t blocks, std::mt19937& g) {
    for (size_t b = 0; b < blocks; ++b) {
        u8* p = h + b * B9;
        for (unsigned i = 2; i < B9; ++i) p[i] = (u8)g();
        const __half d = __float2half(0.002f + 0.002f * (g() % 1000) / 1000.0f);
        memcpy(p, &d, 2);
    }
}

int main(int argc, char** argv) {
    const char* only = argc > 1 ? argv[1] : nullptr;
    std::mt19937 g(1234);
    Mat gu{1024, 2048, 0, 8, nullptr, nullptr, {}}, dn{2048, 512, 0, 1, nullptr, nullptr, {}};
    for (Mat* m : {&gu, &dn}) {
        m->mq = (u64)m->N * (m->K / 256) * B9;
        std::vector<u8> h(m->mq * NE);
        for (unsigned s = 0; s < SETS; ++s) { if (s < 8) fill(h.data(), (size_t)m->N * (m->K / 256) * NE, g); CK(cudaMalloc(&m->d[s], h.size())); CK(cudaMemcpy(m->d[s], h.data(), h.size(), cudaMemcpyHostToDevice)); }
    }
    float *x, *y, *yref;
    CK(cudaMalloc(&x, (size_t)SL * 2048 * 4)); CK(cudaMalloc(&y, (size_t)SL * 2048 * 4)); CK(cudaMalloc(&yref, (size_t)SL * 2048 * 4));
    { std::vector<float> hx((size_t)SL * 2048); std::normal_distribution<float> u(0.f, 1.f); for (auto& v : hx) v = u(g); CK(cudaMemcpy(x, hx.data(), hx.size() * 4, cudaMemcpyHostToDevice)); }
    cudaStream_t st; CK(cudaStreamCreateWithFlags(&st, cudaStreamNonBlocking));
    for (Mat* m : {&gu, &dn}) {
        CK(cudaMalloc(&m->xq, (size_t)SL * m->K)); CK(cudaMalloc(&m->xd, (size_t)SL * m->K / 32 * 4));
        const unsigned tb = SL * m->K / 32;
        astral_quantize_x_q8<<<(tb + 7) / 8, 256, 0, st>>>(x, m->xq, m->xd, nullptr, m->K, m->K, tb);
    }
    CK(cudaStreamSynchronize(st));
    const unsigned widths[4] = {1, 2, 4, 8}, pools[4] = {8, 20, 28, 44};
    std::vector<int*> ids[4], uqs[4];
    std::vector<unsigned> nu[4];
    double distinct[4] = {0, 0, 0, 0};
    for (int wi = 0; wi < 4; ++wi) {
        for (unsigned l = 0; l < LAYERS; ++l) {
            std::vector<int> all(NE); for (unsigned i = 0; i < NE; ++i) all[i] = i;
            std::shuffle(all.begin(), all.end(), g);
            std::vector<int> pool(all.begin(), all.begin() + pools[wi]), b, uq;
            for (unsigned r = 0; r < widths[wi]; ++r) { std::shuffle(pool.begin(), pool.end(), g); b.insert(b.end(), pool.begin(), pool.begin() + 8); }
            for (unsigned i = 0; i < b.size(); ++i) { bool first = true; for (unsigned j = 0; j < i; ++j) first &= b[j] != b[i]; if (first) uq.push_back((int)i); }
            distinct[wi] += uq.size(); nu[wi].push_back((unsigned)uq.size());
            int *di, *du; CK(cudaMalloc(&di, b.size() * 4)); CK(cudaMemcpy(di, b.data(), b.size() * 4, cudaMemcpyHostToDevice));
            CK(cudaMalloc(&du, uq.size() * 4)); CK(cudaMemcpy(du, uq.data(), uq.size() * 4, cudaMemcpyHostToDevice));
            ids[wi].push_back(di); uqs[wi].push_back(du);
        }
    }
    {
        unsigned h9[512]; CK(cudaMemcpyFromSymbol(h9, iq3s_grid, sizeof(h9)));
        unsigned h8[256]; CK(cudaMemcpyFromSymbol(h8, iq3xxs_grid, sizeof(h8)));
        unsigned z9 = 0, z8 = 0;
        for (unsigned v : h9) for (int j = 0; j < 4; ++j) z9 += ((v >> (8 * j)) & 0xffu) == 0u || ((v >> (8 * j)) & 0xffu) > 0x7fu;
        for (unsigned v : h8) for (int j = 0; j < 4; ++j) z8 += ((v >> (8 * j)) & 0xffu) == 0u || ((v >> (8 * j)) & 0xffu) > 0x7fu;
        printf("{\"test\":\"grid_bytes\",\"iq3s_zero_or_neg\":%u,\"iq3xxs_zero_or_neg\":%u}\n", z9, z8);
    }
    const double eb = (double)(gu.mq + dn.mq);
    printf("{\"test\":\"setup\",\"expert_bytes\":%.0f,\"distinct_per_layer\":[%.2f,%.2f,%.2f,%.2f]}\n", eb, distinct[0] / LAYERS, distinct[1] / LAYERS, distinct[2] / LAYERS, distinct[3] / LAYERS);
    Var vars[] = {
        {"prod", nullptr, 2, false, 0},
        {"f_r2p2", vdq<2, 2, false, 4, true>, 2, false, 0},
        {"f_r4p3", vdq<4, 3, false, 3, true>, 4, false, 0},
        {"h_L32_R2_P2", vdq3<32, 2, 2, 4>, 2, false, 0},
        {"h_L32_R2_P3", vdq3<32, 2, 3, 4>, 2, false, 0},
        {"h_L32_R4_P2", vdq3<32, 4, 2, 3>, 4, false, 0},
        {"h_L16_R1_P2", vdq3<16, 1, 2, 4>, 2, false, 0},
        {"h_L16_R2_P2", vdq3<16, 2, 2, 3>, 4, false, 0},
        {"h_L8_R1_P2", vdq3<8, 1, 2, 4>, 4, false, 0},
        {"h_L8_R1_P3", vdq3<8, 1, 3, 3>, 4, false, 0},
        {"h_L8_R2_P2", vdq3<8, 2, 2, 3>, 8, false, 0},
        {"h_L4_R1_P2", vdq3<4, 1, 2, 3>, 8, false, 0},
        {"h_L16_R1_P3", vdq3<16, 1, 3, 4>, 2, false, 0},
    };
    auto launch = [&](const Var& v, Mat* m, const u8* q, int wi, unsigned l, float* out) {
        const unsigned slots = 8 * widths[wi], rpb = 8 * v.rpw;
        dim3 grid(v.pg ? v.pg : (m->N + rpb - 1) / rpb, v.pg ? 1 : (v.cmp ? nu[wi][l] : slots));
        if (!v.k) astral_gemv_iq3_s_dq<<<grid, 256, 0, st>>>(q, m->xq, m->xd, out, m->N, m->K, m->mq, m->xdiv, ids[wi][l], nullptr, NE, slots);
        else v.k<<<grid, 256, 0, st>>>(q, m->xq, m->xd, out, m->N, m->K, m->mq, m->xdiv, ids[wi][l], NE, slots, v.cmp ? uqs[wi][l] : nullptr);
    };
    std::vector<float> ha((size_t)SL * 2048), hb((size_t)SL * 2048);
    const bool once = argc > 2 && !strcmp(argv[2], "once");
    for (int wi = once ? 3 : 0; wi < 4; ++wi) {
        const unsigned slots = 8 * widths[wi];
        for (const Var& v : vars) {
            if (only && strcmp(only, "all") && !strstr(v.name, only) && strcmp(v.name, "prod")) continue;
            size_t diff = 0;
            for (Mat* m : {&gu, &dn}) for (unsigned l : {3u, 17u}) {
                CK(cudaMemsetAsync(yref, 0, (size_t)SL * 2048 * 4, st)); CK(cudaMemsetAsync(y, 0xff, (size_t)SL * 2048 * 4, st));
                launch(vars[0], m, m->d[l % SETS], wi, l, yref);
                launch(v, m, m->d[l % SETS], wi, l, y);
                CK(cudaStreamSynchronize(st)); CK(cudaGetLastError());
                CK(cudaMemcpy(ha.data(), yref, (size_t)slots * m->N * 4, cudaMemcpyDeviceToHost));
                CK(cudaMemcpy(hb.data(), y, (size_t)slots * m->N * 4, cudaMemcpyDeviceToHost));
                diff += memcmp(ha.data(), hb.data(), (size_t)slots * m->N * 4) != 0;
            }
            if (once) { printf("{\"test\":\"once\",\"var\":\"%s\",\"mismatch_cases\":%zu}\n", v.name, diff); continue; }
            double t[3];
            for (int which = 0; which < 3; ++which) {
                cudaGraph_t gr; cudaGraphExec_t ge;
                CK(cudaStreamBeginCapture(st, cudaStreamCaptureModeThreadLocal));
                for (unsigned l = 0; l < LAYERS; ++l) {
                    if (which != 2) launch(v, &gu, gu.d[l % SETS], wi, l, y);
                    if (which != 1) launch(v, &dn, dn.d[l % SETS], wi, l, y);
                }
                CK(cudaStreamEndCapture(st, &gr)); CK(cudaGraphInstantiate(&ge, gr, 0));
                cudaEvent_t e0, e1; cudaEventCreate(&e0); cudaEventCreate(&e1);
                std::vector<float> ms_v;
                for (int r = 0; r < 43; ++r) {
                    cudaEventRecord(e0, st); cudaGraphLaunch(ge, st); cudaEventRecord(e1, st); cudaEventSynchronize(e1);
                    float ms; cudaEventElapsedTime(&ms, e0, e1); if (r >= 3) ms_v.push_back(ms);
                }
                std::sort(ms_v.begin(), ms_v.end());
                t[which] = ms_v[ms_v.size() / 2];
                CK(cudaGetLastError());
                cudaGraphExecDestroy(ge); cudaGraphDestroy(gr); cudaEventDestroy(e0); cudaEventDestroy(e1);
            }
            printf("{\"test\":\"iqdq\",\"w\":%u,\"var\":\"%s\",\"mismatch_cases\":%zu,\"med_ms_40\":%.4f,\"gu_ms\":%.4f,\"dn_ms\":%.4f,\"gbs\":%.1f}\n",
                   widths[wi], v.name, diff, t[0], t[1], t[2], distinct[wi] * eb / t[0] / 1e6);
            fflush(stdout);
        }
    }
    return 0;
}
