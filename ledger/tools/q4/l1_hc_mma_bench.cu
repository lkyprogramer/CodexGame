// L1 microbench (v3.0.426): the HC step on tensor cores against the deployed astral_gemv_bf16 (dz) + astral_q4_hc_mix_s4r256
// (mix). B class: the activations go into mma.m16n8k16 (bf16) as a bf16 hi + lo pair (about 16 mantissa bits), the weights are
// bf16 already, sums in f32 in the tensor core's order. One token column per mma column, so a token's result does not depend on
// the other tokens (launch invariant: checked, t = 1 against token 0 of t = 8). Weights stay row-major; a lane's 8 consecutive
// k values feed two k16 steps (the same k permutation on both operands, so the dot product is unchanged up to the sum order).
//   dz_mma: 17 m-tiles of 16 rows x 8 K-splits; a block = 4 warps x 8 chunks of 32 k; the block stages its x slice into shared
//           memory as bf16 hi / lo in fragment order, each warp keeps its 16 row loads in flight; the warps' partial tiles are
//           added in warp order, the 8 block partials by the last block of the m-tile in split order (deterministic).
//   mix_mma: 128 m-tiles of 16 rows; a block = 4 warps, warp k = stream k over the 256 lowrank values; the SiLU table goes into
//           shared memory as hi / lo B fragments; out = (sum over k of sigm(dot_k) x n_k in k order) / S, as the deployed mix.
// 80 HC steps over 40 weight sets (past L2) in one CUDA graph, t = 1, 2, 4, 8. nvcc -O3 -arch=sm_89 -I <kernels-src/cu> l1_hc_mma_bench.cu
#include "gemv.cu"
#include "qwen4.cu"
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <cmath>
#include <vector>
#include <random>

static const unsigned SETS = 40, STEPS = 80, H = 2048, S = 4, KD = 8192, ND = 260, R = 256;
static const unsigned MT_DZ = (ND + 15) / 16, KS = 8, DZ_WARPS = 4, CH = 8;  // 8 x 4 x 8 x 32 = 8192

__device__ __forceinline__ void mma16816(float (&c)[4], unsigned a0, unsigned a1, unsigned a2, unsigned a3, unsigned b0, unsigned b1) {
    asm volatile("mma.sync.aligned.m16n8k16.row.col.f32.bf16.bf16.f32 {%0,%1,%2,%3}, {%4,%5,%6,%7}, {%8,%9}, {%0,%1,%2,%3};\n"
                 : "+f"(c[0]), "+f"(c[1]), "+f"(c[2]), "+f"(c[3])
                 : "r"(a0), "r"(a1), "r"(a2), "r"(a3), "r"(b0), "r"(b1));
}
__device__ __forceinline__ unsigned short f2bf(float v) {  // round to nearest even
    unsigned u = __float_as_uint(v);
    u += 0x7fffu + ((u >> 16) & 1u);
    return (unsigned short)(u >> 16);
}
__device__ __forceinline__ float bf2f(unsigned short b) { return __uint_as_float((unsigned)b << 16); }
// hi / lo bf16 pair of v, packed two values (lower index in the low half) per 32-bit word.
__device__ __forceinline__ void split2(float v0, float v1, unsigned& hi, unsigned& lo) {
    const unsigned short h0 = f2bf(v0), h1 = f2bf(v1);
    const unsigned short l0 = f2bf(v0 - bf2f(h0)), l1 = f2bf(v1 - bf2f(h1));
    hi = (unsigned)h0 | ((unsigned)h1 << 16);
    lo = (unsigned)l0 | ((unsigned)l1 << 16);
}

