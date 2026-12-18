// K22-N2 step 0 (k22n2_contract.json): mma.sync throughput of this GPU per accumulator form, 16 independent
// accumulator tiles per warp (as the 16 n-tiles of the v4 tile), 8 warps per block, 4 blocks per SM.
//   f32acc    m16n8k16 f16 x f16 -> f32 (the mma4 default)
//   f16acc    the same MMA with f16 accumulators
//   f16flush  f16 accumulators restarted every 4 MMAs and added to f32 ones (the pattern of the N2 kernels)
//   int8      m16n8k32 s8 x s8 -> s32, a check of the method (the 4090's int8 rate is 4x its f32-accumulate rate)
// Prints one line per kernel and repetition: "kernel NAME rep R ms X tflops Y". usage: n2_mma_bench [iters]
#include <cstdio>
#include <cstdlib>
#include <cuda_fp16.h>
#include <cuda_runtime.h>

#define CH 16
#define WARPS 8

__device__ __forceinline__ void mma_f32(float (&d)[4], unsigned a, unsigned b) {
    asm volatile("mma.sync.aligned.m16n8k16.row.col.f32.f16.f16.f32 {%0,%1,%2,%3}, {%4,%5,%6,%7}, {%8,%9}, {%0,%1,%2,%3};\n"
                 : "+f"(d[0]), "+f"(d[1]), "+f"(d[2]), "+f"(d[3])
                 : "r"(a), "r"(a), "r"(a), "r"(a), "r"(b), "r"(b));
}
__device__ __forceinline__ void mma_f16(unsigned (&d)[2], unsigned a, unsigned b) {
    asm volatile("mma.sync.aligned.m16n8k16.row.col.f16.f16.f16.f16 {%0,%1}, {%2,%3,%4,%5}, {%6,%7}, {%0,%1};\n"
                 : "+r"(d[0]), "+r"(d[1])
                 : "r"(a), "r"(a), "r"(a), "r"(a), "r"(b), "r"(b));
}
__device__ __forceinline__ void mma_i8(int (&d)[4], unsigned a, unsigned b) {
    asm volatile("mma.sync.aligned.m16n8k32.row.col.s32.s8.s8.s32 {%0,%1,%2,%3}, {%4,%5,%6,%7}, {%8,%9}, {%0,%1,%2,%3};\n"
                 : "+r"(d[0]), "+r"(d[1]), "+r"(d[2]), "+r"(d[3])
                 : "r"(a), "r"(a), "r"(a), "r"(a), "r"(b), "r"(b));
}
__device__ __forceinline__ float h2sum(unsigned u) {
    const float2 f = __half22float2(*reinterpret_cast<const __half2*>(&u));
    return f.x + f.y;
}

