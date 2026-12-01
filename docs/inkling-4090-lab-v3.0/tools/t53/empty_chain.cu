// T53: fixed cost of one empty kernel inside a CUDA graph: a captured chain of N empty kernels,
// replayed REPS times; per kernel = (time(N) - time(1)) / (N - 1). Serial, no profiler.
#include <cuda_runtime.h>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <vector>
#include <algorithm>
__global__ void empty() {}
#define CK(x) do { cudaError_t err_ = (x); if (err_ != cudaSuccess) { printf("error %s\n", cudaGetErrorString(err_)); return 1; } } while (0)
static int chain(int n, double* us) {
  cudaStream_t s; CK(cudaStreamCreate(&s));
  cudaGraph_t g; cudaGraphExec_t e;
  CK(cudaStreamBeginCapture(s, cudaStreamCaptureModeThreadLocal));
  for (int i = 0; i < n; ++i) empty<<<1, 1, 0, s>>>();
  CK(cudaStreamEndCapture(s, &g)); CK(cudaGraphInstantiateWithFlags(&e, g, 0));
  std::vector<double> t;
  for (int r = 0; r < 220; ++r) {
    auto a = std::chrono::steady_clock::now();
    CK(cudaGraphLaunch(e, s)); CK(cudaStreamSynchronize(s));
    double d = std::chrono::duration<double, std::micro>(std::chrono::steady_clock::now() - a).count();
    if (r >= 20) t.push_back(d);
  }
  std::sort(t.begin(), t.end()); *us = t[t.size() / 2];
  cudaGraphExecDestroy(e); cudaGraphDestroy(g); cudaStreamDestroy(s); return 0;
}
int main() {
  for (int n : {1, 10, 100, 500, 1000}) { double us; if (chain(n, &us)) return 1; printf("chain %d kernels: median %.2f us\n", n, us); }
  double a, b; if (chain(1, &a) || chain(1000, &b)) return 1;
  printf("per kernel %.4f us (1000 vs 1); 991 kernels %.3f ms\n", (b - a) / 999, (b - a) / 999 * 0.991); return 0;
}
