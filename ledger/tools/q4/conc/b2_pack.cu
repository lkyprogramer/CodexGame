// B2, second step: the hyper-connection matrices in 12 bits a value against the engine's few-row kernels (3f492902, included), bit for bit.
// A value v is kept as the f16 of v 2^s (s so that the largest is below 2: bit 14 is then always clear) without its low three mantissa bits, which a BF16
// value never has: 7 mantissa bits and the low exponent bit in a byte plane, 3 exponent bits and the sign in a nibble plane. Decoding is shifts and
// masks, no conversion. Dot products come out times 2^s exactly (f16 products summed in f32), so one multiplication at the end gives the same bits.
// 81 pairs (down 260 x 8192, up 8192 x 256) with their own memory in one CUDA graph; the same random values for every layer.
// Build: nvcc -O3 -std=c++17 --expt-relaxed-constexpr -gencode arch=compute_89,code=sm_89 -I <kernels-src/cu> b2_pack.cu
#include "gemv.cu"
#include "qwen4.cu"
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>
#include <algorithm>
#define CK(x) do { cudaError_t e_ = (x); if (e_ != cudaSuccess) { fprintf(stderr, "%s:%d %s\n", __FILE__, __LINE__, cudaGetErrorString(e_)); exit(1); } } while (0)


