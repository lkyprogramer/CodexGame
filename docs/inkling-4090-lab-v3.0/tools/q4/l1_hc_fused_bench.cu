// L1 microbench v2 (v3.0.424): the HC step's dz GEMV and s4r256 mix, variants with the same bits as astral_gemv_bf16 +
// astral_q4_hc_mix_s4r256: dz_deep (each lane's next 16 weight loads in flight), mix_ilp (each warp's 4 x T dot products reduced
// together) and hc_fused2 (one launch: tickets below 33 compute 8 dz rows each, every block loads its mix weights first and waits
// for the dz publications; tickets go to blocks in start order, so no deadlock). 80 HC steps over 40 weight sets (past L2) in one
// CUDA graph, t = 1, 2, 4, 8. nvcc -O3 -arch=sm_89 -I <kernels-src/cu> l1_hc_fused_bench.cu
#include "gemv.cu"
#include "qwen4.cu"
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>
#include <random>

static const unsigned SETS = 40, STEPS = 80, H = 2048, S = 4, KD = 8192, ND = 260, R = 256;

// dz with each lane's next U weight loads in flight (gemv<1>'s per-token lane chains and xor tree). 8 warps a block, a row a warp.
template <unsigned T, unsigned U>
__global__ void __launch_bounds__(256) dz_deep(const u16* __restrict__ wdz, const float* __restrict__ nx, float* __restrict__ dz, unsigned ntok) {
    const unsigned warp = threadIdx.x >> 5, lane = threadIdx.x & 31u;
    const unsigned n = blockIdx.x * 8u + warp;
    if (n >= ND) return;
    const uint2* w = reinterpret_cast<const uint2*>(wdz + (u64)n * KD);
    constexpr unsigned IT = KD / 128u;  // 64 strides
    float acc[T];
#pragma unroll
    for (unsigned t = 0; t < T; ++t) acc[t] = 0.0f;
    uint2 wb[U];
#pragma unroll
    for (unsigned u = 0; u < U; ++u) wb[u] = __ldcg(w + lane + 32u * u);
#pragma unroll 1
    for (unsigned j0 = 0; j0 < IT; j0 += U) {
#pragma unroll
        for (unsigned u = 0; u < U; ++u) {
            const unsigned j = j0 + u;
            const uint2 q = wb[u];
            if (j + U < IT) wb[u] = __ldcg(w + lane + 32u * (j + U));
            const unsigned ii = lane + 32u * j;
            const float w0 = bf16f(q.x & 0xffffu), w1 = bf16f(q.x >> 16), w2 = bf16f(q.y & 0xffffu), w3 = bf16f(q.y >> 16);
#pragma unroll
            for (unsigned t = 0; t < T; ++t) {
                if (t < ntok) {
                    const float4 b = __ldg(reinterpret_cast<const float4*>(nx + (u64)t * KD) + ii);
                    acc[t] = fmaf(w0, b.x, acc[t]); acc[t] = fmaf(w1, b.y, acc[t]);
                    acc[t] = fmaf(w2, b.z, acc[t]); acc[t] = fmaf(w3, b.w, acc[t]);
                }
            }
        }
    }
#pragma unroll
    for (unsigned t = 0; t < T; ++t) {
        float v = acc[t];
        for (int o = 16; o > 0; o >>= 1) v += __shfl_xor_sync(0xffffffffu, v, o);
        if (lane == 0 && t < ntok) dz[(u64)t * ND + n] = v;
    }
}

