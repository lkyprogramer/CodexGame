# N0-b part 1: zero columns, and Basalt-Ada as a reference (written before the run, 2027-01-02)

A. Zero columns before the down projection. llama.cpp 1642219b (CPU), the IQ3_XXS file, three public texts of 2048 tokens each (C++ source, documentation, Python source).
   Reported per layer: share of exact zeros, share that is zero after the int8 rounding per 32 values (zero_q8), share of aligned groups of 2/4/8/16/32 columns that are all zero.
   Bytes read per expert: file layout 2.284 MB. Tiles with skipping: 1.72 + 1.72 x (1 - s) MB.
   1. s = "fours", if that gives at most 2.17 MB (5% under the file layout): tiles, whole groups of four skipped.
   2. else s = zero_q8 under the same limit: tiles with single columns gathered; to be written and timed before it is accepted.
   3. else: the dense verdict of N0-a stands.
   Each text must pass alone; the worst text decides. These are text continuations, not the model's own thinking: the numbers are repeated on real requests in N2.

B. Basalt-Ada v0.12.0-ada.4, release binaries, own glibc; pack converted from the same IQ3_XXS file with the MXFP4 MTP sidecar. Its dense matrices are rounded again (Q8_0 to MXFP8), the routed experts are the file's bits.
   basalt-bench: prompts of 8192, 32768, 131072, 200000 tokens; fixtures conv, struct, prose; --spec 0 and the default drafter; --kv fp8; 3 repetitions; --max-context 204800.
   Writing at depth: server, greedy, 512 tokens after prompts of about 8K, 32K, 128K, 195K tokens of public source code; with and without drafter, 2 repetitions.
   Numbers are a reference to beat, no pass or fail. Known handicap on this host: its IQ3_S CPU rows use AVX-512 gathers, slow here. If it does not start within the budget of two attempts, it is dropped and the reason recorded.
