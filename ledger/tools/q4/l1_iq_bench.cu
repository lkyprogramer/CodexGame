// L1 microbench (v3.0.421): routed-expert IQ GEMV variants on the deployed shapes (gate_up N 1024 K 2048, down N 2048 K 512,
// 256 experts, IQ3_S), against the fork's kernels compiled from gemv.cu in the same unit. Bit-exactness of every new variant
// against astral_gemv_iq3_s (per row) / astral_gemv_iq3_s_grouped, then the time of 40 layers (gate_up + down each) in one CUDA
// graph: w=1 (8 slots, decode) and w=8 (64 slots, about 36 distinct experts a layer). 8 weight sets cycled so no layer reuses
// the previous layers' experts from L2. nvcc -O3 -arch=sm_89 -I <kernels-src/cu> l1_iq_bench.cu
#include "gemv.cu"
#include <cstdio>
#include <cstdlib>
#include <vector>
#include <cstring>
#include <algorithm>
#include <random>

// ---- new variants -------------------------------------------------------------------------------------------------------
// IQ3_S unit with the grid read from shared memory (the same values as iq_unit<9>).
__device__ __forceinline__ float iq3s_unit_s(const u8* b, unsigned g, unsigned h, float* w, const unsigned* __restrict__ gs) {
    const unsigned sb = __ldg(b + 106u + (g >> 1));
    const float scale = iq_f16(iq_u16(b, 0)) * (float)(1u + 2u * ((g & 1u) ? sb >> 4 : sb & 0xfu));
    const unsigned qh = __ldg(b + 66u + g);
    const unsigned s2 = iq_u16(b, 74u + 4u * g + 2u * h);
#pragma unroll
    for (unsigned l = 2u * h, i = 0; i < 2; ++l, ++i) {
        const unsigned q2 = iq_u16(b, 2u + 8u * g + 2u * l);
        const unsigned i1 = (q2 & 0xffu) | ((qh << (8u - 2u * l)) & 256u);
        const unsigned i2 = (q2 >> 8) | ((qh << (7u - 2u * l)) & 256u);
        const u64 g1 = gs[i1], g2 = gs[i2];
        const unsigned signs = (s2 >> (8u * i)) & 0xffu;
#pragma unroll
        for (unsigned j = 0; j < 4; ++j) {
            w[8u * i + j] = iq_gs(g1, j, signs, j);
            w[8u * i + j + 4u] = iq_gs(g2, j, signs, j + 4u);
        }
    }
    return scale;
}
template <bool S>
__device__ __forceinline__ float unit9(const u8* b, unsigned g, unsigned h, float* w, const unsigned* gs) {
    if constexpr (S) return iq3s_unit_s(b, g, h, w, gs); else return iq_unit<9>(b, g, h, w);
}