// The mix of astral_q4_hc_mix_s4r256 for up to T tokens a block, each warp's 4 x T dot products reduced together.
template <unsigned T>
__global__ void __launch_bounds__(256) mix_ilp(const float* __restrict__ nx, const float* __restrict__ dz, const u16* __restrict__ up,
                                               float* __restrict__ in, float* __restrict__ inj, unsigned ntok) {
    __shared__ float a[T][R];
    const unsigned warp = threadIdx.x >> 5, lane = threadIdx.x & 31u;
    const unsigned i = blockIdx.x * 8u + warp;
    unsigned short wv[4][8];
#pragma unroll
    for (unsigned k = 0; k < 4u; ++k) {
        const u16* row = up + ((u64)k * H + i) * R;
#pragma unroll
        for (unsigned j = 0; j < 8u; ++j) wv[k][j] = __ldg(row + lane + 32u * j);
    }
    const float inv_s = 1.0f / (float)S;
#pragma unroll
    for (unsigned t = 0; t < T; ++t) {
        if (t < ntok) {
            const float* d = dz + (u64)t * ND;
            a[t][threadIdx.x] = silu(d[threadIdx.x] * inv_s);
            if (inj && blockIdx.x == 0u && threadIdx.x < S) inj[(u64)t * S + threadIdx.x] = 2.0f * sigm(d[R + threadIdx.x] * inv_s);
        }
    }
    __syncthreads();
    float dot[T][4];
#pragma unroll
    for (unsigned t = 0; t < T; ++t)
#pragma unroll
        for (unsigned k = 0; k < 4u; ++k) {
            float p = 0.0f;
            if (t < ntok) {
#pragma unroll
                for (unsigned j = 0; j < 8u; ++j) p = fmaf(bf16f(wv[k][j]), a[t][lane + 32u * j], p);
            }
            dot[t][k] = p;
        }
#pragma unroll
    for (int o = 16; o > 0; o >>= 1)
#pragma unroll
        for (unsigned t = 0; t < T; ++t)
#pragma unroll
            for (unsigned k = 0; k < 4u; ++k) dot[t][k] += __shfl_xor_sync(0xffffffffu, dot[t][k], o);
#pragma unroll
    for (unsigned t = 0; t < T; ++t) {
        if (t < ntok) {
            float acc = 0.0f;
#pragma unroll
            for (unsigned k = 0; k < 4u; ++k) acc = fmaf(sigm(dot[t][k]), nx[((u64)t * 4u + k) * H + i], acc);
            if (lane == 0) in[(u64)t * H + i] = acc * inv_s;
        }
    }
}

