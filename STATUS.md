# STATUS

_Last updated: 2026-11-27 (end of Phase 1)_

## Done
- **Phase 0/1 setup:** local git repo, `STATUS.md`, `PROMPTS.md`, `.gitignore` (paper PDFs kept out of git), folders `cluster/ data/ analysis/ paper/ slides/`.
- **Remote project dir:** `/home/student4/BT2024209/pmlmpi` (probe files in `probe/`).
- **Phase 1 probe, all findings in `CLUSTER_FACTS.md`:**
  - Multi-node Open MPI 2.1.1 works through qsub, but only with `mpirun --prefix /opt/apps/mpi/openmpi-2.1.1 -x LD_LIBRARY_PATH --hostfile $PBS_NODEFILE`. **`--prefix` is mandatory.** Jobs run as student3, whose ssh shell on the other nodes has no Open MPI on PATH, so without it you get `orted: command not found` (job 32673). The hostfile is needed because this Open MPI has no PBS (`tm`) support.
  - Both Part B transports come up between compute01 and compute02 (job 32674): `openib` 1.44 µs / 3859 MB/s vs TCP over `ib0` 14.19 µs / 1048 MB/s. That's **about 10x the latency and about 3.7x less bandwidth on the same card with identical hardware features.** (eth0: 33.74 µs / 112.9 MB/s.) The library default picks openib (1.47 µs / 3859 MB/s). These are rough single-run numbers from our own ping-pong (`cluster/probe/mpi_check.c`), not OSU.
  - Forced-algorithm lists for allgather (1 to 6) and alltoall (1 to 5) confirmed, identical to CLAUDE.md 7.2.
  - The HCA is **Connect-IB `mlx5_0` at 4X QDR**, not ConnectX-3 (CLAUDE.md corrected).
  - Node pinning (`select=…:host=computeNN`) and `place=excl` both verified.
  - No OSU build for Open MPI 2.1.1 exists, so OMB must be built from source. Compute nodes have only Python 2.7.
  - **compute07 is broken:** jobs 32682 and 32686 were placed there, went straight to exit state E without starting, and wrote no output. Don't use it.
  - **Node choice:** HT-off nodes 01/02/03/04/06 first. Fallback: HT-on 00/05, bound to physical cores and flagged by hostname (their "threads" feature reads 40, not 20). Max usable = 7 nodes. Always `place=excl`.
  - **Features we can't fully get** (CLUSTER_FACTS 5b): PCIe lanes and PCIe version (need root, so not measured), memory bandwidth (needs a STREAM run, not done yet). `numactl` is missing, so the NUMA count comes from `lscpu`. The other 7 features are measured.
  - Wrapper quirk: jobs run as `student3`, so they can only write to world-writable folders or stdout. Finished jobs keep their cores for 2 to 3 minutes in state E.

## Running
- Nothing of ours is running. Probe jobs 32672 to 32686 are done (the last two were still in exit state E at write time). 32684 was a duplicate excl test that I cancelled.

## Next (Phase 2)
1. Download the OSU Micro-Benchmarks tarball on the laptop (needs your OK), copy it over, build it with Open MPI 2.1.1 `mpicc`.
2. Make a results folder writable by the job user (`student3`), or send everything to stdout. Decide on the launch template (`--prefix`, `place=excl`, `--bind-to core`, silence the hwloc memory-binding warning).
3. Smoke test: `osu_latency`/`osu_bw` on IB vs IPoIB (the transport table for the paper), and confirm each forced algorithm really changes the timings.
4. Pilot: 2 nodes x PPN 4, Allgather, IB, all algorithms + default, timed. Then extrapolate the full sweep.
5. Install numpy/pandas/scikit-learn/matplotlib on the laptop (`py -m pip install …`) before Phase 4.

## Decisions taken
- 2026-11-27: Library = **Open MPI 2.1.1** as planned. 4.0.0rc5 isn't installed on the compute nodes, so there's no real alternative.
- 2026-11-27: Remote dir = `~/BT2024209/pmlmpi`.
- 2026-11-27: Paper PDFs in `refs/` are git-ignored (copyright; the repo may be shared later). Renamed to `refs/pml-mpi.pdf` and `refs/hipc-model-paper.pdf` to match CLAUDE.md.

## Open questions / risks
- **compute07 unusable**, so at most 7 nodes, and the 8-node node-split run can't happen as planned. Options: train 1 to 2 test 4 (already planned), plus maybe train 1/2/4 test 6 using one HT node.
- **Node contention:** another user runs 16-core, 3-hour jobs on compute03/04/05. With `place=excl`, getting 4 HT-off nodes (out of 01/02/03/04/06) may mean waiting. Possible fallback: allow HT-on nodes 00/05 (same CPU, binding to physical cores).
- PCIe version/lanes can't be read without root, so they're "not measured" in the feature script unless we cite a datasheet.
- Node clocks are unsynchronised (tens of minutes apart), so CSV timestamps are approximate. MPI timings are unaffected.
