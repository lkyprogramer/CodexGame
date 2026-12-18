// L0b (v3.0.420, measurement only): the RTX 4090's achievable ceilings for the limit plan's per-class gap accounting
// (docs/Qwen4_4090_Limit_First_Plan_20261213.md §3). nvcc -O3 -arch=sm_89 -o l0_ceil l0_ceil.cu -lcublasLt
//   read   one streaming-read kernel of B bytes (16-byte __ldg loads, summed so they are kept), B = 64 KiB .. 1 GiB; per B the
//          best of a grid sweep; timed as a CUDA graph of 64 back-to-back launches, so the per-launch fixed cost is included
//          as in a decode graph. Reports us per launch and GB/s.
//   empty  a graph of 1,024 empty kernel nodes (1 block of 32 threads): the cost of one node.
//   gemm   cuBLASLt at the prefill shapes (m = output features, n = tokens, k = input features): INT8 (s8 x s8 -> s32, TN)
//          and FP16 / BF16 (f32 accumulate, TN); best of the heuristic's top 8 algorithms, each the best of 10 after 3 warm-ups.
// Prints one JSON object per line.
#include <cstdio>
#include <cstdint>
#include <vector>
#include <cuda_runtime.h>
#include <cuda_fp16.h>
#include <cublasLt.h>

#define CK(x) do { cudaError_t e = (x); if (e != cudaSuccess) { printf("{\"error\":\"%s line %d\"}\n", cudaGetErrorString(e), __LINE__); return 1; } } while (0)

__global__ void rd(const float4* __restrict__ a, size_t n, float* out) {
    float s = 0.f;
    for (size_t i = blockIdx.x * (size_t)blockDim.x + threadIdx.x; i < n; i += (size_t)gridDim.x * blockDim.x) { float4 v = __ldg(a + i); s += v.x + v.y + v.z + v.w; }
    if (s == 12345.678f) *out = s;
}
__global__ void empty_k(int* p) { if (threadIdx.x == 1000) *p = 1; }

static float graph_ms(cudaStream_t st, cudaGraphExec_t ge, int reps) {
    cudaEvent_t e0, e1; cudaEventCreate(&e0); cudaEventCreate(&e1);
    float best = 1e30f;
    for (int r = 0; r < reps + 3; ++r) {
        cudaEventRecord(e0, st); cudaGraphLaunch(ge, st); cudaEventRecord(e1, st); cudaEventSynchronize(e1);
        float ms; cudaEventElapsedTime(&ms, e0, e1); if (r >= 3 && ms < best) best = ms;
    }
    cudaEventDestroy(e0); cudaEventDestroy(e1);
    return best;
}

static int gemm(cublasLtHandle_t lt, void* ws, size_t wsb, const char* kind, int m, int n, int k, cudaStream_t st) {
    bool i8 = kind[0] == 'i';
    cudaDataType_t ab = i8 ? CUDA_R_8I : (kind[0] == 'f' ? CUDA_R_16F : CUDA_R_16BF), cd = i8 ? CUDA_R_32I : ab;
    cublasComputeType_t ct = i8 ? CUBLAS_COMPUTE_32I : CUBLAS_COMPUTE_32F;
    cudaDataType_t sc = i8 ? CUDA_R_32I : CUDA_R_32F;
    size_t es = i8 ? 1 : 2, cs = i8 ? 4 : 2;
    void *A, *B, *C;
    CK(cudaMalloc(&A, (size_t)k * m * es)); CK(cudaMalloc(&B, (size_t)k * n * es)); CK(cudaMalloc(&C, (size_t)m * n * cs));
    cudaMemset(A, 1, (size_t)k * m * es); cudaMemset(B, 1, (size_t)k * n * es);
    cublasLtMatmulDesc_t d; cublasLtMatmulDescCreate(&d, ct, sc);
    cublasOperation_t t = CUBLAS_OP_T, nn = CUBLAS_OP_N;
    cublasLtMatmulDescSetAttribute(d, CUBLASLT_MATMUL_DESC_TRANSA, &t, sizeof t);
    cublasLtMatmulDescSetAttribute(d, CUBLASLT_MATMUL_DESC_TRANSB, &nn, sizeof nn);
    cublasLtMatrixLayout_t la, lb, lc;
    cublasLtMatrixLayoutCreate(&la, ab, k, m, k); cublasLtMatrixLayoutCreate(&lb, ab, k, n, k); cublasLtMatrixLayoutCreate(&lc, cd, m, n, m);
    cublasLtMatmulPreference_t pr; cublasLtMatmulPreferenceCreate(&pr);
    cublasLtMatmulPreferenceSetAttribute(pr, CUBLASLT_MATMUL_PREF_MAX_WORKSPACE_BYTES, &wsb, sizeof wsb);
    cublasLtMatmulHeuristicResult_t h[8]; int nh = 0;
    cublasLtMatmulAlgoGetHeuristic(lt, d, la, lb, lc, lc, pr, 8, h, &nh);
    int32_t ai = 1, bi = 0; float af = 1.f, bf = 0.f;
    const void* al = i8 ? (const void*)&ai : (const void*)&af; const void* be = i8 ? (const void*)&bi : (const void*)&bf;
    cudaEvent_t e0, e1; cudaEventCreate(&e0); cudaEventCreate(&e1);
    float best = 1e30f; int ok = 0;
    for (int a = 0; a < nh; ++a) {
        for (int r = 0; r < 13; ++r) {
            cudaEventRecord(e0, st);
            cublasStatus_t s = cublasLtMatmul(lt, d, al, A, la, B, lb, be, C, lc, C, lc, &h[a].algo, ws, wsb, st);
            cudaEventRecord(e1, st); cudaEventSynchronize(e1);
            if (s != CUBLAS_STATUS_SUCCESS) break;
            float ms; cudaEventElapsedTime(&ms, e0, e1); if (r >= 3 && ms < best) { best = ms; ok = 1; }
        }
    }
    double ops = 2.0 * m * n * k;
    printf("{\"test\":\"gemm\",\"kind\":\"%s\",\"m\":%d,\"n\":%d,\"k\":%d,\"algos\":%d,\"ok\":%d,\"ms\":%.4f,\"tops\":%.1f}\n", kind, m, n, k, nh, ok, best, ok ? ops / best / 1e9 : 0.0);
    cudaFree(A); cudaFree(B); cudaFree(C);
    cublasLtMatmulPreferenceDestroy(pr); cublasLtMatrixLayoutDestroy(la); cublasLtMatrixLayoutDestroy(lb); cublasLtMatrixLayoutDestroy(lc); cublasLtMatmulDescDestroy(d);
    return 0;
}

