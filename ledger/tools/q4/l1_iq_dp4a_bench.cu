// L1 microbench (v3.0.422): B-class int8-activation (dp4a) routed-expert IQ3_S GEMV against the deployed exact kernels
// (astral_gemv_iq3_s_mrx*, ASTRAL_Q4_IQ_MRX) on the deployed shapes (gate_up N 1024 K 2048, down N 2048 K 512, 256 experts):
// x quantized per 32 values by astral_quantize_x_q8 (the prefill s8 path's activations), weights decoded to int8 grid words
// with their signs, 4 dp4a per 16 weights. Error against the exact output, then 40 layers in one CUDA graph at w = 1, 2, 4, 8
// (8..64 slots), with and without the quantize launch per GEMV. nvcc -O3 -arch=sm_89 -I <kernels-src/cu> l1_iq_dp4a_bench.cu
#include "gemv.cu"
#include <cstdio>
#include <cstdlib>
#include <vector>
#include <cstring>
#include <cmath>
#include <algorithm>
#include <random>

// The 16 weights of half h of 32-element group g of IQ3_S block b as 4 words of int8 (signs applied); returns the scale.
__device__ __forceinline__ float iq3s_unit_q(const u8* b, unsigned g, unsigned h, int* wq) {
    const unsigned sb = __ldg(b + 106u + (g >> 1));
    const float scale = iq_f16(iq_u16(b, 0)) * (float)(1u + 2u * ((g & 1u) ? sb >> 4 : sb & 0xfu));
    const unsigned qh = __ldg(b + 66u + g);
    const unsigned s2 = iq_u16(b, 74u + 4u * g + 2u * h);
#pragma unroll
    for (unsigned l = 2u * h, i = 0; i < 2; ++l, ++i) {
        const unsigned q2 = iq_u16(b, 2u + 8u * g + 2u * l);
        const unsigned i1 = (q2 & 0xffu) | ((qh << (8u - 2u * l)) & 256u);
        const unsigned i2 = (q2 >> 8) | ((qh << (7u - 2u * l)) & 256u);
        const unsigned g1 = (unsigned)__ldg(iq3s_grid + i1), g2 = (unsigned)__ldg(iq3s_grid + i2);
        const unsigned signs = (s2 >> (8u * i)) & 0xffu;
        const unsigned m1 = __vcmpne4(((signs & 0xfu) * 0x01010101u) & 0x08040201u, 0u);
        const unsigned m2 = __vcmpne4(((signs >> 4) * 0x01010101u) & 0x08040201u, 0u);
        wq[2u * i] = (int)__vsub4(g1 ^ m1, m1);
        wq[2u * i + 1u] = (int)__vsub4(g2 ^ m2, m2);
    }
    return scale;
}

