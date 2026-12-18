// L3 step 0 (v3.0.452): what a persistent decode kernel would pay per op boundary on this card, against a CUDA graph.
// (a) graph: K dependent small kernels replayed as one graph (the deployed decode's form), per kernel;
// (b) persistent, atomic grid barrier (sense reversal on a global counter, every block spins on a volatile flag), per barrier;
// (c) persistent, cooperative groups grid.sync() (cooperative launch), per sync;
// (d) persistent, one-producer flag hand-off (block 0 writes, the rest wait on a flag word): the cheapest dependency, per phase.
// Each phase does the same tiny work (read, update, write one float per thread over n floats), so (a) - (b) is what a persistent
// kernel saves per boundary. Grids 33 / 64 / 128 / 256 blocks of 256 threads (128 SMs; 256 = two per SM).
#include <cstdio>
#include <cuda_runtime.h>
#include <cooperative_groups.h>
namespace cg = cooperative_groups;

__device__ __forceinline__ void work(float* x, int n) {
    for (int i = blockIdx.x * blockDim.x + threadIdx.x; i < n; i += gridDim.x * blockDim.x) x[i] = x[i] * 0.999f + 0.001f;
}
__global__ void k_small(float* x, int n) { work(x, n); }

__device__ __forceinline__ void grid_barrier(unsigned* count, volatile unsigned* sense, unsigned& local) {
    __syncthreads();
    if (threadIdx.x == 0) {
        local ^= 1u;
        __threadfence();
        if (atomicAdd(count, 1u) == gridDim.x - 1) { *count = 0; __threadfence(); *sense = local; }
        else { while (*sense != local) { } }
        __threadfence();
    }
    __syncthreads();
}
__global__ void k_persist_atomic(float* x, int n, int phases, unsigned* count, unsigned* sense) {
    unsigned local = *((volatile unsigned*)sense);
    for (int p = 0; p < phases; ++p) { work(x, n); grid_barrier(count, sense, local); }
}
__global__ void k_persist_coop(float* x, int n, int phases) {
    cg::grid_group g = cg::this_grid();
    for (int p = 0; p < phases; ++p) { work(x, n); g.sync(); }
}
__global__ void k_persist_flag(float* x, int n, int phases, volatile unsigned* flag) {
    for (int p = 0; p < phases; ++p) {
        if (blockIdx.x == 0) {
            work(x, n);  // only the producer works here: the hand-off latency alone
            __syncthreads();
            if (threadIdx.x == 0) { __threadfence(); *flag = p + 1; }
        } else {
            if (threadIdx.x == 0) { while (*flag < (unsigned)(p + 1)) { } }
            __syncthreads();
        }
    }
}

int main() {
    const int K = 1000, n = 8192, reps = 30;
    float* x; cudaMalloc(&x, n * sizeof(float)); cudaMemset(x, 0, n * sizeof(float));
    unsigned *cnt, *sense, *flag;
    cudaMalloc(&cnt, 4); cudaMalloc(&sense, 4); cudaMalloc(&flag, 4);
    cudaStream_t s; cudaStreamCreateWithFlags(&s, cudaStreamNonBlocking);
    cudaEvent_t a, b; cudaEventCreate(&a); cudaEventCreate(&b);
    cudaDeviceProp pr; cudaGetDeviceProperties(&pr, 0);
    int occ = 0; cudaOccupancyMaxActiveBlocksPerMultiprocessor(&occ, k_persist_coop, 256, 0);
    printf("{\"device\":\"%s\",\"sms\":%d,\"coop_blocks_per_sm\":%d}\n", pr.name, pr.multiProcessorCount, occ);
    auto best = [&](auto f) { float bt = 1e9f; f(); cudaStreamSynchronize(s);
        for (int r = 0; r < reps; ++r) { cudaEventRecord(a, s); f(); cudaEventRecord(b, s); cudaEventSynchronize(b); float ms; cudaEventElapsedTime(&ms, a, b); if (ms < bt) bt = ms; }
        return bt * 1e3f / K; };
    for (int grid : {33, 64, 128, 256}) {
        cudaGraph_t g; cudaGraphExec_t ge;
        cudaStreamBeginCapture(s, cudaStreamCaptureModeGlobal);
        for (int i = 0; i < K; ++i) k_small<<<grid, 256, 0, s>>>(x, n);
        cudaStreamEndCapture(s, &g); cudaGraphInstantiate(&ge, g, 0);
        float tg = best([&] { cudaGraphLaunch(ge, s); });
        cudaGraphExecDestroy(ge); cudaGraphDestroy(g);
        cudaMemset(cnt, 0, 4); cudaMemset(sense, 0, 4);
        float ta = best([&] { k_persist_atomic<<<grid, 256, 0, s>>>(x, n, K, cnt, sense); });
        float tc = -1.f;
        if (grid <= occ * pr.multiProcessorCount) {
            int nn = n, kk = K; void* args[] = {&x, &nn, &kk};
            tc = best([&] { cudaLaunchCooperativeKernel((void*)k_persist_coop, grid, 256, args, 0, s); });
        }
        float tf = best([&] { cudaMemsetAsync(flag, 0, 4, s); k_persist_flag<<<grid, 256, 0, s>>>(x, n, K, flag); });
        printf("{\"grid\":%d,\"graph_us\":%.3f,\"atomic_barrier_us\":%.3f,\"coop_sync_us\":%.3f,\"flag_handoff_us\":%.3f}\n", grid, tg, ta, tc, tf);
    }
    printf("{\"err\":\"%s\"}\n", cudaGetErrorString(cudaGetLastError()));
    return 0;
}
