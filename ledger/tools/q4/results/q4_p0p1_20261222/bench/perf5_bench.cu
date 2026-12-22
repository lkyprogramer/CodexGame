// v3.0.492 PERF-5: astral_q4_idx_score_mma against (u2) one 8-byte shared store a fragment pair and (ld) u2 with ldmatrix, on
// the shape of ncu11 (200K prefill's end: 808 x 2 tiles). Bits compared, then paired timing.
#include "qwen4.cu"
#include <cstdio>
#include <cstdlib>
#include <vector>
#include <algorithm>
#include <random>
#define CK(x) do { cudaError_t e_ = (x); if (e_ != cudaSuccess) { fprintf(stderr, "%d %s: %s\n", __LINE__, #x, cudaGetErrorString(e_)); exit(1); } } while (0)
__device__ __forceinline__ uint2 idx_pack(float4 v) {
    const __half2 a = __floats2half2_rn(v.x, v.y), b = __floats2half2_rn(v.z, v.w);
    return make_uint2(*reinterpret_cast<const unsigned*>(&a), *reinterpret_cast<const unsigned*>(&b));
}
__device__ __forceinline__ void ldm4(unsigned (&r)[4], const __half* p) {
    asm volatile("ldmatrix.sync.aligned.m8n8.x4.shared.b16 {%0,%1,%2,%3}, [%4];" : "=r"(r[0]), "=r"(r[1]), "=r"(r[2]), "=r"(r[3]) : "r"((unsigned)__cvta_generic_to_shared(p)));
}
__global__ void __launch_bounds__(128) idx_u2(const float* __restrict__ qi, const float* __restrict__ bkeys,
                                                                          float* __restrict__ scores, const int* __restrict__ pos_p,
                                                                          unsigned ih, unsigned idim, unsigned c, unsigned nbmax,
                                                                          unsigned t0, unsigned rows) { PDL_WAIT();
    __shared__ __align__(16) __half qs[64 * IDXM_LD];
    __shared__ __align__(16) __half ksm[64 * IDXM_LD];
    const unsigned r0 = blockIdx.y * 64u, b0 = blockIdx.x * 64u;
    if (r0 >= rows) return;
    const unsigned rn = min(64u, rows - r0);
    const unsigned p0 = (unsigned)pos_p[0] + t0;
    // The tile's last row sees the most blocks.
    if (b0 >= min((p0 + r0 + rn) / c, nbmax)) return;
    {
        float4 v[16];
#pragma unroll
        for (unsigned i = 0; i < 16u; ++i) {
            const unsigned idx = threadIdx.x + 128u * i, key = idx >> 5, c4 = idx & 31u;
            v[i] = b0 + key < nbmax ? *reinterpret_cast<const float4*>(bkeys + (u64)(b0 + key) * 128u + c4 * 4u) : make_float4(0.f, 0.f, 0.f, 0.f);
        }
#pragma unroll
        for (unsigned i = 0; i < 16u; ++i) {
            const unsigned idx = threadIdx.x + 128u * i, key = idx >> 5, c4 = idx & 31u;
            *reinterpret_cast<uint2*>(ksm + key * IDXM_LD + c4 * 4u) = idx_pack(v[i]);
        }
    }
    const unsigned warp = threadIdx.x >> 5, lane = threadIdx.x & 31u, gq = lane >> 2, t4 = lane & 3u;
    float sum[8][4];
#pragma unroll
    for (unsigned n = 0; n < 8u; ++n) sum[n][0] = sum[n][1] = sum[n][2] = sum[n][3] = 0.0f;
    for (unsigned h = 0; h < ih; ++h) {
        __syncthreads();   // the previous head's queries are consumed
        {
            float4 v[16];
#pragma unroll
            for (unsigned i = 0; i < 16u; ++i) {
                const unsigned idx = threadIdx.x + 128u * i, row = idx >> 5, c4 = idx & 31u;
                v[i] = row < rn ? *reinterpret_cast<const float4*>(qi + ((u64)(t0 + r0 + row) * ih + h) * 128u + c4 * 4u) : make_float4(0.f, 0.f, 0.f, 0.f);
            }
#pragma unroll
            for (unsigned i = 0; i < 16u; ++i) {
                const unsigned idx = threadIdx.x + 128u * i, row = idx >> 5, c4 = idx & 31u;
                *reinterpret_cast<uint2*>(qs + row * IDXM_LD + c4 * 4u) = idx_pack(v[i]);
            }
        }
        __syncthreads();
        float acc[8][4];
#pragma unroll
        for (unsigned n = 0; n < 8u; ++n) acc[n][0] = acc[n][1] = acc[n][2] = acc[n][3] = 0.0f;
#pragma unroll
        for (unsigned k0 = 0; k0 < 128u; k0 += 16u) {
            const __half* qa = qs + (warp * 16u + gq) * IDXM_LD + k0 + t4 * 2u;
            const unsigned a[4] = {*reinterpret_cast<const unsigned*>(qa), *reinterpret_cast<const unsigned*>(qa + 8u * IDXM_LD),
                                   *reinterpret_cast<const unsigned*>(qa + 8u), *reinterpret_cast<const unsigned*>(qa + 8u * IDXM_LD + 8u)};
#pragma unroll
            for (unsigned n = 0; n < 8u; ++n) {
                const __half* kb = ksm + (n * 8u + gq) * IDXM_LD + k0 + t4 * 2u;
                q4_mma16816(acc[n], a, *reinterpret_cast<const unsigned*>(kb), *reinterpret_cast<const unsigned*>(kb + 8u));
            }
        }
#pragma unroll
        for (unsigned n = 0; n < 8u; ++n)
#pragma unroll
            for (unsigned e = 0; e < 4u; ++e) sum[n][e] += fmaxf(acc[n][e], 0.0f);
    }
    const float scale = sqrtf((float)idim);
#pragma unroll
    for (unsigned n = 0; n < 8u; ++n)
#pragma unroll
        for (unsigned e = 0; e < 4u; ++e) {
            const unsigned row = warp * 16u + gq + (e >> 1) * 8u, b = b0 + n * 8u + t4 * 2u + (e & 1u), t = r0 + row;
            if (row < rn && b < nbmax && b < (p0 + t + 1u) / c) scores[(u64)t * nbmax + b] = sum[n][e] / scale;
        }
}