__global__ void __launch_bounds__(128) dz_mma(const u16* __restrict__ w, const float* __restrict__ x, float* __restrict__ dz, unsigned dz_stride,
                                              float* __restrict__ part, unsigned* __restrict__ cnt, unsigned ntok) {
    __shared__ uint4 xs[DZ_WARPS * CH][32][2];  // [chunk][lane][hi, lo]
    __shared__ float red[DZ_WARPS][128];
    __shared__ unsigned last;
    const unsigned warp = threadIdx.x >> 5, lane = threadIdx.x & 31u, g = lane >> 2, tig = lane & 3u;
    const unsigned mt = blockIdx.x, ks = blockIdx.y;
    const unsigned kblk = ks * (DZ_WARPS * CH * 32u);  // first k of the block
    // weight loads first: rows mt*16 + g and + 8, 8 k values a chunk
    const unsigned r0 = mt * 16u + g, r1 = r0 + 8u;
    uint4 a0[CH], a1[CH];
#pragma unroll
    for (unsigned c = 0; c < CH; ++c) {
        const unsigned k = kblk + (warp * CH + c) * 32u + 8u * tig;
        a0[c] = r0 < ND ? __ldg(reinterpret_cast<const uint4*>(w + (u64)r0 * KD + k)) : make_uint4(0, 0, 0, 0);
        a1[c] = r1 < ND ? __ldg(reinterpret_cast<const uint4*>(w + (u64)r1 * KD + k)) : make_uint4(0, 0, 0, 0);
    }
    // stage x: element (t, k) of the block goes to chunk k / 32, lane t * 4 + (k % 32) / 8, slot k % 8
    for (unsigned e = threadIdx.x; e < DZ_WARPS * CH * 32u * 4u; e += blockDim.x) {  // e: (chunk, lane) x half (4 values)
        const unsigned c = e >> 7, l = (e >> 2) & 31u, h = e & 3u;  // h: which pair-of-two
        const unsigned t = l >> 2, kk = kblk + c * 32u + 8u * (l & 3u) + 2u * h;
        float v0 = 0.0f, v1 = 0.0f;
        if (t < ntok) { const float2 p = *reinterpret_cast<const float2*>(x + (u64)t * KD + kk); v0 = p.x; v1 = p.y; }
        unsigned hi, lo;
        split2(v0, v1, hi, lo);
        reinterpret_cast<unsigned*>(&xs[c][l][0])[h] = hi;
        reinterpret_cast<unsigned*>(&xs[c][l][1])[h] = lo;
    }
    __syncthreads();
    float acc[4] = {0.0f, 0.0f, 0.0f, 0.0f};
#pragma unroll
    for (unsigned c = 0; c < CH; ++c) {
        const uint4 bh = xs[warp * CH + c][lane][0], bl = xs[warp * CH + c][lane][1];
        mma16816(acc, a0[c].x, a1[c].x, a0[c].y, a1[c].y, bh.x, bh.y);
        mma16816(acc, a0[c].x, a1[c].x, a0[c].y, a1[c].y, bl.x, bl.y);
        mma16816(acc, a0[c].z, a1[c].z, a0[c].w, a1[c].w, bh.z, bh.w);
        mma16816(acc, a0[c].z, a1[c].z, a0[c].w, a1[c].w, bl.z, bl.w);
    }
    // tile element (row, token): c0, c1 = (g, 2 tig + 0 / 1), c2, c3 = (g + 8, ...); stored as [row * 8 + token]
    red[warp][g * 8u + 2u * tig] = acc[0];
    red[warp][g * 8u + 2u * tig + 1u] = acc[1];
    red[warp][(g + 8u) * 8u + 2u * tig] = acc[2];
    red[warp][(g + 8u) * 8u + 2u * tig + 1u] = acc[3];
    __syncthreads();
    {
        const unsigned j = threadIdx.x;  // 128 = 16 rows x 8 tokens
        float s = red[0][j];
#pragma unroll
        for (unsigned q = 1; q < DZ_WARPS; ++q) s += red[q][j];
        part[((u64)mt * KS + ks) * 128u + j] = s;
    }
    __threadfence();
    __syncthreads();
    if (threadIdx.x == 0) last = atomicAdd(cnt + mt, 1u) == KS - 1u;
    __syncthreads();
    if (!last) return;
    {
        const unsigned j = threadIdx.x, row = mt * 16u + (j >> 3), t = j & 7u;
        float s = __ldcg(part + ((u64)mt * KS) * 128u + j);
#pragma unroll
        for (unsigned q = 1; q < KS; ++q) s += __ldcg(part + ((u64)mt * KS + q) * 128u + j);
        if (row < ND && t < ntok) dz[(u64)t * dz_stride + row] = s;
    }
    if (threadIdx.x == 0) cnt[mt] = 0u;
}