// Operands: f16 pairs near 2^-8 (products 2^-16, 16 per MMA): the f16 sums stay finite for any iters.
__global__ void __launch_bounds__(256) k_f32acc(float* out, int iters) {
    const unsigned v = 0x1c001c00u + (threadIdx.x & 1u);
    float d[CH][4];
#pragma unroll
    for (int c = 0; c < CH; ++c) d[c][0] = d[c][1] = d[c][2] = d[c][3] = 0.0f;
    for (int i = 0; i < iters; ++i) {
#pragma unroll
        for (int c = 0; c < CH; ++c) mma_f32(d[c], v, v);
    }
    float s = 0.0f;
#pragma unroll
    for (int c = 0; c < CH; ++c) s += d[c][0] + d[c][1] + d[c][2] + d[c][3];
    out[blockIdx.x * blockDim.x + threadIdx.x] = s;
}
__global__ void __launch_bounds__(256) k_f16acc(float* out, int iters) {
    const unsigned v = 0x1c001c00u + (threadIdx.x & 1u);
    unsigned d[CH][2];
#pragma unroll
    for (int c = 0; c < CH; ++c) d[c][0] = d[c][1] = 0u;
    for (int i = 0; i < iters; ++i) {
#pragma unroll
        for (int c = 0; c < CH; ++c) mma_f16(d[c], v, v);
    }
    float s = 0.0f;
#pragma unroll
    for (int c = 0; c < CH; ++c) s += h2sum(d[c][0]) + h2sum(d[c][1]);
    out[blockIdx.x * blockDim.x + threadIdx.x] = s;
}
__global__ void __launch_bounds__(256) k_f16flush(float* out, int iters) {
    const unsigned v = 0x1c001c00u + (threadIdx.x & 1u);
    float d[CH][4];
#pragma unroll
    for (int c = 0; c < CH; ++c) d[c][0] = d[c][1] = d[c][2] = d[c][3] = 0.0f;
    for (int i = 0; i < iters; i += 4) {
#pragma unroll
        for (int c = 0; c < CH; ++c) {
            unsigned h[2] = {0u, 0u};
#pragma unroll
            for (int s = 0; s < 4; ++s) mma_f16(h, v, v);
            const float2 lo = __half22float2(*reinterpret_cast<const __half2*>(&h[0]));
            const float2 hi = __half22float2(*reinterpret_cast<const __half2*>(&h[1]));
            d[c][0] += lo.x;
            d[c][1] += lo.y;
            d[c][2] += hi.x;
            d[c][3] += hi.y;
        }
    }
    float s = 0.0f;
#pragma unroll
    for (int c = 0; c < CH; ++c) s += d[c][0] + d[c][1] + d[c][2] + d[c][3];
    out[blockIdx.x * blockDim.x + threadIdx.x] = s;
}
__global__ void __launch_bounds__(256) k_int8(float* out, int iters) {
    const unsigned v = 0x01010101u + (threadIdx.x & 1u);
    int d[CH][4];
#pragma unroll
    for (int c = 0; c < CH; ++c) d[c][0] = d[c][1] = d[c][2] = d[c][3] = 0;
    for (int i = 0; i < iters; ++i) {
#pragma unroll
        for (int c = 0; c < CH; ++c) mma_i8(d[c], v, v);
    }
    float s = 0.0f;
#pragma unroll
    for (int c = 0; c < CH; ++c) s += (float)(d[c][0] + d[c][1] + d[c][2] + d[c][3]);
    out[blockIdx.x * blockDim.x + threadIdx.x] = s;
}

#define CK(x)                                                                          \
    do {                                                                               \
        cudaError_t e_ = (x);                                                          \
        if (e_ != cudaSuccess) {                                                       \
            fprintf(stderr, "%s:%d %s: %s\n", __FILE__, __LINE__, #x, cudaGetErrorString(e_)); \
            return 1;                                                                  \
        }                                                                              \
    } while (0)

int main(int argc, char** argv) {
    const int iters = argc > 1 ? atoi(argv[1]) : 8192;
    if (iters <= 0 || iters % 4) {
        fprintf(stderr, "iters must be a positive multiple of 4\n");
        return 2;
    }
    cudaDeviceProp p;
    CK(cudaGetDeviceProperties(&p, 0));
    const int blocks = p.multiProcessorCount * 4;
    float* out = nullptr;
    CK(cudaMalloc(&out, (size_t)blocks * 256 * sizeof(float)));
    cudaEvent_t e0, e1;
    CK(cudaEventCreate(&e0));
    CK(cudaEventCreate(&e1));
    struct K {
        const char* name;
        void (*f)(float*, int);
        double ops;   // per MMA
    } ks[] = {{"f32acc", k_f32acc, 2.0 * 16 * 8 * 16}, {"f16acc", k_f16acc, 2.0 * 16 * 8 * 16}, {"f16flush", k_f16flush, 2.0 * 16 * 8 * 16}, {"int8", k_int8, 2.0 * 16 * 8 * 32}};
    printf("gpu %s sms %d blocks %d warps_per_block %d tiles_per_warp %d iters %d\n", p.name, p.multiProcessorCount, blocks, WARPS, CH, iters);
    for (const K& k : ks) k.f<<<blocks, 32 * WARPS>>>(out, 64);   // warm-up
    CK(cudaDeviceSynchronize());
    for (int rep = 0; rep < 5; ++rep) {
        for (const K& k : ks) {
            CK(cudaEventRecord(e0));
            k.f<<<blocks, 32 * WARPS>>>(out, iters);
            CK(cudaEventRecord(e1));
            CK(cudaEventSynchronize(e1));
            CK(cudaGetLastError());
            float ms = 0.0f;
            CK(cudaEventElapsedTime(&ms, e0, e1));
            const double ops = (double)blocks * WARPS * iters * CH * k.ops;
            printf("kernel %s rep %d ms %.3f tflops %.1f\n", k.name, rep, ms, ops / (ms * 1e-3) / 1e12);
        }
    }
    float h = 0.0f;
    CK(cudaMemcpy(&h, out, sizeof(float), cudaMemcpyDeviceToHost));
    printf("sink %g\n", h);
    CK(cudaFree(out));
    return 0;
}
