# Zero-column skipping in the down projection: timing (written before the first compilation and run, 2027-01-02)

Follows rule A.2 of n0b1_rules.md. Inputs and routes: llama.cpp 1642219b, IQ3_XXS, the C++ text, 24 tokens after a context of 512; each token runs its best c experts.
Layouts (up, down): T = tiles, tiles. C = tiles, columns. M = file, columns. Program: expert_bench --replay. Order T C M M C T, 72 timed tokens each.

1. Bits: the unit tests pass, and the hash of the outputs is the same for all layouts, thread counts and runs at the same c. Otherwise nothing is accepted.
2. Noise: two runs of a layout agree within 3% in the mean of rule 3. Otherwise repeat once, then report a range.
3. Time: mean us_expert over {8, 12} threads x {1, 2, 4} per layer. Columns are accepted if the better of C and M is at least 10% below T.
4. C or M: the faster; M if it is within 5% of C, because it takes 2.8 instead of 3.4 MB of host memory an expert.
5. The thread count is chosen again for the accepted layout, as in rule 3 of n0a_rules.md.
One text only: this decides the kernel. The share of zeros on real requests is counted again in N2.