__global__ void __launch_bounds__(128) idx_ld(const float* __restrict__ qi, const float* __restrict__ bkeys,
                                                                          float* __restrict__ scores, const int* __restrict__ pos_p,
                                                                          unsigned ih, unsigned idim, unsigned c, unsigned nbmax,
                                                                          unsigned t0, unsigned rows) { PDL_WAIT();
    __shared__ __align__(16) __half qs[64 * IDXM_LD];
    __shared__ __align__(16) __half ksm[64 * IDXM_LD];
    const unsigned r0 = blockIdx.y * 64u, b0 = blockIdx.x * 64u;
    if (r0 >= rows) return;
    const unsigned rn = min(64u, rows - r0);
    const unsigned p0 = (unsigned)pos_p[0] + t0;
    // The tile's last row sees the most blocks.
    if (b0 >= min((p0 + r0 + rn) / c, nbmax)) return;
    {
        float4 v[16];
#pragma unroll
        for (unsigned i = 0; i < 16u; ++i) {
            const unsigned idx = threadIdx.x + 128u * i, key = idx >> 5, c4 = idx & 31u;
            v[i] = b0 + key < nbmax ? *reinterpret_cast<const float4*>(bkeys + (u64)(b0 + key) * 128u + c4 * 4u) : make_float4(0.f, 0.f, 0.f, 0.f);
        }
#pragma unroll
        for (unsigned i = 0; i < 16u; ++i) {
            const unsigned idx = threadIdx.x + 128u * i, key = idx >> 5, c4 = idx & 31u;
            *reinterpret_cast<uint2*>(ksm + key * IDXM_LD + c4 * 4u) = idx_pack(v[i]);
        }
    }
    const unsigned warp = threadIdx.x >> 5, lane = threadIdx.x & 31u, gq = lane >> 2, t4 = lane & 3u;
    float sum[8][4];
#pragma unroll
    for (unsigned n = 0; n < 8u; ++n) sum[n][0] = sum[n][1] = sum[n][2] = sum[n][3] = 0.0f;
    for (unsigned h = 0; h < ih; ++h) {
        __syncthreads();   // the previous head's queries are consumed
        {
            float4 v[16];
#pragma unroll
            for (unsigned i = 0; i < 16u; ++i) {
                const unsigned idx = threadIdx.x + 128u * i, row = idx >> 5, c4 = idx & 31u;
                v[i] = row < rn ? *reinterpret_cast<const float4*>(qi + ((u64)(t0 + r0 + row) * ih + h) * 128u + c4 * 4u) : make_float4(0.f, 0.f, 0.f, 0.f);
            }
#pragma unroll
            for (unsigned i = 0; i < 16u; ++i) {
                const unsigned idx = threadIdx.x + 128u * i, row = idx >> 5, c4 = idx & 31u;
                *reinterpret_cast<uint2*>(qs + row * IDXM_LD + c4 * 4u) = idx_pack(v[i]);
            }
        }
        __syncthreads();
        float acc[8][4];
#pragma unroll
        for (unsigned n = 0; n < 8u; ++n) acc[n][0] = acc[n][1] = acc[n][2] = acc[n][3] = 0.0f;
#pragma unroll
        for (unsigned k0 = 0; k0 < 128u; k0 += 16u) {
            unsigned a[4];
            // Lane i gives row i % 8 of matrix i / 8: (rows 0-7, k), (rows 8-15, k), (rows 0-7, k + 8), (rows 8-15, k + 8).
            ldm4(a, qs + (warp * 16u + ((lane >> 3) & 1u) * 8u + (lane & 7u)) * IDXM_LD + k0 + (lane >> 4) * 8u);
#pragma unroll
            for (unsigned n = 0; n < 8u; n += 2u) {
                unsigned kb[4];   // keys n * 8 ..: k, k + 8; keys n * 8 + 8 ..: k, k + 8
                ldm4(kb, ksm + (n * 8u + (lane >> 4) * 8u + (lane & 7u)) * IDXM_LD + k0 + ((lane >> 3) & 1u) * 8u);
                q4_mma16816(acc[n], a, kb[0], kb[1]);
                q4_mma16816(acc[n + 1u], a, kb[2], kb[3]);
            }
        }
#pragma unroll
        for (unsigned n = 0; n < 8u; ++n)
#pragma unroll
            for (unsigned e = 0; e < 4u; ++e) sum[n][e] += fmaxf(acc[n][e], 0.0f);
    }
    const float scale = sqrtf((float)idim);
#pragma unroll
    for (unsigned n = 0; n < 8u; ++n)
#pragma unroll
        for (unsigned e = 0; e < 4u; ++e) {
            const unsigned row = warp * 16u + gq + (e >> 1) * 8u, b = b0 + n * 8u + t4 * 2u + (e & 1u), t = r0 + row;
            if (row < rn && b < nbmax && b < (p0 + t + 1u) / c) scores[(u64)t * nbmax + b] = sum[n][e] / scale;
        }
}

