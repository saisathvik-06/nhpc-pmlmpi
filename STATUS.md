# STATUS

_Last updated: 2026-11-27 (end of Phase 2)_

## Done

### Phase 0/1 (details in `CLUSTER_FACTS.md`)
- Local git repo, `STATUS.md`, `PROMPTS.md`, folders `cluster/ data/ analysis/ paper/ slides/`. Remote dir `/home/student4/BT2024209/pmlmpi`.
- Multi-node Open MPI 2.1.1 works only with `mpirun --prefix ... --hostfile`; jobs run as student3; compute07 is broken; prefer HT-off nodes 01/02/03/04/06; HCA is Connect-IB `mlx5_0` 4X QDR; PCIe lanes/version and memory bandwidth not measured yet.

### Phase 2 (jobs 32801 and 32804, both on compute01+compute02, `place=excl`)
- **OSU Micro-Benchmarks 7.5.3** (latest stable; 8.0rc skipped) downloaded on the master, which does have HTTPS internet, from the official OSU site (sha256 `ab7f9706...caea6b`). Built with Open MPI 2.1.1 `mpicc` into `~/BT2024209/pmlmpi/omb/install`. gcc 4.8.5 needs `CFLAGS="-O2 -std=gnu99"`.
- **Job framework** (documented in `cluster/README.md`):
  - `cluster/bench_lib.sh` runs a plan file of OMB launches. It writes one log per job to `results/<job>_<name>.log`; that folder is mode 1733, so the job user can write there.
  - `cluster/make_plan.py` writes plans as shuffled rounds of repeats. `cluster/jobs/TEMPLATE.pbs` is the template for new jobs.
  - `analysis/parse_omb.py` turns logs into the CLAUDE.md 7.5 CSV schema, plus a pt2pt CSV and a per-launch CSV.
  - `analysis/p2_report.py` prints every Phase 2 number below; its output is in `data/p2_report.txt`.
- **Found and fixed an Open MPI 2.1.1 openib start-up bug.**
  - **Symptom:** in some processes, openib fails to open `mlx5_0` (`ibv_exp_query_device: invalid comp_mask`). With IB-only flags, a multi-node launch then aborts.
  - **Cause:** Open MPI asks the verbs library to check `comp_mask_2` but never initialises it, so the field holds leftover heap memory. It's an Open MPI bug that MLNX_OFED 4.5's header check exposes.
  - **Fix:** `cluster/initfix/libinitfix.so`, preloaded with `-x LD_PRELOAD`, makes malloc return zeroed memory during `MPI_Init` only.
  - **Measured:**
    - Without the fix, 9 of 15 launches at 32 ranks failed. With it, 0 of 15.
    - The fix doesn't change timings: with/without ratio has a median of 0.998 to 1.001 over 21 sizes, for Bruck, modified Bruck and the default.
    - The 62 pilot and calibration launches needed 0 retries.
  - A retry on that one error message stays in as a safety net.
- **Transport table** (osu_latency/osu_bw, 1 rank per node, median of 3 runs, `data/p2_pt2pt.csv`):

  | | IB (openib) | IPoIB (tcp on ib0) | no flags | IPoIB vs IB |
  |---|---|---|---|---|
  | latency 1 B | 1.40 µs | 13.96 µs | 1.39 µs | 9.97x |
  | latency 1 MiB | 271.42 µs | 884.85 µs | 271.50 µs | 3.26x |
  | bandwidth 4 MiB | 3967.82 MB/s | 1184.54 MB/s | 3967.81 MB/s | 0.30x |

  No BTL flags gives the same numbers as IB, so the library default uses openib. IPoIB is also noisy: osu_bw at ≥ 64 KiB varies by 23% median and 63% worst over 3 runs.
- **Forced algorithms really run** (smoke test, job 32801, and pilot, job 32804):
  - Each algorithm gives its own curve. At 2 nodes x PPN 4, the median distance from the default is linear 66%, ring 45%, Bruck 32%, neighbor 9% and recursive doubling 1%. The default matches recursive doubling up to 512 B and neighbor exchange from 16 KiB.
  - two_proc forced on 8 ranks aborts inside `MPI_Allgather`/`MPI_Alltoall` (rc 52). On 2 ranks it runs. So the forcing flag reaches the algorithm choice.
  - OMB data validation (`-c`) passes for every Allgather and Alltoall algorithm.
- **Pilot** (CLAUDE.md 7.4: 2 nodes x PPN 4, Allgather, IB, 6 algorithms incl. default, 3 shuffled repeats):
  - 18 launches, all OK, **41 s** of mpirun wall time.
  - Run-to-run spread: median 0.7%, 90th percentile 2.0%.
  - Early hint for Q3: the default is within 4% of the fastest algorithm at 19 of 21 sizes (mean gap 1.8%). It's 13.9% slower at 4 KiB and 9.5% slower at 8 KiB, where ring/neighbor win.