int main() {
    int sms; cudaDeviceGetAttribute(&sms, cudaDevAttrMultiProcessorCount, 0);
    int clk; cudaDeviceGetAttribute(&clk, cudaDevAttrMemoryClockRate, 0);
    printf("{\"test\":\"device\",\"sms\":%d,\"mem_clock_khz\":%d}\n", sms, clk);
    cudaStream_t st; CK(cudaStreamCreateWithFlags(&st, cudaStreamNonBlocking));
    const size_t maxb = 1ull << 30;
    float4* a; float* o; int* ip;
    CK(cudaMalloc(&a, maxb)); CK(cudaMalloc(&o, 4)); CK(cudaMalloc(&ip, 4)); cudaMemset(a, 0, maxb);
    // read sweep
    for (size_t b = 64ull << 10; b <= maxb; b *= 2) {
        size_t n = b / 16; float best = 1e30f; int bg = 0, bt = 0;
        for (int th : {128, 256, 512}) for (int mul : {1, 2, 4, 8, 16}) {
            int g = sms * mul; size_t need = (n + th - 1) / th; if ((size_t)g > need) g = (int)need; if (g < 1) g = 1;
            int L = b >= (256ull << 20) ? 8 : 64;
            cudaGraph_t gr; cudaGraphExec_t ge;
            CK(cudaStreamBeginCapture(st, cudaStreamCaptureModeThreadLocal));
            for (int i = 0; i < L; ++i) rd<<<g, th, 0, st>>>(a, n, o);
            CK(cudaStreamEndCapture(st, &gr)); CK(cudaGraphInstantiate(&ge, gr, 0));
            float ms = graph_ms(st, ge, 10) / L;
            if (ms < best) { best = ms; bg = g; bt = th; }
            cudaGraphExecDestroy(ge); cudaGraphDestroy(gr);
        }
        printf("{\"test\":\"read\",\"bytes\":%zu,\"us\":%.3f,\"gbs\":%.1f,\"grid\":%d,\"block\":%d}\n", b, best * 1e3, b / best / 1e6, bg, bt);
    }
    // empty-node graph
    {
        const int L = 1024; cudaGraph_t gr; cudaGraphExec_t ge;
        CK(cudaStreamBeginCapture(st, cudaStreamCaptureModeThreadLocal));
        for (int i = 0; i < L; ++i) empty_k<<<1, 32, 0, st>>>(ip);
        CK(cudaStreamEndCapture(st, &gr)); CK(cudaGraphInstantiate(&ge, gr, 0));
        float ms = graph_ms(st, ge, 20);
        printf("{\"test\":\"empty\",\"nodes\":%d,\"us_per_node\":%.3f}\n", L, ms * 1e3 / L);
        cudaGraphExecDestroy(ge); cudaGraphDestroy(gr);
    }
    cudaFree(a);
    // gemm at the prefill shapes (tokens n = 4096 unless noted)
    cublasLtHandle_t lt; cublasLtCreate(&lt);
    size_t wsb = 64ull << 20; void* ws; CK(cudaMalloc(&ws, wsb));
    struct S { int m, n, k; } shapes[] = {{12352, 4096, 2048}, {2048, 4096, 4096}, {8192, 4096, 2048}, {4096, 4096, 2048}, {1024, 4096, 2048},
                                          {2048, 4096, 512}, {1024, 128, 2048}, {2048, 128, 512}, {8192, 512, 2048}, {12352, 512, 2048}};
    for (const char* kind : {"int8", "f16", "bf16"})
        for (auto& s : shapes) if (gemm(lt, ws, wsb, kind, s.m, s.n, s.k, st)) return 1;
    return cudaGetLastError() != cudaSuccess;
}