// Fused v2: tickets below 33 compute 8 dz rows (all 8 warps, U loads in flight); every block first loads its mix weights,
// waits for the 33 publications, then mixes as mix_ilp.
template <unsigned T, unsigned U>
__global__ void __launch_bounds__(256, 2) hc_fused2(const u16* __restrict__ wdz, const float* __restrict__ nx, float* __restrict__ dz,
                                                    const u16* __restrict__ up, float* __restrict__ in, float* __restrict__ inj,
                                                    unsigned* __restrict__ ctr, unsigned ntok) {
    __shared__ unsigned tk_s;
    __shared__ float a[T][R];
    const unsigned warp = threadIdx.x >> 5, lane = threadIdx.x & 31u;
    if (threadIdx.x == 0) tk_s = atomicAdd(ctr, 1u);
    __syncthreads();
    const unsigned tk = tk_s;
    constexpr unsigned NDZB = (ND + 7) / 8;
    const unsigned i = tk * 8u + warp;
    unsigned short wv[4][8];
#pragma unroll
    for (unsigned k = 0; k < 4u; ++k) {
        const u16* row = up + ((u64)k * H + i) * R;
#pragma unroll
        for (unsigned j = 0; j < 8u; ++j) wv[k][j] = __ldg(row + lane + 32u * j);
    }
    if (tk < NDZB) {
        const unsigned n = tk * 8u + warp;
        if (n < ND) {
            const uint2* w = reinterpret_cast<const uint2*>(wdz + (u64)n * KD);
            constexpr unsigned IT = KD / 128u;
            float acc[T];
#pragma unroll
            for (unsigned t = 0; t < T; ++t) acc[t] = 0.0f;
            uint2 wb[U];
#pragma unroll
            for (unsigned u = 0; u < U; ++u) wb[u] = __ldcg(w + lane + 32u * u);
#pragma unroll 1
            for (unsigned j0 = 0; j0 < IT; j0 += U) {
#pragma unroll
                for (unsigned u = 0; u < U; ++u) {
                    const unsigned j = j0 + u;
                    const uint2 q = wb[u];
                    if (j + U < IT) wb[u] = __ldcg(w + lane + 32u * (j + U));
                    const unsigned ii = lane + 32u * j;
                    const float w0 = bf16f(q.x & 0xffffu), w1 = bf16f(q.x >> 16), w2 = bf16f(q.y & 0xffffu), w3 = bf16f(q.y >> 16);
#pragma unroll
                    for (unsigned t = 0; t < T; ++t) {
                        if (t < ntok) {
                            const float4 b = __ldg(reinterpret_cast<const float4*>(nx + (u64)t * KD) + ii);
                            acc[t] = fmaf(w0, b.x, acc[t]); acc[t] = fmaf(w1, b.y, acc[t]);
                            acc[t] = fmaf(w2, b.z, acc[t]); acc[t] = fmaf(w3, b.w, acc[t]);
                        }
                    }
                }
            }
#pragma unroll
            for (unsigned t = 0; t < T; ++t) {
                float v = acc[t];
                for (int o = 16; o > 0; o >>= 1) v += __shfl_xor_sync(0xffffffffu, v, o);
                if (lane == 0 && t < ntok) dz[(u64)t * ND + n] = v;
            }
        }
        __threadfence();
    }
    __syncthreads();
    if (threadIdx.x == 0) {
        if (tk < NDZB) atomicAdd(ctr + 1, 1u);
        while (*reinterpret_cast<volatile unsigned*>(ctr + 1) < NDZB) __nanosleep(32);
        __threadfence();
    }
    __syncthreads();
    const float inv_s = 1.0f / (float)S;
#pragma unroll
    for (unsigned t = 0; t < T; ++t) {
        if (t < ntok) {
            const float* d = dz + (u64)t * ND;
            a[t][threadIdx.x] = silu(__ldcg(d + threadIdx.x) * inv_s);
            if (inj && tk == 0u && threadIdx.x < S) inj[(u64)t * S + threadIdx.x] = 2.0f * sigm(__ldcg(d + R + threadIdx.x) * inv_s);
        }
    }
    __syncthreads();
    float dot[T][4];
#pragma unroll
    for (unsigned t = 0; t < T; ++t)
#pragma unroll
        for (unsigned k = 0; k < 4u; ++k) {
            float p = 0.0f;
            if (t < ntok) {
#pragma unroll
                for (unsigned j = 0; j < 8u; ++j) p = fmaf(bf16f(wv[k][j]), a[t][lane + 32u * j], p);
            }
            dot[t][k] = p;
        }
#pragma unroll
    for (int o = 16; o > 0; o >>= 1)
#pragma unroll
        for (unsigned t = 0; t < T; ++t)
#pragma unroll
            for (unsigned k = 0; k < 4u; ++k) dot[t][k] += __shfl_xor_sync(0xffffffffu, dot[t][k], o);
#pragma unroll
    for (unsigned t = 0; t < T; ++t) {
        if (t < ntok) {
            float acc = 0.0f;
#pragma unroll
            for (unsigned k = 0; k < 4u; ++k) acc = fmaf(sigm(dot[t][k]), nx[((u64)t * 4u + k) * H + i], acc);
            if (lane == 0) in[(u64)t * H + i] = acc * inv_s;
        }
    }
    __syncthreads();
    if (threadIdx.x == 0 && atomicAdd(ctr + 2, 1u) == gridDim.x - 1u) { ctr[0] = 0u; ctr[1] = 0u; __threadfence(); ctr[2] = 0u; }
}

#define CK(x) do { cudaError_t err_ = (x); if (err_ != cudaSuccess) { printf("{\"error\":\"%s line %d\"}\n", cudaGetErrorString(err_), __LINE__); exit(1); } } while (0)

