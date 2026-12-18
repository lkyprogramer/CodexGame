// Q4-16 roofline input: the RTX 4090's achievable DRAM read bandwidth (a 4 GiB buffer read with 16-byte loads, summed so the
// loads are kept) and device-to-device copy bandwidth (read + write counted), best of 20 after 3 warm-ups. nvcc -O3 -arch=sm_89.
#include <cstdio>
#include <cuda_runtime.h>
__global__ void rd(const float4* __restrict__ a, size_t n, float* out) {
    float s = 0.f;
    for (size_t i = blockIdx.x * (size_t)blockDim.x + threadIdx.x; i < n; i += (size_t)gridDim.x * blockDim.x) { float4 v = __ldg(a + i); s += v.x + v.y + v.z + v.w; }
    if (s == 12345.678f) *out = s;
}
int main() {
    const size_t bytes = 4ull << 30, n = bytes / 16;
    float4 *a, *b; float* o;
    if (cudaMalloc(&a, bytes) || cudaMalloc(&b, bytes / 2) || cudaMalloc(&o, 4)) { printf("alloc failed\n"); return 1; }
    cudaMemset(a, 0, bytes);
    int sms; cudaDeviceGetAttribute(&sms, cudaDevAttrMultiProcessorCount, 0);
    cudaEvent_t e0, e1; cudaEventCreate(&e0); cudaEventCreate(&e1);
    float best = 1e9f, bestc = 1e9f;
    for (int r = 0; r < 23; ++r) {
        cudaEventRecord(e0); rd<<<sms * 8, 512>>>(a, n, o); cudaEventRecord(e1); cudaEventSynchronize(e1);
        float ms; cudaEventElapsedTime(&ms, e0, e1); if (r >= 3 && ms < best) best = ms;
        cudaEventRecord(e0); cudaMemcpyAsync(b, a, bytes / 2, cudaMemcpyDeviceToDevice); cudaEventRecord(e1); cudaEventSynchronize(e1);
        cudaEventElapsedTime(&ms, e0, e1); if (r >= 3 && ms < bestc) bestc = ms;
    }
    printf("read %.1f GB/s (%.3f ms for %zu B); d2d copy %.1f GB/s read+write\n", bytes / best / 1e6, best, bytes, bytes / bestc / 1e6);
    return cudaGetLastError() != cudaSuccess;
}