__global__ void __launch_bounds__(128) mix_mma(const float* __restrict__ n, const float* __restrict__ dz, unsigned dz_stride, const u16* __restrict__ up,
                                               float* __restrict__ in, float* __restrict__ inj, unsigned ntok) {
    __shared__ uint4 as_[R / 32u][32][2];  // [chunk][lane][hi, lo]
    __shared__ float sg[4][128];
    const unsigned warp = threadIdx.x >> 5, lane = threadIdx.x & 31u, g = lane >> 2, tig = lane & 3u;
    const unsigned mt = blockIdx.x, k = warp;
    const unsigned i0 = mt * 16u + g, i1 = i0 + 8u;
    uint4 a0[R / 32u], a1[R / 32u];
#pragma unroll
    for (unsigned c = 0; c < R / 32u; ++c) {
        const unsigned r = c * 32u + 8u * tig;
        a0[c] = __ldg(reinterpret_cast<const uint4*>(up + ((u64)k * H + i0) * R + r));
        a1[c] = __ldg(reinterpret_cast<const uint4*>(up + ((u64)k * H + i1) * R + r));
    }
    const float inv_s = 1.0f / (float)S;
    for (unsigned e = threadIdx.x; e < (R / 32u) * 32u * 4u; e += blockDim.x) {
        const unsigned c = e >> 7, l = (e >> 2) & 31u, h = e & 3u;
        const unsigned t = l >> 2, r = c * 32u + 8u * (l & 3u) + 2u * h;
        float v0 = 0.0f, v1 = 0.0f;
        if (t < ntok) { const float* d = dz + (u64)t * dz_stride; v0 = silu(d[r] * inv_s); v1 = silu(d[r + 1u] * inv_s); }
        unsigned hi, lo;
        split2(v0, v1, hi, lo);
        reinterpret_cast<unsigned*>(&as_[c][l][0])[h] = hi;
        reinterpret_cast<unsigned*>(&as_[c][l][1])[h] = lo;
    }
    if (inj && mt == 0u && threadIdx.x < S * ntok) {
        const unsigned t = threadIdx.x / S, s = threadIdx.x % S;
        inj[(u64)t * S + s] = 2.0f * sigm(dz[(u64)t * dz_stride + R + s] * inv_s);
    }
    __syncthreads();
    float acc[4] = {0.0f, 0.0f, 0.0f, 0.0f};
#pragma unroll
    for (unsigned c = 0; c < R / 32u; ++c) {
        const uint4 bh = as_[c][lane][0], bl = as_[c][lane][1];
        mma16816(acc, a0[c].x, a1[c].x, a0[c].y, a1[c].y, bh.x, bh.y);
        mma16816(acc, a0[c].x, a1[c].x, a0[c].y, a1[c].y, bl.x, bl.y);
        mma16816(acc, a0[c].z, a1[c].z, a0[c].w, a1[c].w, bh.z, bh.w);
        mma16816(acc, a0[c].z, a1[c].z, a0[c].w, a1[c].w, bl.z, bl.w);
    }
    sg[k][g * 8u + 2u * tig] = sigm(acc[0]);
    sg[k][g * 8u + 2u * tig + 1u] = sigm(acc[1]);
    sg[k][(g + 8u) * 8u + 2u * tig] = sigm(acc[2]);
    sg[k][(g + 8u) * 8u + 2u * tig + 1u] = sigm(acc[3]);
    __syncthreads();
    const unsigned j = threadIdx.x, row = j >> 3, t = j & 7u, i = mt * 16u + row;
    if (t < ntok) {
        float a = 0.0f;
#pragma unroll
        for (unsigned q = 0; q < 4u; ++q) a = fmaf(sg[q][j], n[((u64)t * 4u + q) * H + i], a);
        in[(u64)t * H + i] = a * inv_s;
    }
}