- **Calibration** (same job): 2 nodes x PPN 4 and 16, both collectives, both transports, every algorithm, 1 repeat. 44 launches, all OK, 910 s.
- **Full-sweep estimate** (`analysis/estimate_sweep.py`, output in `data/p2_estimate.txt`):
  - The grid is CLAUDE.md 7.4: IB on 1/2/4 nodes, IPoIB on 2/4 nodes, PPN 2/4/8/16, both collectives, every valid algorithm plus default, 3 repeats, 1 B to 1 MiB. That's 666 launches.
  - **About 3.1 to 5.0 h, mid 4.0 h** (IB 1.25 h, IPoIB 2.77 h). That's under the 8 h budget, so **no cuts are needed**.
  - The 2-node numbers are measured. 4-node runs are extrapolated as 2 to 4x the 2-node loop time; PPN 2/8 come from a power law through PPN 4 and 16.
  - The biggest single block is IPoIB 4 nodes x PPN 16, about 1.0 to 1.9 h.
  - For reference, the CLAUDE.md cuts would give: repeats 3 → 2 = 2.0–3.3 h; plus dropping PPN 16 = 0.6–1.0 h.

## Running
- Nothing. Jobs 32801 and 32804 have finished.

## Next (Phase 3: the sweep)
1. Proposed jobs, each under 3 h and at most 4 nodes. The full grid needs no cuts; the IB jobs come first, for Part A.

   | Job | What | Nodes | Est. (low–high) |
   |---|---|---|---|
   | S1 | IB, 1 node, PPN 2/4/8/16 | 1 | 0.2 h |
   | S2 | IB, 2 nodes | 2 | 0.3 h |
   | S3 | IB, 4 nodes | 4 | 0.5–1.0 h |
   | S4 | IPoIB, 2 nodes | 2 | 0.7 h |
   | S5 | IPoIB, 4 nodes, Allgather | 4 | about 0.4–0.8 h |
   | S6 | IPoIB, 4 nodes, Alltoall | 4 | about 1.0–1.9 h |

   S1+S2 or S2+S4 can run at the same time on different nodes. S3 measures the real 4-node factor before S5/S6 are submitted.
2. **Your call:**
   - Spend some of the spare budget on 5 repeats for IPoIB, where noise is much higher? That's about +1.8 h, for a total of about 5.9 h mid.
   - If 4 HT-off nodes aren't free (compute03/04 had another user's 3 h jobs today), can 4-node jobs use HT node compute00?
3. Feature script (Day 2): the 11 PML-MPI features, plus a short STREAM run for memory bandwidth.
4. Before Phase 4, install numpy/pandas/scikit-learn/matplotlib on the laptop. The Phase 2 scripts use only the Python standard library.

## Decisions taken
- 2026-11-27: Library = **Open MPI 2.1.1** as planned. 4.0.0rc5 isn't installed on the compute nodes, so there's no real alternative.
- 2026-11-27: Remote dir = `~/BT2024209/pmlmpi`.
- 2026-11-27: Paper PDFs in `refs/` are git-ignored (copyright). Renamed to `refs/pml-mpi.pdf` and `refs/hipc-model-paper.pdf`.
- 2026-11-27: OMB 7.5.3, default OMB iteration counts (1000 per size up to 8 KiB, 100 above; warm-up 100/10), `-f` for min/max/iterations, sizes 1 B to 1 MiB.
- 2026-11-27: Every launch preloads `cluster/initfix/libinitfix.so`. It touches only `MPI_Init`, and timings with and without it match. It goes in the paper as a reproducibility note.
- 2026-11-27: The "default" baseline = IB transport flags with no algorithm flags. Runs with no BTL flags at all aren't used, because a failed openib start-up would silently fall back to TCP.
- 2026-11-27: Run logs go to `results/` (mode 1733), with a full copy in the wrapper's `.out` file. Raw logs are kept in `data/raw/`.

## Open questions / risks
- **compute07 unusable**, so at most 7 nodes, and the 8-node node-split run can't happen as planned (fallback: train 1–2 / test 4).
- **Node contention:** 4-node jobs need four of 01/02/03/04/06 free at once.
- **4-node time is extrapolated** (factor 2–4). TCP under many-to-many load (IPoIB Alltoall, linear, 64 ranks) could be worse. A per-launch timeout (1800 s) stops a pathological case from eating the job.
- **IPoIB noise** is much larger than IB noise (see the transport table). On IPoIB, fewer configurations may be "decidable" (Q3).
- PCIe version/lanes can't be read without root.
- Clocks are unsynchronised: compute01 ran about 12 min behind the master today. CSV timestamps come from the first node of each job and are approximate.
- ssh sessions to the master that stay open for more than about 10 minutes get reset. Keep remote commands short and poll instead.