__global__ void fillf(float* p, size_t n, unsigned seed) {
    for (size_t i = blockIdx.x * 256ull + threadIdx.x; i < n; i += gridDim.x * 256ull) {
        unsigned long long z = i * 0x9E3779B97F4A7C15ull + seed; z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9ull; z ^= z >> 27;
        p[i] = (float)((z & 0xffff) / 32768.0 - 1.0);
    }
}
typedef void (*F)(const float*, const float*, float*, const int*, unsigned, unsigned, unsigned, unsigned, unsigned, unsigned);
int main() {
    const unsigned ih = 4, idim = 128, c = 4, nbmax = 51712, rows = 128;
    float *q, *k, *s; int* pos;
    CK(cudaMalloc(&q, (size_t)rows * ih * 128 * 4)); CK(cudaMalloc(&k, (size_t)nbmax * 128 * 4)); CK(cudaMalloc(&s, (size_t)rows * nbmax * 4)); CK(cudaMalloc(&pos, 4));
    fillf<<<256, 256>>>(q, (size_t)rows * ih * 128, 1); fillf<<<256, 256>>>(k, (size_t)nbmax * 128, 2);
    const int p0 = 206000; CK(cudaMemcpy(pos, &p0, 4, cudaMemcpyHostToDevice));
    F f[3] = {astral_q4_idx_score_mma, idx_u2, idx_ld}; const char* nm[3] = {"base", "u2", "u2+ldmatrix"};
    cudaStream_t st; CK(cudaStreamCreateWithFlags(&st, cudaStreamNonBlocking));
    cudaEvent_t e0, e1; CK(cudaEventCreate(&e0)); CK(cudaEventCreate(&e1));
    std::vector<unsigned> ref((size_t)rows * nbmax), got(ref.size());
    for (int a = 0; a < 3; a++) {
        CK(cudaMemset(s, 0, ref.size() * 4));
        f[a]<<<dim3((nbmax + 63) / 64, (rows + 63) / 64), 128, 0, st>>>(q, k, s, pos, ih, idim, c, nbmax, 0, rows);
        CK(cudaStreamSynchronize(st));
        auto& d = a ? got : ref; CK(cudaMemcpy(d.data(), s, d.size() * 4, cudaMemcpyDeviceToHost));
        size_t bad = 0, nz = 0; for (size_t i = 0; i < d.size(); i++) { bad += d[i] != ref[i]; nz += d[i] != 0; }
        cudaFuncAttributes at; CK(cudaFuncGetAttributes(&at, f[a]));
        printf("%-12s regs %d smem %zu differing %zu nonzero %zu\n", nm[a], at.numRegs, at.sharedSizeBytes, bad, nz);
    }
    std::mt19937 rng(3); std::vector<std::vector<double>> t(3); std::vector<int> o = {0, 1, 2};
    for (int r = 0; r < 600; r++) {
        std::shuffle(o.begin(), o.end(), rng);
        for (int a : o) {
            CK(cudaEventRecord(e0, st));
            for (int i = 0; i < 20; i++) f[a]<<<dim3((nbmax + 63) / 64, (rows + 63) / 64), 128, 0, st>>>(q, k, s, pos, ih, idim, c, nbmax, 0, rows);
            CK(cudaEventRecord(e1, st)); CK(cudaEventSynchronize(e1));
            float ms; CK(cudaEventElapsedTime(&ms, e0, e1)); if (r >= 50) t[a].push_back(ms * 1e3 / 20);
        }
    }
    for (int a = 0; a < 3; a++) { std::sort(t[a].begin(), t[a].end()); printf("%-12s median %.2f us p10 %.2f p90 %.2f\n", nm[a], t[a][t[a].size() / 2], t[a][t[a].size() / 10], t[a][t[a].size() * 9 / 10]); }
}