// R rows per warp, one slot; MB min blocks per SM; S: grid in shared memory. Per output the arithmetic of gemv_iq.
template <int R, int MB, bool S>
__global__ void __launch_bounds__(256, MB) iq_mr(const u8* __restrict__ qs, const u8* __restrict__ aux, const float* __restrict__ x, float* __restrict__ y,
                                                 unsigned N, unsigned K, u64 mat_qs, u64 mat_aux, unsigned x_stride, const int* __restrict__ ids,
                                                 const float* __restrict__ mat_scale, unsigned n_mats) {
    __shared__ unsigned gs[S ? 512 : 1];
    if constexpr (S) { for (unsigned i = threadIdx.x; i < 512u; i += blockDim.x) gs[i] = iq3s_grid[i]; __syncthreads(); }
    const unsigned warp = threadIdx.x >> 5, lane = threadIdx.x & 31u;
    const unsigned n0 = (blockIdx.x * (blockDim.x >> 5) + warp) * R;
    if (n0 >= N) return;
    const unsigned s = blockIdx.y;
    const unsigned e = ids ? min((unsigned)ids[s], n_mats - 1u) : s;
    const float* xs = x + (u64)s * x_stride;
    const unsigned bpr = K >> 8;
    const u64 rb = (u64)bpr * IqBlock<9>::B;
    const u8* row = qs + e * mat_qs + (u64)n0 * rb;
    const unsigned nr = min((unsigned)R, N - n0);
    float acc[R];
#pragma unroll
    for (int r = 0; r < R; ++r) acc[r] = 0.0f;
#pragma unroll 2
    for (unsigned u = lane; u < 16u * bpr; u += 32u) {
        const float4* xb = reinterpret_cast<const float4*>(xs + (u64)u * 16u);
        const float4 v[4] = {__ldg(xb), __ldg(xb + 1), __ldg(xb + 2), __ldg(xb + 3)};
#pragma unroll
        for (int r = 0; r < R; ++r) {
            if ((unsigned)r < nr) {
                float w[16];
                const float scale = unit9<S>(row + r * rb + (u >> 4) * IqBlock<9>::B, (u >> 1) & 7u, u & 1u, w, gs);
                float p = 0.0f;
#pragma unroll
                for (unsigned q = 0; q < 4; ++q) {
                    p = fmaf(w[4u * q], v[q].x, p); p = fmaf(w[4u * q + 1u], v[q].y, p); p = fmaf(w[4u * q + 2u], v[q].z, p); p = fmaf(w[4u * q + 3u], v[q].w, p);
                }
                acc[r] = fmaf(scale, p, acc[r]);
            }
        }
    }
#pragma unroll
    for (int r = 0; r < R; ++r) {
        float a = acc[r];
        for (int o = 16; o > 0; o >>= 1) a += __shfl_xor_sync(0xffffffffu, a, o);
        if (lane == 0 && (unsigned)r < nr) y[(u64)s * N + n0 + r] = mat_scale ? a * mat_scale[e] : a;
    }
}

// R rows per warp, the slots of one expert in passes of 4 (as iq_slots4); MB, S as above.
template <int R, int MB, bool S>
__global__ void __launch_bounds__(256, MB) iq_mr_grouped(const u8* __restrict__ qs, const u8* __restrict__ aux, const float* __restrict__ x, float* __restrict__ y,
                                                         unsigned N, unsigned K, u64 mat_qs, u64 mat_aux, unsigned x_stride, const int* __restrict__ ids,
                                                         const float* __restrict__ mat_scale, unsigned n_mats, unsigned slots) {
    __shared__ unsigned gs[S ? 512 : 1];
    if constexpr (S) { for (unsigned i = threadIdx.x; i < 512u; i += blockDim.x) gs[i] = iq3s_grid[i]; __syncthreads(); }
    const unsigned warp = threadIdx.x >> 5, lane = threadIdx.x & 31u;
    const unsigned n0 = (blockIdx.x * (blockDim.x >> 5) + warp) * R;
    if (n0 >= N) return;
    const unsigned s = blockIdx.y, top = n_mats - 1u;
    const unsigned e = min((unsigned)ids[s], top);
    const bool in_a = lane < slots && min((unsigned)ids[lane], top) == e;
    const bool in_b = lane + 32u < slots && min((unsigned)ids[lane + 32u], top) == e;
    u64 m = (u64)__ballot_sync(0xffffffffu, in_a) | ((u64)__ballot_sync(0xffffffffu, in_b) << 32);
    if ((unsigned)(__ffsll((long long)m) - 1) != s) return;
    const unsigned bpr = K >> 8;
    const u64 rb = (u64)bpr * IqBlock<9>::B;
    const u8* row = qs + e * mat_qs + (u64)n0 * rb;
    const unsigned nr = min((unsigned)R, N - n0);
    while (m) {
        unsigned sl[4], rc = 0u;
#pragma unroll
        for (int i = 0; i < 4; ++i) {
            if (m) { sl[i] = (unsigned)(__ffsll((long long)m) - 1); m &= m - 1ull; rc = (unsigned)i + 1u; } else { sl[i] = sl[0]; }
        }
        float acc[R][4];
#pragma unroll
        for (int r = 0; r < R; ++r)
#pragma unroll
            for (int i = 0; i < 4; ++i) acc[r][i] = 0.0f;
        for (unsigned u = lane; u < 16u * bpr; u += 32u) {
#pragma unroll
            for (int r = 0; r < R; ++r) {
                if ((unsigned)r < nr) {
                    float w[16];
                    const float scale = unit9<S>(row + r * rb + (u >> 4) * IqBlock<9>::B, (u >> 1) & 7u, u & 1u, w, gs);
#pragma unroll
                    for (int i = 0; i < 4; ++i) {
                        if ((unsigned)i < rc) {
                            const float4* xb = reinterpret_cast<const float4*>(x + (u64)sl[i] * x_stride + (u64)u * 16u);
                            float p = 0.0f;
#pragma unroll
                            for (unsigned q = 0; q < 4; ++q) {
                                const float4 v = __ldg(xb + q);
                                p = fmaf(w[4u * q], v.x, p); p = fmaf(w[4u * q + 1u], v.y, p); p = fmaf(w[4u * q + 2u], v.z, p); p = fmaf(w[4u * q + 3u], v.w, p);
                            }
                            acc[r][i] = fmaf(scale, p, acc[r][i]);
                        }
                    }
                }
            }
        }
#pragma unroll
        for (int r = 0; r < R; ++r)
#pragma unroll
            for (int i = 0; i < 4; ++i) {
                if ((unsigned)i < rc) {
                    float a = acc[r][i];
                    for (int o = 16; o > 0; o >>= 1) a += __shfl_xor_sync(0xffffffffu, a, o);
                    if (lane == 0 && (unsigned)r < nr) y[(u64)sl[i] * N + n0 + r] = mat_scale ? a * mat_scale[e] : a;
                }
            }
    }
}