// R rows per warp, the slots of one expert in passes of P (as iq_mrx); x as int8 (xq [slot][K]) and per-32 scales (xd).
template <int R, int MB, int P>
__global__ void __launch_bounds__(256, MB) iq_dq(const u8* __restrict__ qs, const signed char* __restrict__ xq, const float* __restrict__ xd, float* __restrict__ y,
                                                 unsigned N, unsigned K, u64 mat_qs, const int* __restrict__ ids, unsigned n_mats, unsigned slots) {
    const unsigned warp = threadIdx.x >> 5, lane = threadIdx.x & 31u;
    const unsigned n0 = (blockIdx.x * (blockDim.x >> 5) + warp) * R;
    if (n0 >= N) return;
    const unsigned s = blockIdx.y, top = n_mats - 1u;
    const unsigned e = min((unsigned)ids[s], top);
    const bool in_a = lane < slots && min((unsigned)ids[lane], top) == e;
    const bool in_b = lane + 32u < slots && min((unsigned)ids[lane + 32u], top) == e;
    u64 m = (u64)__ballot_sync(0xffffffffu, in_a) | ((u64)__ballot_sync(0xffffffffu, in_b) << 32);
    if ((unsigned)(__ffsll((long long)m) - 1) != s) return;
    const unsigned bpr = K >> 8, kb = K >> 5;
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
            int4 xv[P];
            float dx[P];
#pragma unroll
            for (int i = 0; i < P; ++i) {
                xv[i] = (unsigned)i < rc ? __ldg(reinterpret_cast<const int4*>(xq + (u64)sl[i] * K + (u64)u * 16u)) : make_int4(0, 0, 0, 0);
                dx[i] = (unsigned)i < rc ? __ldg(xd + (u64)sl[i] * kb + (u >> 1)) : 0.0f;
            }
#pragma unroll
            for (int r = 0; r < R; ++r) {
                if ((unsigned)r < nr) {
                    int wq[4];
                    const float scale = iq3s_unit_q(row + r * rb + (u >> 4) * IqBlock<9>::B, (u >> 1) & 7u, u & 1u, wq);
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

#define CK(x) do { cudaError_t err_ = (x); if (err_ != cudaSuccess) { printf("{\"error\":\"%s line %d\"}\n", cudaGetErrorString(err_), __LINE__); exit(1); } } while (0)
static const unsigned SETS = 40, LAYERS = 40, NE = 256, B9 = 110;
struct Mat { unsigned N, K; u64 mq; u8* d[SETS]; };
typedef void (*KGrp)(const u8*, const u8*, const float*, float*, unsigned, unsigned, u64, u64, unsigned, const int*, const float*, unsigned, unsigned);
typedef void (*KDq)(const u8*, const signed char*, const float*, float*, unsigned, unsigned, u64, const int*, unsigned, unsigned);
struct Var { const char* name; KGrp grp; KDq dq; unsigned rows_per_warp; bool quant; };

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
    Mat gu{1024, 2048, 0, {}}, dn{2048, 512, 0, {}};
    for (Mat* m : {&gu, &dn}) {
        m->mq = (u64)m->N * (m->K / 256) * B9;
        std::vector<u8> h(m->mq * NE);
        for (unsigned s = 0; s < SETS; ++s) { if (s < 8) fill(h.data(), (size_t)m->N * (m->K / 256) * NE, g); CK(cudaMalloc(&m->d[s], h.size())); CK(cudaMemcpy(m->d[s], h.data(), h.size(), cudaMemcpyHostToDevice)); }
    }
    const unsigned SL = 64;
    float *x, *y, *yref, *xd;
    signed char* xq;
    CK(cudaMalloc(&x, (size_t)SL * 2048 * 4)); CK(cudaMalloc(&y, (size_t)SL * 2048 * 4)); CK(cudaMalloc(&yref, (size_t)SL * 2048 * 4));
    CK(cudaMalloc(&xq, (size_t)SL * 2048)); CK(cudaMalloc(&xd, (size_t)SL * 64 * 4));
    { std::vector<float> hx((size_t)SL * 2048); std::normal_distribution<float> u(0.f, 1.f); for (auto& v : hx) v = u(g); CK(cudaMemcpy(x, hx.data(), hx.size() * 4, cudaMemcpyHostToDevice)); }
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
        {"mrx0_r2_mb4_p1", astral_gemv_iq3_s_mrx0, nullptr, 2, false},
        {"mrx1_r2_mb4_p2", astral_gemv_iq3_s_mrx1, nullptr, 2, false},
        {"mrx2_r4_mb3_p2", astral_gemv_iq3_s_mrx2, nullptr, 4, false},
        {"dq_r2_mb4_p1", nullptr, iq_dq<2, 4, 1>, 2, false},
        {"dq_r2_mb4_p2", nullptr, iq_dq<2, 4, 2>, 2, false},
        {"dq_r4_mb3_p2", nullptr, iq_dq<4, 3, 2>, 4, false},
        {"dq_r4_mb3_p4", nullptr, iq_dq<4, 3, 4>, 4, false},
        {"dq_r2_mb4_p4", nullptr, iq_dq<2, 4, 4>, 2, false},
        {"dq_r4_mb2_p8", nullptr, iq_dq<4, 2, 8>, 4, false},
        {"dq_r4_mb3_p2_q", nullptr, iq_dq<4, 3, 2>, 4, true},
        {"dq_r2_mb4_p1_q", nullptr, iq_dq<2, 4, 1>, 2, true},
    };
    auto quant = [&](Mat* m, unsigned slots) {
        const unsigned tb = slots * m->K / 32;
        astral_quantize_x_q8<<<(tb + 7) / 8, 256, 0, st>>>(x, xq, xd, nullptr, m->K, m->K, tb);
    };
    auto launch = [&](const Var& v, Mat* m, const u8* q, const int* id, unsigned slots, float* out) {
        const unsigned rpb = 8 * v.rows_per_warp;
        dim3 grid((m->N + rpb - 1) / rpb, slots);
        if (v.grp) v.grp<<<grid, 256, 0, st>>>(q, nullptr, x, out, m->N, m->K, m->mq, 0, m->K, id, nullptr, NE, slots);
        else { if (v.quant) quant(m, slots); v.dq<<<grid, 256, 0, st>>>(q, xq, xd, out, m->N, m->K, m->mq, id, NE, slots); }
    };
    std::vector<float> ha((size_t)SL * 2048), hb((size_t)SL * 2048);
    for (int wi = 0; wi < 4; ++wi) {
        const unsigned slots = 8 * widths[wi];
        for (const Var& v : vars) {
            if (only && !strstr(v.name, only)) continue;
            double maxrel = 0, se = 0, sr = 0;
            for (int which = 0; which < 2; ++which) {
                Mat* m = which ? &dn : &gu;
                CK(cudaMemsetAsync(yref, 0, (size_t)SL * 2048 * 4, st)); CK(cudaMemsetAsync(y, 0, (size_t)SL * 2048 * 4, st));
                quant(m, slots);
                launch(vars[0], m, m->d[3], ids[wi][3], slots, yref);
                launch(v, m, m->d[3], ids[wi][3], slots, y);
                CK(cudaStreamSynchronize(st)); CK(cudaGetLastError());
                CK(cudaMemcpy(ha.data(), yref, (size_t)slots * m->N * 4, cudaMemcpyDeviceToHost));
                CK(cudaMemcpy(hb.data(), y, (size_t)slots * m->N * 4, cudaMemcpyDeviceToHost));
                double amax = 0; for (size_t i = 0; i < (size_t)slots * m->N; ++i) amax = std::max(amax, (double)fabsf(ha[i]));
                for (size_t i = 0; i < (size_t)slots * m->N; ++i) { const double d = (double)hb[i] - ha[i]; maxrel = std::max(maxrel, fabs(d) / amax); se += d * d; sr += (double)ha[i] * ha[i]; }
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
            printf("{\"test\":\"iqdq\",\"w\":%u,\"var\":\"%s\",\"max_rel_err\":%.3e,\"rms_rel_err\":%.3e,\"ms_40_layers\":%.4f,\"mean_ms\":%.4f,\"gbs\":%.1f}\n", widths[wi], v.name, maxrel, sqrt(se / sr), best, sum / 30, bytes / best / 1e6);
            fflush(stdout);
            cudaGraphExecDestroy(ge); cudaGraphDestroy(gr);
        }
    }
    return 0;
}
