// L1 microbench (v3.0.421): the dense Q8_0 GEMVs of a verify at the deployed shapes (N x K = 12288 x 2048 (30 a step),
// 2048 x 2304 (81), 9856 x 2048 (10), 1032 x 2048 (40)) at t = 1, 2, 4, 8 tokens: the deployed choice (gemv<2> per slot for one
// token or N < 2048; the shared x<B> kernel, with 4 rows a warp from N >= 4096) against shared x<B>r<R> on W-warp blocks.
// 40 weight sets per shape (past L2). Bit equality to gemv<2>. nvcc -O3 -arch=sm_89 -I <kernels-src/cu> l1_q8_bench.cu
#include "gemv.cu"
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>
#include <random>

GEMV_Q8_SHARED_R_ENTRY(q8_x1r2, 1, 2)
GEMV_Q8_SHARED_R_ENTRY(q8_x1r4, 1, 4)
GEMV_Q8_SHARED_R_ENTRY(q8_x2r8, 2, 8)
GEMV_Q8_SHARED_R_ENTRY(q8_x4r8, 4, 8)
GEMV_Q8_SHARED_R_ENTRY(q8_x1r8, 1, 8)

#define CK(x) do { cudaError_t err_ = (x); if (err_ != cudaSuccess) { printf("{\"error\":\"%s line %d\"}\n", cudaGetErrorString(err_), __LINE__); exit(1); } } while (0)
typedef void (*KS)(const u8*, const u8*, const float*, float*, unsigned, unsigned, unsigned, unsigned, const float*);
static const unsigned SETS = 40;