int main(int argc, char** argv) {
    std::mt19937 g(77);
    std::uniform_real_distribution<float> uf(-1.f, 1.f);
    auto bf = [&](float v) { unsigned u; memcpy(&u, &v, 4); return (u16)(u >> 16); };
    std::vector<u16> hd((size_t)ND * KD), hu((size_t)S * H * R);
    u16* dW[SETS]; u16* uW[SETS];
    for (unsigned s = 0; s < SETS; ++s) {
        for (auto& v : hd) v = bf(uf(g) * 0.02f);
        for (auto& v : hu) v = bf(uf(g) * 0.05f);
        CK(cudaMalloc(&dW[s], hd.size() * 2)); CK(cudaMemcpy(dW[s], hd.data(), hd.size() * 2, cudaMemcpyHostToDevice));
        CK(cudaMalloc(&uW[s], hu.size() * 2)); CK(cudaMemcpy(uW[s], hu.data(), hu.size() * 2, cudaMemcpyHostToDevice));
    }
    const unsigned TM = 8;
    float *nx, *dz, *dz2, *in, *in2, *inj, *inj2; unsigned* ctr;
    std::vector<float> hn((size_t)TM * S * H); for (auto& v : hn) v = uf(g);
    CK(cudaMalloc(&nx, hn.size() * 4)); CK(cudaMemcpy(nx, hn.data(), hn.size() * 4, cudaMemcpyHostToDevice));
    CK(cudaMalloc(&dz, TM * ND * 4)); CK(cudaMalloc(&dz2, TM * ND * 4));
    CK(cudaMalloc(&in, (size_t)TM * H * 4)); CK(cudaMalloc(&in2, (size_t)TM * H * 4));
    CK(cudaMalloc(&inj, TM * S * 4)); CK(cudaMalloc(&inj2, TM * S * 4));
    CK(cudaMalloc(&ctr, 64)); CK(cudaMemset(ctr, 0, 64));
    cudaStream_t st; CK(cudaStreamCreateWithFlags(&st, cudaStreamNonBlocking));
    auto base = [&](unsigned s, unsigned t, float* odz, float* oin, float* oinj) {
        astral_gemv_bf16<<<dim3((ND + 7) / 8, t), 256, 0, st>>>(reinterpret_cast<const u8*>(dW[s]), nullptr, nx, odz, ND, KD, 0, 0, KD, nullptr, nullptr, 1);
        astral_q4_hc_mix_s4r256<<<dim3(H / 8, t), 256, 4 * R, st>>>(nx, odz, ND, uW[s], R, oin, oinj, S, H);
    };
    auto var = [&](int v, unsigned s, unsigned t, float* odz, float* oin, float* oinj) {
        const unsigned T = t;
        switch (v) {
        case 1:  // dz_deep + mix_base
            if (T == 1) dz_deep<1, 16><<<(ND + 7) / 8, 256, 0, st>>>(dW[s], nx, odz, t);
            else if (T == 2) dz_deep<2, 16><<<(ND + 7) / 8, 256, 0, st>>>(dW[s], nx, odz, t);
            else if (T == 4) dz_deep<4, 16><<<(ND + 7) / 8, 256, 0, st>>>(dW[s], nx, odz, t);
            else dz_deep<8, 16><<<(ND + 7) / 8, 256, 0, st>>>(dW[s], nx, odz, t);
            astral_q4_hc_mix_s4r256<<<dim3(H / 8, t), 256, 4 * R, st>>>(nx, odz, ND, uW[s], R, oin, oinj, S, H);
            break;
        case 2:  // dz_base + mix_ilp
            astral_gemv_bf16<<<dim3((ND + 7) / 8, t), 256, 0, st>>>(reinterpret_cast<const u8*>(dW[s]), nullptr, nx, odz, ND, KD, 0, 0, KD, nullptr, nullptr, 1);
            if (T == 1) mix_ilp<1><<<H / 8, 256, 0, st>>>(nx, odz, uW[s], oin, oinj, t);
            else if (T == 2) mix_ilp<2><<<H / 8, 256, 0, st>>>(nx, odz, uW[s], oin, oinj, t);
            else if (T == 4) mix_ilp<4><<<H / 8, 256, 0, st>>>(nx, odz, uW[s], oin, oinj, t);
            else mix_ilp<8><<<H / 8, 256, 0, st>>>(nx, odz, uW[s], oin, oinj, t);
            break;
        case 3:  // dz_deep + mix_ilp
            if (T == 1) { dz_deep<1, 16><<<(ND + 7) / 8, 256, 0, st>>>(dW[s], nx, odz, t); mix_ilp<1><<<H / 8, 256, 0, st>>>(nx, odz, uW[s], oin, oinj, t); }
            else if (T == 2) { dz_deep<2, 16><<<(ND + 7) / 8, 256, 0, st>>>(dW[s], nx, odz, t); mix_ilp<2><<<H / 8, 256, 0, st>>>(nx, odz, uW[s], oin, oinj, t); }
            else if (T == 4) { dz_deep<4, 16><<<(ND + 7) / 8, 256, 0, st>>>(dW[s], nx, odz, t); mix_ilp<4><<<H / 8, 256, 0, st>>>(nx, odz, uW[s], oin, oinj, t); }
            else { dz_deep<8, 16><<<(ND + 7) / 8, 256, 0, st>>>(dW[s], nx, odz, t); mix_ilp<8><<<H / 8, 256, 0, st>>>(nx, odz, uW[s], oin, oinj, t); }
            break;
        case 4:  // fused v2
            if (T == 1) hc_fused2<1, 16><<<H / 8, 256, 0, st>>>(dW[s], nx, odz, uW[s], oin, oinj, ctr, t);
            else if (T == 2) hc_fused2<2, 16><<<H / 8, 256, 0, st>>>(dW[s], nx, odz, uW[s], oin, oinj, ctr, t);
            else if (T == 4) hc_fused2<4, 16><<<H / 8, 256, 0, st>>>(dW[s], nx, odz, uW[s], oin, oinj, ctr, t);
            else hc_fused2<8, 16><<<H / 8, 256, 0, st>>>(dW[s], nx, odz, uW[s], oin, oinj, ctr, t);
            break;
        }
    };
    const char* names[] = {"dz_base+mix_base", "dz_deep+mix_base", "dz_base+mix_ilp", "dz_deep+mix_ilp", "fused2"};
    for (unsigned t : {1u, 2u, 4u, 8u}) {
        for (int v = 0; v < 5; ++v) {
            CK(cudaMemsetAsync(in, 0, (size_t)TM * H * 4, st)); CK(cudaMemsetAsync(in2, 0, (size_t)TM * H * 4, st));
            CK(cudaMemsetAsync(dz2, 0, TM * ND * 4, st)); CK(cudaMemsetAsync(inj2, 0, TM * S * 4, st));
            base(3, t, dz, in, inj);
            if (v == 0) base(3, t, dz2, in2, inj2); else var(v, 3, t, dz2, in2, inj2);
            CK(cudaStreamSynchronize(st)); CK(cudaGetLastError());
            std::vector<float> a((size_t)t * H), b((size_t)t * H), c(t * S), d(t * S), e((size_t)t * ND), f((size_t)t * ND);
            CK(cudaMemcpy(a.data(), in, a.size() * 4, cudaMemcpyDeviceToHost)); CK(cudaMemcpy(b.data(), in2, b.size() * 4, cudaMemcpyDeviceToHost));
            CK(cudaMemcpy(c.data(), inj, c.size() * 4, cudaMemcpyDeviceToHost)); CK(cudaMemcpy(d.data(), inj2, d.size() * 4, cudaMemcpyDeviceToHost));
            CK(cudaMemcpy(e.data(), dz, e.size() * 4, cudaMemcpyDeviceToHost)); CK(cudaMemcpy(f.data(), dz2, f.size() * 4, cudaMemcpyDeviceToHost));
            const bool same = !memcmp(a.data(), b.data(), a.size() * 4) && !memcmp(c.data(), d.data(), c.size() * 4) && !memcmp(e.data(), f.data(), e.size() * 4);
            cudaGraph_t gr; cudaGraphExec_t ge;
            CK(cudaStreamBeginCapture(st, cudaStreamCaptureModeThreadLocal));
            for (unsigned k = 0; k < STEPS; ++k) { if (v == 0) base(k % SETS, t, dz2, in2, inj2); else var(v, k % SETS, t, dz2, in2, inj2); }
            CK(cudaStreamEndCapture(st, &gr)); CK(cudaGraphInstantiate(&ge, gr, 0));
            cudaEvent_t e0, e1; cudaEventCreate(&e0); cudaEventCreate(&e1);
            float best = 1e30f;
            for (int r = 0; r < 33; ++r) {
                cudaEventRecord(e0, st); cudaGraphLaunch(ge, st); cudaEventRecord(e1, st); cudaEventSynchronize(e1);
                float ms; cudaEventElapsedTime(&ms, e0, e1); if (r >= 3 && ms < best) best = ms;
            }
            CK(cudaGetLastError());
            const double bytes = STEPS * ((double)ND * KD * 2 + (double)S * H * R * 2);
            printf("{\"test\":\"hc2\",\"t\":%u,\"var\":\"%s\",\"bit_equal\":%s,\"ms_80\":%.4f,\"us_each\":%.2f,\"gbs\":%.1f}\n", t, names[v], same ? "true" : "false", best, best * 1e3 / STEPS, bytes / best / 1e6);
            fflush(stdout);
            cudaGraphExecDestroy(ge); cudaGraphDestroy(gr);
        }
    }
    unsigned hc[3]; CK(cudaMemcpy(hc, ctr, 12, cudaMemcpyDeviceToHost));
    printf("{\"counters_after\":[%u,%u,%u]}\n", hc[0], hc[1], hc[2]);
    return 0;
}
