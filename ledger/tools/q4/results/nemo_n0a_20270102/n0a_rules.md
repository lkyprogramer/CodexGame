# N0-a: the machine (written before the run, 2027-01-02)

Model file: NemoChonk IQ3_XXS 3.00 bpw. Program: expert_bench (fork branch nemochonk). No other load on the machine; the GPU only for the upload parts.
Real weights, normal random activations: no zero columns are skipped. So the layout verdict holds for dense activations only.

Runs: F = file layout, T = tiles. F T T F, each with --experts 32 --tokens 40 --pcie. Then T --wide, F --small-pages, T --small-pages, F --lock-gib 31, F --register-gib 31, once each.

1. Noise: for each layout the two runs' us_expert at (16 threads, 4 per layer) must agree within 3%. Otherwise the four runs are repeated once; if it fails again the numbers are reported as a range and no layout is chosen.
2. Layout: lower mean us_expert over {12, 16 threads} x {2, 4 per layer}. Under 5% difference: file layout, because it needs no second copy in host memory.
3. Threads: the fewest threads within 3% of the best us_expert of the chosen layout, one thread being left for the GPU driver loop.
4. 512-bit: only if at least 3% faster at the chosen thread count.
5. Large pages: kept if at least 3% faster; else ordinary pages.
6. CPU or PCIe for a cold expert: compare us_expert at 4 per layer with 2.284 MB / measured upload rate, both alone and while the other side runs. This fills table 0.4 of the plan. It sets a default, not a fixed rule: the engine measures at run time.
7. Locked memory: if neither lock nor register of 31 GiB works, N2 registers by layer and reports how much is pinned.
The down-projection with skipped zero columns is not part of this run. It is decided after the share of zero columns is measured on real activations.