#define CK(x) do { cudaError_t err_ = (x); if (err_ != cudaSuccess) { printf("{\"error\":\"%s line %d\"}\n", cudaGetErrorString(err_), __LINE__); exit(1); } } while (0)

int main() {
    std::mt19937 gen(77);
    std::uniform_real_distribution<float> uf(-1.f, 1.f);
    auto bf = [&](float v) { unsigned u; memcpy(&u, &v, 4); return (u16)(u >> 16); };
    std::vector<u16> hd((size_t)ND * KD), hu((size_t)S * H * R);
    u16* dW[SETS]; u16* uW[SETS];
    for (unsigned s = 0; s < SETS; ++s) {
        for (auto& v : hd) v = bf(uf(gen) * 0.02f);
        for (auto& v : hu) v = bf(uf(gen) * 0.05f);
        CK(cudaMalloc(&dW[s], hd.size() * 2)); CK(cudaMemcpy(dW[s], hd.data(), hd.size() * 2, cudaMemcpyHostToDevice));
        CK(cudaMalloc(&uW[s], hu.size() * 2)); CK(cudaMemcpy(uW[s], hu.data(), hu.size() * 2, cudaMemcpyHostToDevice));
    }
    const unsigned TM = 8;
    float *nx, *dz, *dz2, *in, *in2, *inj, *inj2, *part; unsigned* cnt;
    std::vector<float> hn((size_t)TM * S * H); for (auto& v : hn) v = uf(gen);
    CK(cudaMalloc(&nx, hn.size() * 4)); CK(cudaMemcpy(nx, hn.data(), hn.size() * 4, cudaMemcpyHostToDevice));
    CK(cudaMalloc(&dz, TM * ND * 4)); CK(cudaMalloc(&dz2, TM * ND * 4));
    CK(cudaMalloc(&in, (size_t)TM * H * 4)); CK(cudaMalloc(&in2, (size_t)TM * H * 4));
    CK(cudaMalloc(&inj, TM * S * 4)); CK(cudaMalloc(&inj2, TM * S * 4));
    CK(cudaMalloc(&part, (size_t)MT_DZ * KS * 128 * 4)); CK(cudaMalloc(&cnt, 64 * 4)); CK(cudaMemset(cnt, 0, 64 * 4));
    cudaStream_t st; CK(cudaStreamCreateWithFlags(&st, cudaStreamNonBlocking));
    auto dzb = [&](unsigned s, unsigned t, float* o) { astral_gemv_bf16<<<dim3((ND + 7) / 8, t), 256, 0, st>>>(reinterpret_cast<const u8*>(dW[s]), nullptr, nx, o, ND, KD, 0, 0, KD, nullptr, nullptr, 1); };
    auto dzm = [&](unsigned s, unsigned t, float* o) { dz_mma<<<dim3(MT_DZ, KS), 128, 0, st>>>(dW[s], nx, o, ND, part, cnt, t); };
    auto mixb = [&](unsigned s, unsigned t, const float* d, float* o, float* oj) { astral_q4_hc_mix_s4r256<<<dim3(H / 8, t), 256, 4 * R, st>>>(nx, d, ND, uW[s], R, o, oj, S, H); };
    auto mixm = [&](unsigned s, unsigned t, const float* d, float* o, float* oj) { mix_mma<<<H / 16, 128, 0, st>>>(nx, d, ND, uW[s], o, oj, t); };
    auto step = [&](int v, unsigned s, unsigned t, float* odz, float* oin, float* oinj) {
        if (v == 0 || v == 2) dzb(s, t, odz); else dzm(s, t, odz);
        if (v == 0 || v == 1) mixb(s, t, odz, oin, oinj); else mixm(s, t, odz, oin, oinj);
    };
    const char* names[] = {"dz_base+mix_base", "dz_mma+mix_base", "dz_base+mix_mma", "dz_mma+mix_mma"};
    auto get = [&](float* p, size_t nf) { std::vector<float> h(nf); CK(cudaMemcpy(h.data(), p, nf * 4, cudaMemcpyDeviceToHost)); return h; };
    auto rel = [](const std::vector<float>& a, const std::vector<float>& b) {
        double mx = 0, md = 0; for (size_t i = 0; i < a.size(); ++i) { mx = fmax(mx, fabs((double)a[i])); md = fmax(md, fabs((double)a[i] - (double)b[i])); }
        return mx > 0 ? md / mx : md;
    };
    for (unsigned t : {1u, 2u, 4u, 8u}) {
        for (int v = 0; v < 4; ++v) {
            step(0, 3, t, dz, in, inj);
            step(v, 3, t, dz2, in2, inj2);
            CK(cudaStreamSynchronize(st)); CK(cudaGetLastError());
            const double edz = rel(get(dz, t * ND), get(dz2, t * ND)), ein = rel(get(in, (size_t)t * H), get(in2, (size_t)t * H)), einj = rel(get(inj, t * S), get(inj2, t * S));
            // determinism and launch invariance: token 0 of this t against t = 1
            std::vector<float> d_t = get(dz2, ND), i_t = get(in2, H);
            step(v, 3, 1, dz2, in2, inj2); CK(cudaStreamSynchronize(st));
            const bool inv = !memcmp(d_t.data(), get(dz2, ND).data(), ND * 4) && !memcmp(i_t.data(), get(in2, H).data(), H * 4);
            cudaGraph_t gr; cudaGraphExec_t ge;
            CK(cudaStreamBeginCapture(st, cudaStreamCaptureModeThreadLocal));
            for (unsigned k = 0; k < STEPS; ++k) step(v, k % SETS, t, dz2, in2, inj2);
            CK(cudaStreamEndCapture(st, &gr)); CK(cudaGraphInstantiate(&ge, gr, 0));
            cudaEvent_t e0, e1; cudaEventCreate(&e0); cudaEventCreate(&e1);
            float best = 1e30f;
            for (int r = 0; r < 33; ++r) {
                cudaEventRecord(e0, st); cudaGraphLaunch(ge, st); cudaEventRecord(e1, st); cudaEventSynchronize(e1);
                float ms; cudaEventElapsedTime(&ms, e0, e1); if (r >= 3 && ms < best) best = ms;
            }
            CK(cudaGetLastError());
            const double bytes = STEPS * ((double)ND * KD * 2 + (double)S * H * R * 2);
            printf("{\"test\":\"hc_mma\",\"t\":%u,\"var\":\"%s\",\"rel_dz\":%.3e,\"rel_in\":%.3e,\"rel_inj\":%.3e,\"t1_invariant\":%s,\"ms_80\":%.4f,\"us_each\":%.2f,\"gbs\":%.1f}\n",
                   t, names[v], edz, ein, einj, inv ? "true" : "false", best, best * 1e3 / STEPS, bytes / best / 1e6);
            fflush(stdout);
            cudaGraphExecDestroy(ge); cudaGraphDestroy(gr);
        }
    }
    unsigned hc[MT_DZ]; CK(cudaMemcpy(hc, cnt, MT_DZ * 4, cudaMemcpyDeviceToHost));
    unsigned bad = 0; for (unsigned i = 0; i < MT_DZ; ++i) bad += hc[i] != 0;
    printf("{\"counters_nonzero\":%u}\n", bad);
    return 0;
}
