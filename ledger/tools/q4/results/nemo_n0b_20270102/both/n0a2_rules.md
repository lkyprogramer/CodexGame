# N0-a, second part: CPU and PCIe at the same time (written before the run, 2027-01-02)

Why: in N0-a the upload thread was started after the worker pool had pinned the main thread, inherited that mask and shared CPU 0 with worker 0.
The 24 "experts_and_pcie" lines of N0-a are void. The lines measured alone are not affected.
Change: the upload thread runs on CPU 15; expert timing starts after its first bytes have arrived; its rate is counted over the same window.

Runs: T F F T, each with --experts 32 --tokens 200 --pcie --both-only. Threads 8 and 12 leave CPU 15 to the upload thread, 15 workers use CPUs 0-14.

1. Valid if for each layout the two runs agree within 5% in us_expert and in upload rate at (12 threads, 4 per layer). Otherwise repeat once, then report a range.
2. Cold expert, both busy: CPU us_expert against 2.284 MB / upload rate, tiles, 12 threads, 4 per layer. The CPU stays the default if it is the cheaper one.
3. The sum of both byte rates is reported against the 36 GB/s read rate: it says how much a second path can add at all.