// x for up to P slots in registers, reused across the R rows of the warp; passes of P slots (iq_slots4 is P = 4, R = 1).
template <int R, int MB, int P>
__global__ void __launch_bounds__(256, MB) iq_mrx(const u8* __restrict__ qs, const u8* __restrict__ aux, const float* __restrict__ x, float* __restrict__ y,
                                                  unsigned N, unsigned K, u64 mat_qs, u64 mat_aux, unsigned x_stride, const int* __restrict__ ids,
                                                  const float* __restrict__ mat_scale, unsigned n_mats, unsigned slots) {
    const unsigned warp = threadIdx.x >> 5, lane = threadIdx.x & 31u;
    const unsigned n0 = (blockIdx.x * (blockDim.x >> 5) + warp) * R;
    if (n0 >= N) return;
    const unsigned s = blockIdx.y, top = n_mats - 1u;
    const unsigned e = min((unsigned)ids[s], top);
    const bool in_a = lane < slots && min((unsigned)ids[lane], top) == e;
    const bool in_b = lane + 32u < slots && min((unsigned)ids[lane + 32u], top) == e;
    u64 m = (u64)__ballot_sync(0xffffffffu, in_a) | ((u64)__ballot_sync(0xffffffffu, in_b) << 32);
    if ((unsigned)(__ffsll((long long)m) - 1) != s) return;
    const unsigned bpr = K >> 8;
    const u64 rb = (u64)bpr * IqBlock<9>::B;
    const u8* row = qs + e * mat_qs + (u64)n0 * rb;
    const unsigned nr = min((unsigned)R, N - n0);
    while (m) {
        unsigned sl[P], rc = 0u;
#pragma unroll
        for (int i = 0; i < P; ++i) {
            if (m) { sl[i] = (unsigned)(__ffsll((long long)m) - 1); m &= m - 1ull; rc = (unsigned)i + 1u; } else { sl[i] = sl[0]; }
        }
        float acc[R][P];
#pragma unroll
        for (int r = 0; r < R; ++r)
#pragma unroll
            for (int i = 0; i < P; ++i) acc[r][i] = 0.0f;
        for (unsigned u = lane; u < 16u * bpr; u += 32u) {
            float4 v[P][4];
#pragma unroll
            for (int i = 0; i < P; ++i) {
                const float4* xb = reinterpret_cast<const float4*>(x + (u64)sl[i] * x_stride + (u64)u * 16u);
#pragma unroll
                for (int q = 0; q < 4; ++q) v[i][q] = (unsigned)i < rc ? __ldg(xb + q) : make_float4(0.f, 0.f, 0.f, 0.f);
            }
#pragma unroll
            for (int r = 0; r < R; ++r) {
                if ((unsigned)r < nr) {
                    float w[16];
                    const float scale = iq_unit<9>(row + r * rb + (u >> 4) * IqBlock<9>::B, (u >> 1) & 7u, u & 1u, w);
#pragma unroll
                    for (int i = 0; i < P; ++i) {
                        if ((unsigned)i < rc) {
                            float p = 0.0f;
#pragma unroll
                            for (unsigned q = 0; q < 4; ++q) {
                                p = fmaf(w[4u * q], v[i][q].x, p); p = fmaf(w[4u * q + 1u], v[i][q].y, p); p = fmaf(w[4u * q + 2u], v[i][q].z, p); p = fmaf(w[4u * q + 3u], v[i][q].w, p);
                            }
                            acc[r][i] = fmaf(scale, p, acc[r][i]);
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
                    if (lane == 0 && (unsigned)r < nr) y[(u64)sl[i] * N + n0 + r] = mat_scale ? a * mat_scale[e] : a;
                }
            }
    }
}

// x of up to 4 slots staged per pass in shared memory, float4 (u, q) at u * 4 + (q ^ ((u >> 1) & 3)) so a warp's
// float4 reads of one q are bank-conflict free; R rows per warp; SG: grid table in shared memory. Block-uniform exits only.
template <int R, int MB, bool SG>
__global__ void __launch_bounds__(256, MB) iq_sm(const u8* __restrict__ qs, const u8* __restrict__ aux, const float* __restrict__ x, float* __restrict__ y,
                                                 unsigned N, unsigned K, u64 mat_qs, u64 mat_aux, unsigned x_stride, const int* __restrict__ ids,
                                                 const float* __restrict__ mat_scale, unsigned n_mats, unsigned slots) {
    extern __shared__ float4 xsm[];
    __shared__ unsigned gs[SG ? 512 : 1];
    const unsigned warp = threadIdx.x >> 5, lane = threadIdx.x & 31u;
    const unsigned s = blockIdx.y, top = n_mats - 1u;
    const unsigned e = min((unsigned)ids[s], top);
    const bool in_a = lane < slots && min((unsigned)ids[lane], top) == e;
    const bool in_b = lane + 32u < slots && min((unsigned)ids[lane + 32u], top) == e;
    u64 m = (u64)__ballot_sync(0xffffffffu, in_a) | ((u64)__ballot_sync(0xffffffffu, in_b) << 32);
    if ((unsigned)(__ffsll((long long)m) - 1) != s) return;  // the same for every warp of the block
    if constexpr (SG) { for (unsigned i = threadIdx.x; i < 512u; i += blockDim.x) gs[i] = iq3s_grid[i]; }
    const unsigned n0 = (blockIdx.x * (blockDim.x >> 5) + warp) * R;
    const bool live = n0 < N;
    const unsigned bpr = K >> 8, K4 = K >> 2;
    const u64 rb = (u64)bpr * IqBlock<9>::B;
    const u8* row = qs + e * mat_qs + (u64)n0 * rb;
    const unsigned nr = live ? min((unsigned)R, N - n0) : 0u;
    while (m) {
        unsigned sl[4], rc = 0u;
#pragma unroll
        for (int i = 0; i < 4; ++i) {
            if (m) { sl[i] = (unsigned)(__ffsll((long long)m) - 1); m &= m - 1ull; rc = (unsigned)i + 1u; } else { sl[i] = sl[0]; }
        }
        __syncthreads();
        for (unsigned i = 0; i < rc; ++i) {
            const float4* xg = reinterpret_cast<const float4*>(x + (u64)sl[i] * x_stride);
            for (unsigned f = threadIdx.x; f < K4; f += blockDim.x) {
                const unsigned uu = f >> 2;
                xsm[i * K4 + uu * 4u + ((f & 3u) ^ ((uu >> 1) & 3u))] = __ldg(xg + f);
            }
        }
        __syncthreads();
        if (live) {
            float acc[R][4];
#pragma unroll
            for (int r = 0; r < R; ++r)
#pragma unroll
                for (int i = 0; i < 4; ++i) acc[r][i] = 0.0f;
            for (unsigned u = lane; u < 16u * bpr; u += 32u) {
                const unsigned sw = (u >> 1) & 3u;
#pragma unroll
                for (int r = 0; r < R; ++r) {
                    if ((unsigned)r < nr) {
                        float w[16];
                        const float scale = unit9<SG>(row + r * rb + (u >> 4) * IqBlock<9>::B, (u >> 1) & 7u, u & 1u, w, gs);
#pragma unroll
                        for (int i = 0; i < 4; ++i) {
                            if ((unsigned)i < rc) {
                                const float4* xb = xsm + i * K4 + u * 4u;
                                float p = 0.0f;
#pragma unroll
                                for (unsigned q = 0; q < 4; ++q) {
                                    const float4 v = xb[q ^ sw];
                                    p = fmaf(w[4u * q], v.x, p); p = fmaf(w[4u * q + 1u], v.y, p); p = fmaf(w[4u * q + 2u], v.z, p); p = fmaf(w[4u * q + 3u], v.w, p);
                                }
                                acc[r][i] = fmaf(scale, p, acc[r][i]);
                            }
                        }
                    }
                }
            }
#pragma unroll
            for (int r = 0; r < R; ++r)
#pragma unroll
                for (int i = 0; i < 4; ++i) {
                    if ((unsigned)i < rc) {
                        float a = acc[r][i];
                        for (int o = 16; o > 0; o >>= 1) a += __shfl_xor_sync(0xffffffffu, a, o);
                        if (lane == 0 && (unsigned)r < nr) y[(u64)sl[i] * N + n0 + r] = mat_scale ? a * mat_scale[e] : a;
                    }
                }
        }
    }
}

// ---- harness ------------------------------------------------------------------------------------------------------------
#define CK(x) do { cudaError_t err_ = (x); if (err_ != cudaSuccess) { printf("{\"error\":\"%s line %d\"}\n", cudaGetErrorString(err_), __LINE__); exit(1); } } while (0)
static const unsigned SETS = 8, LAYERS = 40, NE = 256, B9 = 110;
struct Mat { unsigned N, K; u64 mq; u8* d[SETS]; };
typedef void (*KRow)(const u8*, const u8*, const float*, float*, unsigned, unsigned, u64, u64, unsigned, const int*, const float*, unsigned);
typedef void (*KGrp)(const u8*, const u8*, const float*, float*, unsigned, unsigned, u64, u64, unsigned, const int*, const float*, unsigned, unsigned);
struct Var { const char* name; KRow row; KGrp grp; unsigned rows_per_warp; unsigned smem_slots; };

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
    const unsigned wonly = argc > 2 ? (unsigned)atoi(argv[2]) : 0u;
    std::mt19937 g(1234);
    Mat gu{1024, 2048, 0, {}}, dn{2048, 512, 0, {}};
    for (Mat* m : {&gu, &dn}) {
        m->mq = (u64)m->N * (m->K / 256) * B9;
        std::vector<u8> h(m->mq * NE);
        for (unsigned s = 0; s < SETS; ++s) { fill(h.data(), (size_t)m->N * (m->K / 256) * NE, g); CK(cudaMalloc(&m->d[s], h.size())); CK(cudaMemcpy(m->d[s], h.data(), h.size(), cudaMemcpyHostToDevice)); }
    }
    const unsigned SL = 64;
    float *x, *y, *yref;
    CK(cudaMalloc(&x, (size_t)SL * 2048 * 4)); CK(cudaMalloc(&y, (size_t)SL * 2048 * 4)); CK(cudaMalloc(&yref, (size_t)SL * 2048 * 4));
    { std::vector<float> hx((size_t)SL * 2048); std::uniform_real_distribution<float> u(-1.f, 1.f); for (auto& v : hx) v = u(g); CK(cudaMemcpy(x, hx.data(), hx.size() * 4, cudaMemcpyHostToDevice)); }
    const unsigned widths[4] = {1, 2, 4, 8}, pools[4] = {8, 26, 34, 46};
    std::vector<int*> ids[4];
    double distinct[4] = {0, 0, 0, 0};
    for (int wi = 0; wi < 4; ++wi) {
        ids[wi].resize(LAYERS);
        for (unsigned l = 0; l < LAYERS; ++l) {
            std::vector<int> all(NE); for (unsigned i = 0; i < NE; ++i) all[i] = i;
            std::shuffle(all.begin(), all.end(), g);
            std::vector<int> pool(all.begin(), all.begin() + pools[wi]), b;
            for (unsigned r = 0; r < widths[wi]; ++r) { std::shuffle(pool.begin(), pool.end(), g); b.insert(b.end(), pool.begin(), pool.begin() + 8); }
            std::vector<int> u2 = b; std::sort(u2.begin(), u2.end()); distinct[wi] += std::unique(u2.begin(), u2.end()) - u2.begin();
            CK(cudaMalloc(&ids[wi][l], b.size() * 4)); CK(cudaMemcpy(ids[wi][l], b.data(), b.size() * 4, cudaMemcpyHostToDevice));
        }
    }
    const double eb = (double)(gu.mq + dn.mq);
    printf("{\"test\":\"setup\",\"expert_bytes\":%.0f,\"distinct_per_layer\":[%.2f,%.2f,%.2f,%.2f]}\n", eb, distinct[0] / LAYERS, distinct[1] / LAYERS, distinct[2] / LAYERS, distinct[3] / LAYERS);
    cudaStream_t st; CK(cudaStreamCreateWithFlags(&st, cudaStreamNonBlocking));
    Var vars[] = {
        {"orig_row", astral_gemv_iq3_s, nullptr, 1, 0},
        {"orig_grouped", nullptr, astral_gemv_iq3_s_grouped, 1, 0},
        {"mr_r2_mb3", nullptr, iq_mr_grouped<2, 3, false>, 2, 0},
        {"mrx_r2_mb2_p4", nullptr, iq_mrx<2, 2, 4>, 2, 0},
        {"mrx_r4_mb2_p4", nullptr, iq_mrx<4, 2, 4>, 4, 0},
        {"mrx_r2_mb3_p2", nullptr, iq_mrx<2, 3, 2>, 2, 0},
        {"mrx_r4_mb3_p2", nullptr, iq_mrx<4, 3, 2>, 4, 0},
        {"mrx_r2_mb4_p2", nullptr, iq_mrx<2, 4, 2>, 2, 0},
        {"mrx_r2_mb4_p1", nullptr, iq_mrx<2, 4, 1>, 2, 0},
        {"sm_r1_mb4", nullptr, iq_sm<1, 4, false>, 1, 4},
        {"sm_r2_mb3", nullptr, iq_sm<2, 3, false>, 2, 4},
        {"sm_r2_mb4", nullptr, iq_sm<2, 4, false>, 2, 4},
        {"sm_r2_mb4_g", nullptr, iq_sm<2, 4, true>, 2, 4},
        {"sm_r4_mb3", nullptr, iq_sm<4, 3, false>, 4, 4},
        {"sm_r4_mb3_g", nullptr, iq_sm<4, 3, true>, 4, 4},
    };
    for (const Var& v : vars) if (v.smem_slots) CK(cudaFuncSetAttribute(v.grp, cudaFuncAttributeMaxDynamicSharedMemorySize, 4 * 2048 * 4));
    auto launch = [&](const Var& v, Mat* m, const u8* q, const int* id, unsigned slots, float* out) {
        const unsigned rpb = 8 * v.rows_per_warp;
        dim3 grid((m->N + rpb - 1) / rpb, slots);
        if (v.grp) v.grp<<<grid, 256, v.smem_slots * m->K * 4, st>>>(q, nullptr, x, out, m->N, m->K, m->mq, 0, m->K, id, nullptr, NE, slots);
        else v.row<<<grid, 256, 0, st>>>(q, nullptr, x, out, m->N, m->K, m->mq, 0, m->K, id, nullptr, NE);
    };
    std::vector<float> ha((size_t)SL * 2048), hb((size_t)SL * 2048);
    for (int wi = 0; wi < 4; ++wi) {
        const unsigned slots = 8 * widths[wi];
        if (wonly && widths[wi] != wonly) continue;
        for (const Var& v : vars) {
            if (only && !strstr(v.name, only) && strcmp(v.name, "orig_grouped")) continue;
            bool same = true;
            for (int which = 0; which < 2; ++which) {
                Mat* m = which ? &dn : &gu;
                CK(cudaMemsetAsync(yref, 0, (size_t)SL * 2048 * 4, st)); CK(cudaMemsetAsync(y, 0, (size_t)SL * 2048 * 4, st));
                launch(vars[0], m, m->d[3], ids[wi][3], slots, yref);
                launch(v, m, m->d[3], ids[wi][3], slots, y);
                CK(cudaStreamSynchronize(st)); CK(cudaGetLastError());
                CK(cudaMemcpy(ha.data(), yref, (size_t)slots * m->N * 4, cudaMemcpyDeviceToHost));
                CK(cudaMemcpy(hb.data(), y, (size_t)slots * m->N * 4, cudaMemcpyDeviceToHost));
                if (memcmp(ha.data(), hb.data(), (size_t)slots * m->N * 4) != 0) same = false;
            }
            cudaGraph_t gr; cudaGraphExec_t ge;
            CK(cudaStreamBeginCapture(st, cudaStreamCaptureModeThreadLocal));
            for (unsigned l = 0; l < LAYERS; ++l) for (Mat* m : {&gu, &dn}) launch(v, m, m->d[l % SETS], ids[wi][l], slots, y);
            CK(cudaStreamEndCapture(st, &gr)); CK(cudaGraphInstantiate(&ge, gr, 0));
            cudaEvent_t e0, e1; cudaEventCreate(&e0); cudaEventCreate(&e1);
            float best = 1e30f, sum = 0.f;
            for (int r = 0; r < 33; ++r) {
                cudaEventRecord(e0, st); cudaGraphLaunch(ge, st); cudaEventRecord(e1, st); cudaEventSynchronize(e1);
                float ms; cudaEventElapsedTime(&ms, e0, e1); if (r >= 3) { sum += ms; if (ms < best) best = ms; }
            }
            CK(cudaGetLastError());
            const double bytes = distinct[wi] * eb;
            printf("{\"test\":\"iq\",\"w\":%u,\"var\":\"%s\",\"bit_equal\":%s,\"ms_40_layers\":%.4f,\"mean_ms\":%.4f,\"gbs\":%.1f}\n", widths[wi], v.name, same ? "true" : "false", best, sum / 30, bytes / best / 1e6);
            fflush(stdout);
            cudaGraphExecDestroy(ge); cudaGraphDestroy(gr);
        }
    }
    return 0;
}