int main(int argc, char** argv) {
    const char* only = argc > 1 ? argv[1] : nullptr;
    std::mt19937 g(5);
    struct Shape { unsigned N, K, reps; } shapes[] = {{12288, 2048, 30}, {2048, 2304, 81}, {9856, 2048, 10}, {1032, 2048, 40}};
    const unsigned TM = 8;
    float *x, *y, *yr;
    CK(cudaMalloc(&x, (size_t)TM * 2304 * 4)); CK(cudaMalloc(&y, (size_t)TM * 12288 * 4)); CK(cudaMalloc(&yr, (size_t)TM * 12288 * 4));
    { std::vector<float> hx((size_t)TM * 2304); std::uniform_real_distribution<float> u(-1.f, 1.f); for (auto& v : hx) v = u(g); CK(cudaMemcpy(x, hx.data(), hx.size() * 4, cudaMemcpyHostToDevice)); }
    cudaStream_t st; CK(cudaStreamCreateWithFlags(&st, cudaStreamNonBlocking));
    KS shared[4][5] = {  // [B index 1,2,4,8][R index 1,2,4,8 -> 0..3]
        {nullptr, q8_x1r2, q8_x1r4, q8_x1r8, nullptr},
        {astral_gemv_q8_0_x2, astral_gemv_q8_0_x2r2, astral_gemv_q8_0_x2r4, q8_x2r8, nullptr},
        {astral_gemv_q8_0_x4, astral_gemv_q8_0_x4r2, astral_gemv_q8_0_x4r4, q8_x4r8, nullptr},
        {astral_gemv_q8_0_x8, astral_gemv_q8_0_x8r2, astral_gemv_q8_0_x8r4, nullptr, nullptr}};
    for (const Shape& sh : shapes) {
        const size_t qb = (size_t)sh.N * sh.K, ab = (size_t)sh.N * (sh.K / 32) * 2;
        std::vector<u8> hq(qb); std::vector<u16> ha(ab / 2);
        u8* dq[SETS]; u8* da[SETS];
        for (unsigned s = 0; s < SETS; ++s) {
            for (auto& v : hq) v = (u8)g();
            for (auto& v : ha) { const __half h = __float2half(0.001f + 0.001f * (g() % 100) / 100.f); memcpy(&v, &h, 2); }
            CK(cudaMalloc(&dq[s], qb)); CK(cudaMemcpy(dq[s], hq.data(), qb, cudaMemcpyHostToDevice));
            CK(cudaMalloc(&da[s], ab)); CK(cudaMemcpy(da[s], ha.data(), ab, cudaMemcpyHostToDevice));
        }
        for (unsigned t : {1u, 2u, 4u, 8u}) {
            const unsigned bi = t == 1 ? 0 : t == 2 ? 1 : t == 4 ? 2 : 3;
            // variants: (name, R, W) with R = 0 meaning the deployed choice
            struct V { char name[32]; int R; unsigned W; } vars[16]; int nv = 0;
            auto add = [&](int R, unsigned W) { V v; if (R == 0) snprintf(v.name, 32, "deployed"); else snprintf(v.name, 32, "x%ur%d_w%u", t, R, W); v.R = R; v.W = W; vars[nv++] = v; };
            add(0, 8);
            for (int R : {1, 2, 4, 8}) for (unsigned W : {2u, 4u, 8u}) { const int ri = R == 1 ? 0 : R == 2 ? 1 : R == 4 ? 2 : 3; if (shared[bi][ri]) add(R, W); }
            for (int vi = 0; vi < nv; ++vi) {
                const V& v = vars[vi];
                if (only && !strstr(v.name, only) && strcmp(v.name, "deployed")) continue;
                auto launch = [&](unsigned s, float* out, bool ref) {
                    if (ref || (v.R == 0 && (t == 1 || sh.N < 2048))) {
                        astral_gemv_q8_0<<<dim3((sh.N + 7) / 8, t), 256, 0, st>>>(dq[s], da[s], x, out, sh.N, sh.K, 0, 0, sh.K, nullptr, nullptr, 1);
                    } else if (v.R == 0) {
                        const int ri = sh.N >= 4096 ? 2 : 0; const unsigned R = sh.N >= 4096 ? 4 : 1;
                        shared[bi][ri]<<<dim3((sh.N + 8 * R - 1) / (8 * R), 1), 256, 0, st>>>(dq[s], da[s], x, out, sh.N, sh.K, sh.K, t, nullptr);
                    } else {
                        const int ri = v.R == 1 ? 0 : v.R == 2 ? 1 : v.R == 4 ? 2 : 3;
                        const unsigned rpb = v.W * v.R;
                        shared[bi][ri]<<<dim3((sh.N + rpb - 1) / rpb, 1), 32 * v.W, 0, st>>>(dq[s], da[s], x, out, sh.N, sh.K, sh.K, t, nullptr);
                    }
                };
                CK(cudaMemsetAsync(y, 0, (size_t)TM * 12288 * 4, st)); CK(cudaMemsetAsync(yr, 0, (size_t)TM * 12288 * 4, st));
                launch(3, yr, true); launch(3, y, false); CK(cudaStreamSynchronize(st)); CK(cudaGetLastError());
                std::vector<float> a((size_t)t * sh.N), b((size_t)t * sh.N);
                CK(cudaMemcpy(a.data(), yr, a.size() * 4, cudaMemcpyDeviceToHost)); CK(cudaMemcpy(b.data(), y, b.size() * 4, cudaMemcpyDeviceToHost));
                const bool same = memcmp(a.data(), b.data(), a.size() * 4) == 0;
                cudaGraph_t gr; cudaGraphExec_t ge;
                CK(cudaStreamBeginCapture(st, cudaStreamCaptureModeThreadLocal));
                for (unsigned k = 0; k < sh.reps; ++k) launch(k % SETS, y, false);
                CK(cudaStreamEndCapture(st, &gr)); CK(cudaGraphInstantiate(&ge, gr, 0));
                cudaEvent_t e0, e1; cudaEventCreate(&e0); cudaEventCreate(&e1);
                float best = 1e30f;
                for (int r = 0; r < 23; ++r) {
                    cudaEventRecord(e0, st); cudaGraphLaunch(ge, st); cudaEventRecord(e1, st); cudaEventSynchronize(e1);
                    float ms; cudaEventElapsedTime(&ms, e0, e1); if (r >= 3 && ms < best) best = ms;
                }
                CK(cudaGetLastError());
                const double bytes = (double)sh.reps * (qb + ab);
                printf("{\"test\":\"q8\",\"N\":%u,\"K\":%u,\"t\":%u,\"var\":\"%s\",\"bit_equal\":%s,\"us_each\":%.2f,\"gbs\":%.1f}\n", sh.N, sh.K, t, v.name, same ? "true" : "false", best * 1e3 / sh.reps, bytes / best / 1e6);
                fflush(stdout);
                cudaGraphExecDestroy(ge); cudaGraphDestroy(gr);
            }
        }
        for (unsigned s = 0; s < SETS; ++s) { cudaFree(dq[s]); cudaFree(da[s]); }
    }
    return 0;
}