#define SC 6   // s
// byte plane word w, half p (0, 1); nibble word n, field i (0..3): two values
template <unsigned P, unsigned I> __device__ __forceinline__ unsigned dec(unsigned w, unsigned n) {
    const unsigned m = (P ? w >> 5 : w << 3) & 0x07f807f8u;
    const unsigned e = I == 3 ? n >> 1 : n << ((11u - 4u * I) & 31u), g = n << (12u - 4u * I);
    return m | (e & 0x38003800u) | (g & 0x80008000u);
}
__global__ void __launch_bounds__(1024) down_p(const u8* __restrict__ qs, const float* __restrict__ x, float* __restrict__ y, unsigned N, unsigned K, unsigned x_stride, unsigned T) {
    __shared__ float red[32][16][8];
    const unsigned warp = threadIdx.x >> 5, lane = threadIdx.x & 31u, g = lane >> 2, t4 = lane & 3u, n0 = blockIdx.x * 16u;
    const unsigned ra = min(n0 + g, N - 1u), rb = min(n0 + g + 8u, N - 1u), RB = K + K / 2u;
    const u8 *pa = qs + (u64)ra * RB, *pb = qs + (u64)rb * RB;
    const bool tok = g < T;
    const float* xr = x + (u64)(tok ? g : 0u) * x_stride + 4u * t4;
    float acc[4] = {0.0f, 0.0f, 0.0f, 0.0f};
#pragma unroll
    for (unsigned j = 0; j < 4u; ++j) {
        const unsigned q = j * 32u + warp, lo = q * 64u + t4 * 16u, hi = K + q * 32u + t4 * 8u;
        const uint4 la = __ldg(reinterpret_cast<const uint4*>(pa + lo)), lb = __ldg(reinterpret_cast<const uint4*>(pb + lo));
        const uint2 ha = __ldg(reinterpret_cast<const uint2*>(pa + hi)), hb = __ldg(reinterpret_cast<const uint2*>(pb + hi));
        float4 xv[4];
#pragma unroll
        for (unsigned i = 0; i < 4u; ++i) xv[i] = tok ? __ldg(reinterpret_cast<const float4*>(xr + 16u * ((4u * j + i) * 32u + warp))) : make_float4(0.f, 0.f, 0.f, 0.f);
        const unsigned wa[4] = {la.x, la.y, la.z, la.w}, wb[4] = {lb.x, lb.y, lb.z, lb.w};
#pragma unroll
        for (unsigned i = 0; i < 4u; ++i) {
            const unsigned na = i < 2u ? ha.x : ha.y, nb = i < 2u ? hb.x : hb.y;
            const unsigned a[4] = {i & 1u ? dec<0, 2>(wa[i], na) : dec<0, 0>(wa[i], na), i & 1u ? dec<0, 2>(wb[i], nb) : dec<0, 0>(wb[i], nb),
                                   i & 1u ? dec<1, 3>(wa[i], na) : dec<1, 1>(wa[i], na), i & 1u ? dec<1, 3>(wb[i], nb) : dec<1, 1>(wb[i], nb)};
            mma_f16(acc, a, f16x2_rn(make_float2(xv[i].x, xv[i].y)), f16x2_rn(make_float2(xv[i].z, xv[i].w)));
        }
    }
    red[warp][g][2u * t4] = acc[0]; red[warp][g][2u * t4 + 1u] = acc[1]; red[warp][g + 8u][2u * t4] = acc[2]; red[warp][g + 8u][2u * t4 + 1u] = acc[3];
    __syncthreads();
    if (threadIdx.x < 128u) {
        const unsigned r = threadIdx.x >> 3, t = threadIdx.x & 7u;
        float s = red[0][r][t];
#pragma unroll
        for (unsigned w = 1; w < 32u; ++w) s += red[w][r][t];
        if (n0 + r < N && t < T) y[(u64)t * N + n0 + r] = s * (1.0f / (1u << SC));
    }
}
__global__ void __launch_bounds__(256) up_p(const float* __restrict__ n, const float* __restrict__ dz, unsigned dz_stride, const u8* __restrict__ up, unsigned R, float* __restrict__ in, float* __restrict__ inj, unsigned S, unsigned H, unsigned T) {
    __shared__ __align__(16) __half at[8][264];
    __shared__ float dot[2][4][16][8];
    const unsigned warp = threadIdx.x >> 5, lane = threadIdx.x & 31u, g = lane >> 2, t4 = lane & 3u, i0 = blockIdx.x * 16u;
    const unsigned k = warp >> 1, h = warp & 1u;
    const float inv_s = 1.0f / (float)S;
    const u8* pa = up + ((u64)k * H + i0 + g) * 384u + 192u * h;
    const u8* pb = pa + 8u * 384u;
    const uint4 l[4] = {__ldg(reinterpret_cast<const uint4*>(pa + 32u * t4)), __ldg(reinterpret_cast<const uint4*>(pa + 32u * t4 + 16u)), __ldg(reinterpret_cast<const uint4*>(pb + 32u * t4)), __ldg(reinterpret_cast<const uint4*>(pb + 32u * t4 + 16u))};
    const uint4 ha = __ldg(reinterpret_cast<const uint4*>(pa + 128u + 16u * t4)), hb = __ldg(reinterpret_cast<const uint4*>(pb + 128u + 16u * t4));
    for (unsigned c = threadIdx.x; c < 8u * 256u; c += 256u) { const unsigned tt = c >> 8, r = c & 255u; at[tt][r] = __float2half_rn(tt < T ? silu(dz[(u64)tt * dz_stride + r] * inv_s) : 0.0f); }
    if (inj && blockIdx.x == 0 && threadIdx.x < 32u) { const unsigned tt = threadIdx.x >> 2, kk = threadIdx.x & 3u; if (tt < T) inj[(u64)tt * S + kk] = 2.0f * sigm(dz[(u64)tt * dz_stride + R + kk] * inv_s); }
    __syncthreads();
    float acc[4] = {0.0f, 0.0f, 0.0f, 0.0f};
    const unsigned wa[8] = {l[0].x, l[0].y, l[0].z, l[0].w, l[1].x, l[1].y, l[1].z, l[1].w}, wb[8] = {l[2].x, l[2].y, l[2].z, l[2].w, l[3].x, l[3].y, l[3].z, l[3].w};
    const unsigned na[4] = {ha.x, ha.y, ha.z, ha.w}, nb[4] = {hb.x, hb.y, hb.z, hb.w};
#pragma unroll
    for (unsigned s = 0; s < 8u; ++s) {
        const unsigned cb = 128u * h + 16u * s + 2u * t4, qa = na[s >> 1], qb = nb[s >> 1];
        const unsigned a[4] = {s & 1u ? dec<0, 2>(wa[s], qa) : dec<0, 0>(wa[s], qa), s & 1u ? dec<0, 2>(wb[s], qb) : dec<0, 0>(wb[s], qb),
                               s & 1u ? dec<1, 3>(wa[s], qa) : dec<1, 1>(wa[s], qa), s & 1u ? dec<1, 3>(wb[s], qb) : dec<1, 1>(wb[s], qb)};
        hc_mma16816(acc, a, *reinterpret_cast<const unsigned*>(&at[g][cb]), *reinterpret_cast<const unsigned*>(&at[g][cb + 8u]));
    }
    dot[h][k][g][2u * t4] = acc[0]; dot[h][k][g][2u * t4 + 1u] = acc[1]; dot[h][k][g + 8u][2u * t4] = acc[2]; dot[h][k][g + 8u][2u * t4 + 1u] = acc[3];
    __syncthreads();
    if (threadIdx.x < 128u) {
        const unsigned r = threadIdx.x >> 3, t = threadIdx.x & 7u;
        if (t < T) {
            float o = 0.0f;
#pragma unroll
            for (unsigned kk = 0; kk < 4u; ++kk) o = fmaf(sigm((dot[0][kk][r][t] + dot[1][kk][r][t]) * (1.0f / (1u << SC))), n[((u64)t * 4u + kk) * H + i0 + r], o);
            in[(u64)t * H + i0 + r] = o * inv_s;
        }
    }
}
__global__ void fill_f(float* p, u64 n) {
    for (u64 i = blockIdx.x * (u64)blockDim.x + threadIdx.x; i < n; i += (u64)blockDim.x * gridDim.x) { unsigned h = (unsigned)i * 2654435761u; h ^= h >> 15; p[i] = ((h & 0xffffu) / 65536.0f - 0.5f); }
}

