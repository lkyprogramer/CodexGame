// Q4-20 step 0: back-to-back gap of small kernels on one stream, launched one by one vs replayed as a CUDA graph.
// Each kernel reads and writes a small buffer (dependent chain), like the decode's small kernels.
#include <cstdio>
#include <cuda_runtime.h>
__global__ void k_small(float* x, int n, int iters) {
    for (int i = blockIdx.x * blockDim.x + threadIdx.x; i < n; i += gridDim.x * blockDim.x) {
        float v = x[i];
        for (int j = 0; j < iters; ++j) v = v * 0.999f + 0.001f;
        x[i] = v;
    }
}
int main() {
    const int N = 1074, n = 8192;
    float* x; cudaMalloc(&x, n * sizeof(float)); cudaMemset(x, 0, n * sizeof(float));
    cudaStream_t s; cudaStreamCreateWithFlags(&s, cudaStreamNonBlocking);
    cudaEvent_t a, b; cudaEventCreate(&a); cudaEventCreate(&b);
    for (int iters : {1, 64}) {
        for (int grid : {4, 32, 128}) {
            auto run = [&](void) { for (int i = 0; i < N; ++i) k_small<<<grid, 256, 0, s>>>(x, n, iters); };
            run(); cudaStreamSynchronize(s);
            float best_s = 1e9f;
            for (int r = 0; r < 20; ++r) { cudaEventRecord(a, s); run(); cudaEventRecord(b, s); cudaEventSynchronize(b); float ms; cudaEventElapsedTime(&ms, a, b); if (ms < best_s) best_s = ms; }
            cudaGraph_t g; cudaGraphExec_t ge;
            cudaStreamBeginCapture(s, cudaStreamCaptureModeGlobal); run(); cudaStreamEndCapture(s, &g);
            cudaGraphInstantiate(&ge, g, 0);
            cudaGraphLaunch(ge, s); cudaStreamSynchronize(s);
            float best_g = 1e9f;
            for (int r = 0; r < 20; ++r) { cudaEventRecord(a, s); cudaGraphLaunch(ge, s); cudaEventRecord(b, s); cudaEventSynchronize(b); float ms; cudaEventElapsedTime(&ms, a, b); if (ms < best_g) best_g = ms; }
            printf("iters %2d grid %3d: %d kernels stream %.3f ms (%.2f us/kernel), graph %.3f ms (%.2f us/kernel), saved %.3f ms\n",
                   iters, grid, N, best_s, best_s * 1e3 / N, best_g, best_g * 1e3 / N, best_s - best_g);
            cudaGraphExecDestroy(ge); cudaGraphDestroy(g);
        }
    }
    printf("err %s\n", cudaGetErrorString(cudaGetLastError()));
    return 0;
}