typedef std::vector<unsigned short> V16; typedef std::vector<unsigned char> V8;
static void enc(unsigned short v, unsigned& lo, unsigned& ni) {   // BF16 -> byte, nibble
    const unsigned e = (v >> 7) & 255u, f = e ? e - 127u + SC + 15u : 0u;   // f16 exponent field of v 2^s
    if (e && (f < 1u || f > 15u)) { fprintf(stderr, "out of range\n"); exit(1); }
    lo = (v & 127u) | ((f & 1u) << 7); ni = (f >> 1) | ((v >> 15) << 3);
}
static void put(V8& d, size_t lo, size_t nib, unsigned pair, unsigned half, unsigned fld, unsigned l, unsigned n) { d[lo + half * 2 + pair] = (unsigned char)l; const unsigned sh = 4 * fld + 16 * half; d[nib + sh / 8] |= (unsigned char)(n << (sh % 8)); }
int main() {
    const unsigned L = 81, H = 2048, R = 256, N = 260, K = 8192; const u64 DE = (u64)N * K, UE = (u64)4 * H * R, DP = DE / 2 * 3, UP = UE / 2 * 3;
    V16 hd(DE), hu(UE); V8 pd(DP), pu(UP); unsigned st0 = 12345u;
    auto rnd = [&] { st0 ^= st0 << 13; st0 ^= st0 >> 17; st0 ^= st0 << 5; const unsigned h = st0 >> 3; return (unsigned short)(((h & 1u) << 15) | ((112u + ((h >> 1) % 9u)) << 7) | ((h >> 8) & 127u)); };
    for (auto& v : hd) v = rnd(); for (auto& v : hu) v = rnd();
    unsigned l, n4;
    for (u64 r = 0; r < N; ++r) for (unsigned c = 0; c < K; ++c) { const unsigned ch = c / 16, w = ch % 32, j = ch / 32, q = (j / 4) * 32 + w, sub = j % 4, t4 = (c % 16) / 4, v = c % 4; enc(hd[r * K + c], l, n4); const size_t b = r * (K + K / 2); put(pd, b + q * 64 + t4 * 16 + sub * 4, b + K + q * 32 + t4 * 8 + (sub / 2) * 4, v >> 1, v & 1, (sub % 2) * 2 + (v >> 1), l, n4); }
    for (u64 r = 0; r < 4 * H; ++r) for (unsigned c = 0; c < R; ++c) { const unsigned hh = c / 128, s = (c % 128) / 16, q = c % 16, p = q >= 8, t4 = (q % 8) / 2; enc(hu[r * R + c], l, n4); const size_t b = r * 384 + hh * 192; put(pu, b + t4 * 32 + s * 4, b + 128 + t4 * 16 + (s / 2) * 4, p, q & 1, (s % 2) * 2 + p, l, n4); }
    u16 *dn, *up; u8 *dp, *upk; CK(cudaMalloc(&dn, DE * L * 2)); CK(cudaMalloc(&up, UE * L * 2)); CK(cudaMalloc(&dp, DP * L)); CK(cudaMalloc(&upk, UP * L));
    for (unsigned i = 0; i < L; ++i) { CK(cudaMemcpy(dn + DE * i, hd.data(), DE * 2, cudaMemcpyHostToDevice)); CK(cudaMemcpy(up + UE * i, hu.data(), UE * 2, cudaMemcpyHostToDevice)); CK(cudaMemcpy(dp + DP * i, pd.data(), DP, cudaMemcpyHostToDevice)); CK(cudaMemcpy(upk + UP * i, pu.data(), UP, cudaMemcpyHostToDevice)); }
    float *n, *dz, *in, *inj, *y; CK(cudaMalloc(&n, 8ull * K * 4)); CK(cudaMalloc(&dz, 8ull * N * 4)); CK(cudaMalloc(&y, 8ull * N * 4)); CK(cudaMalloc(&in, 8ull * H * 4)); CK(cudaMalloc(&inj, 32 * 4)); fill_f<<<64, 256>>>(n, 8ull * K);
    cudaStream_t st; CK(cudaStreamCreate(&st)); cudaEvent_t e0, e1; CK(cudaEventCreate(&e0)); CK(cudaEventCreate(&e1));
    for (unsigned T : {2u, 3u, 5u, 8u}) {   // the same bits
        std::vector<float> a(8 * N), b(8 * N), c(8 * H), d(8 * H); CK(cudaMemset(y, 0, 8 * N * 4)); CK(cudaMemset(in, 0, 8 * H * 4));
        astral_gemv_bf16_mma<<<(N + 15) / 16, 1024>>>((const u8*)dn, n, dz, N, K, K, T, nullptr); CK(cudaMemcpy(a.data(), dz, T * N * 4, cudaMemcpyDeviceToHost));
        down_p<<<(N + 15) / 16, 1024>>>(dp, n, y, N, K, K, T); CK(cudaMemcpy(b.data(), y, T * N * 4, cudaMemcpyDeviceToHost));
        astral_q4_hc_mix_s4r256_tc<<<H / 16, 256>>>(n, dz, N, up, R, in, inj, 4, H, T); CK(cudaMemcpy(c.data(), in, T * H * 4, cudaMemcpyDeviceToHost));
        up_p<<<H / 16, 256>>>(n, dz, N, upk, R, in, inj, 4, H, T); CK(cudaMemcpy(d.data(), in, T * H * 4, cudaMemcpyDeviceToHost));
        unsigned x = 0, z = 0; for (unsigned i = 0; i < T * N; ++i) x += memcmp(&a[i], &b[i], 4) != 0; for (unsigned i = 0; i < T * H; ++i) z += memcmp(&c[i], &d[i], 4) != 0;
        printf("T %u different values: down %u of %u, up %u of %u (first %g %g, %g %g)\n", T, x, T * N, z, T * H, a[0], b[0], c[0], d[0]);
    }
    auto run = [&](int d, int u, unsigned T) {
        for (unsigned i = 0; i < L; ++i) {
            if (d == 0) astral_gemv_bf16_mma<<<(N + 15) / 16, 1024, 0, st>>>((const u8*)(dn + DE * i), n, dz, N, K, K, T, nullptr); else if (d == 1) down_p<<<(N + 15) / 16, 1024, 0, st>>>(dp + DP * i, n, dz, N, K, K, T);
            if (u == 0) astral_q4_hc_mix_s4r256_tc<<<H / 16, 256, 0, st>>>(n, dz, N, up + UE * i, R, in, inj, 4, H, T); else if (u == 1) up_p<<<H / 16, 256, 0, st>>>(n, dz, N, upk + UP * i, R, in, inj, 4, H, T);
        }
    };
    struct A { const char* name; int d, u; }; const A V[] = {{"down engine", 0, -1}, {"down packed", 1, -1}, {"up engine", -1, 0}, {"up packed", -1, 1}, {"both engine", 0, 0}, {"both packed", 1, 1}};
    for (unsigned T : {3u, 5u, 8u}) {
        std::vector<cudaGraphExec_t> G;
        for (const A& a : V) { cudaGraph_t g; cudaGraphExec_t x; CK(cudaStreamBeginCapture(st, cudaStreamCaptureModeGlobal)); run(a.d, a.u, T); CK(cudaStreamEndCapture(st, &g)); CK(cudaGraphInstantiate(&x, g, 0)); G.push_back(x); }
        std::vector<std::vector<float>> t(G.size());
        for (int r = 0; r < 205; ++r) for (size_t i = 0; i < G.size(); ++i) { CK(cudaEventRecord(e0, st)); CK(cudaGraphLaunch(G[i], st)); CK(cudaEventRecord(e1, st)); CK(cudaEventSynchronize(e1)); float ms; CK(cudaEventElapsedTime(&ms, e0, e1)); if (r >= 5) t[i].push_back(ms); }
        for (size_t i = 0; i < G.size(); ++i) { std::sort(t[i].begin(), t[i].end()); printf("T %u %-12s %.4f ms a round (p25 %.4f p75 %.4f)\n", T, V[i].name, t[i][t[i].size() / 2], t[i][t[i].size() / 4], t[i][t[i].size() * 3 / 4]); }
        fflush(stdout);
    }
    return 0;
}
