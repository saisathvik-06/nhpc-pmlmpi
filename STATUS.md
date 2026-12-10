# STATUS

_Last updated: 2026-12-10 19:20 (task D done: video guide, slides, background notes, Q&A, live demo tested (13 s). Paper unchanged. Next: rehearse and record the video, upload, submit.)_

**Backup:** private GitHub repo `saisathvik-06/nhpc-pmlmpi` (remote `origin`, branch `main`), created 2026-11-28. Paper PDFs in `refs/` stay git-ignored. Push after each commit; from 2026-11-28 every phase ends with commit + push (CLAUDE.md rule 9).

## Done

### Phase 0/1 (details in `CLUSTER_FACTS.md`)
- Local git repo, `STATUS.md`, `PROMPTS.md`, folders `cluster/ data/ analysis/ paper/ slides/`. Remote dir `/home/student4/BT2024209/pmlmpi`.
- Multi-node Open MPI 2.1.1 works only with `mpirun --prefix ... --hostfile`; jobs run as student3; compute07 is broken; prefer HT-off nodes 01/02/03/04/06; HCA is Connect-IB `mlx5_0` 4X QDR; PCIe lanes/version and memory bandwidth not measured yet (memory bandwidth was measured in Phase 3; PCIe still can't be read).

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
  - **With the chosen repeats (IB 3, IPoIB 5): about 4.5 to 7.3 h, mid 5.9 h** (IB 1.25 h, IPoIB 4.61 h). That's still under 8 h. Per-job numbers are in `data/p2_estimate_ib3_ipoib5.txt` (`estimate_sweep.py --repeats-ib 3 --repeats-ipoib 5`).

### Phase 3 (2026-11-28): sweep complete, 842 of 842 launches
- **Sweep machinery** (details in `cluster/README.md`):
  - `cluster/make_sweep.py` holds the job list (S1–S6b), writes the plans `cluster/plans/s*.txt` (fixed seeds) and, given hosts, the job files `cluster/jobs/s*.pbs`. 842 launches in all.
  - `run_sweep` in `cluster/bench_lib.sh`:
    - Same launches as before, in shuffled rounds. Skip rules come from `make_plan.valid_algs`: two_proc only at 2 ranks, recursive doubling only for power-of-two counts, neighbor only for even counts, 1-node runs only under IB.
    - After each complete launch (rc 0 and 21 rows) it appends the rows to **one CSV per transport**, `results/sweep_ib.csv` and `results/sweep_ipoib.csv` (CLAUDE.md 7.5 schema, `hosts` in every row). Every finished launch also gets a line in `results/sweep_<tr>_ledger.csv`.
    - **Resume:** a resubmitted job skips every key already "ok" in the ledger, and any key that has failed twice. Rows are written only after a launch finishes, so a crash leaves no partial rows. Appends happen under an NFS-safe mkdir lock, so jobs running at the same time can't interleave.
  - `analysis/check_sweep.py`: the per-job check (plan coverage, failed/missing launches, 21 sizes per launch, duplicates, log vs CSV value for value, JOB_END, .err).
- **Test job 32973** (compute01+compute02, about 2 min of run time): all checks OK (`check_sweep.py` RESULT OK).
  - Crash test: pass 1 was SIGKILLed (shell loop, timeout, mpirun, ssh) 15 s into its 3rd launch. Afterwards 0 OSU processes were left on either node.
  - Pass 2 skipped the 2 finished launches and ran the other 3. Pass 3 skipped all 5. That gave 105 of 105 rows with 0 duplicates, and the raw log matched the CSV for all 5 launches.
  - Test files are in `data/p3_test/`, the log in `data/raw/32973_p3_test.*`.
- **Feature script** `cluster/features/extract_features.sh`, plus our own STREAM-style kernel `cluster/features/stream_lite.c` (not the official STREAM; nothing downloaded). `features_all_hosts` runs it on every host of a job via mpirun with that transport's BTL flags. The script records the `OMPI_MCA_btl` it ran under. `analysis/build_features.py` collects the output into **`data/features.json`**.
  - Job 32973 ran it on compute01 and compute02, under IB (`openib,vader,self`) and under IPoIB (`tcp,vader,self`). The **10 static features are identical under both transports on both nodes**: CPU max 3100 MHz, L3 25600K, 20 cores, 20 threads, 2 sockets, 2 NUMA nodes, HCA link speed 10.0 Gbps (per lane), width 4X. PCIe lanes and version are **not measured** (no sysfs link files; `lspci` says `<access denied>`).
  - Memory bandwidth (triad, 20 threads, best of 19) is the one feature that varies, and the variation is noise, not transport: STREAM doesn't use the network. compute01 gave 54,226 then 46,459 MB/s (14% apart); compute02 gave 73,915 and 73,733 MB/s. So nodes of the same model differ by about 30%. From now on every feature run does 3 STREAM passes and records all three. Every sweep job also re-reads the features on its own hosts, so `features.json` will cover every node used.
  - **Final `data/features.json`** (rebuilt at the end from all 11 job logs that ran the feature step, 32973 to 33182): 4 hosts (compute00/01/02/06), each read under both transports. On **every** host the 10 static features are identical under IB and IPoIB. Memory bandwidth differs by at most 0.3% between the two transports on the same node (0.01–0.29%). Between nodes it differs a lot: median triad 61,838 MB/s on compute01 (11 runs, min 46,459) vs 73,809 to 79,770 MB/s on the other three. The only static feature that differs between nodes is "threads" (40 on compute00, HT on; 20 elsewhere).
- **Sweep submitted 2026-11-28 03:08 (your OK).** Every submission is logged in `data/p3_submissions.csv` (job id, hosts, wrapper tag).
  - **S3 placement.** Job 33006 asked for compute01/02/04/06, all non-HT, because compute04 was free for a moment. A student2 job took compute04 seconds earlier, so 33006 sat in the queue. I cancelled it before it ran and resubmitted on the agreed fallback, compute00/01/02/06 (job 33007). Every 4-node job uses that same set.
  - **S3 interruption.** Job 33007 stopped after 33 min of its 1:30 walltime, in the middle of launch 93 of 132. The log has no JOB_END, `.err` is empty, there's no PBS walltime or resource message, and no job script submitted today contains a kill command. Cause unknown. The site's `qdel` wrapper lets anyone on the shared student4 account delete any `student4_*` job, and deletions aren't logged; another student4 user submitted jobs at 03:28 and 03:40.
    - The 92 finished launches passed `check_sweep.py`: 1932 of 1932 rows, 0 duplicates, the log matches the CSV, and the launch that was cut off left no rows behind.
    - Resubmitted the same file as job 33020, which skips the 92 done launches. The 40 left are all from repeat 3, so that round now runs about 40 min later than rounds 1–2. The `timestamp` and `job_id` columns record this.
  - **Measured 4-node factor** (`analysis/p3_node_factor.py`, `data/p3_node_factor.txt`; 4-node launch time over 2-node, after the fixed 1.3 s per launch). At PPN 16, where nearly all the time goes, the median is 2.02 for Allgather and 2.86 for Alltoall (range 1.98–3.60). At PPN 4 it's 4.1–4.6, but those launches take only seconds. That's inside the 2–4 assumed for the estimate. The 92 launches took 0.52 h, about 0.75 h projected for all of S3 (estimate mid 0.74 h). So the S5/S6 walltimes stay as they are.

  - **Second interruption, 2026-11-28 ~03:53 (master clock).**
    - 33020 (S3 resume) stopped after 31 more launches; S3 now has 123 of 132 ok, and `check_sweep.py` passes on all 123.
    - 33022 (S2) stopped during its feature step, with 0 launches.
    - 33021 (S1) vanished from the queue without ever running, which only `qdel` can do.
    - No `.err` text, no PBS message, and no job script from 03:20–05:00 contains a kill command.
    - Another student4 user's job (33012) died at the same moment as our 33007 (03:40), and that user resubmitted a batch at 04:04. That fits a clean-up `qdel` of every `student4_*` job from the shared account; the wrapper's `qstat` lists everyone's jobs under the same name. **Not proven.**
    - The laptop poll reported only at 12:44 (it was probably asleep), so about 9 h were lost.
  - **Resubmitted 12:46, as one queue on the pinned hosts:** S3 (last 9 launches) → S5 → S6a → S6b → S1 + S2 → S4. PBS starts each one as soon as its nodes are free, so the sweep no longer waits on the laptop. All of them use only compute00/01/02/06, so never more than 4 nodes at once. The 4-node jobs come first so they get the same 4 nodes without a gap.

  - **S5 and S6a done** (13:00–14:23): 120 of 120 and 75 of 75 launches, all checks OK. Sweep time 0.87 h (estimate 0.76–1.48) and 0.58 h (estimate 0.38–0.74).
  - **S6b stalled on TCP (job 33153, cancelled by us at 14:52).** At 4 nodes x 16 PPN over IPoIB, the default Alltoall needed 0.30 ms per call at 128 B but **294 ms at 256 B** (min 197, max 537 ms). The 256 B row alone took 18.6 min of wall time, about 1.1 s per iteration. The minimum of about 200 ms matches TCP's minimum retransmission timeout: 63 senders hitting each receiver at once, the classic "incast" stall. S6a already showed the same thing at 4 x 8: linear and linear_sync jump from about 11 ms at 128 KiB to 180–243 ms from 256 KiB up. At 4 x 16, the default switches to the linear algorithm from 256 B (the jump at 256 B in S6a's 4 x 8 data). With 1000/100 iterations, every default, linear and linear_sync launch (15 of S6b's 25) would have hit the 30-min per-launch cap. No S6b launch had finished, so nothing was lost. The partial log (rows 1 B–256 B) is kept in `data/raw/33153_*` as evidence for the paper.
  - **Dependency test (jobs 33177–33179, 1 core on compute05, `cluster/dep_test.sh`).**
    - The site wrapper passes **no command-line options** (`qsub -W ... file` gives its usage error), but it copies every `#PBS` line of the file. So `#PBS -W depend=afterany:<id>` inside the job file **works**.
    - B (afterany:A) was held while A ran and started 190 s after A ended; C (afterany:A:B) started 190 s after B ended. The 190 s is PBS's exit-state lag, so every chain link adds about 3 min.
    - `make_sweep.py job ... --depend ID ...` now writes that line.
  - **Rebuilt as a dependency chain at 14:52** (your request), all on compute00/01/02/06:
    - S1 (33154) and S2 (33155) were already queued and stay as the head of the chain.
    - S4 (33156) was cancelled while queued and resubmitted as 33181, afterany S2.
    - S6b reruns as 33182 with `-i 10 -x 2` (your decision), afterany S4 and S1.
    - Last comes a **catch-up job** (33183), afterany S6b. It runs `run_sweep` over all seven plans, so it re-runs only launches that are still missing (killed, timed out, cut off by a walltime), with no laptop needed; if nothing is missing it takes about a minute. Its 1-node launches go to compute06 and its 2-node launches to compute01+02 (`HOSTS_FOR_<n>` in `bench_lib.sh`, `make_sweep.py catchup`), the same hosts as S1/S2/S4.

  - **Chain result** (all times master clock):

    | Order | Job id | Job | Hosts | Ran | Result |
    |---|---|---|---|---|---|
    | 1 | 33154 | S1 IB 1n | compute06 | until 15:00 | 138/138, check OK |
    | 1 | 33155 | S2 IB 2n | compute01+02 | until 15:14 | 132/132, check OK |
    | 2 | 33181 | S4 IPoIB 2n | compute01+02 | 15:17–16:24 | 220/220, 1.13 h of sweep time, check OK |
    | 3 | 33182 | S6b IPoIB 4n Alltoall PPN 16, `-i 10 -x 2` | compute00/01/02/06 | 16:28–17:02 | 25/25, 0.58 h of sweep time (estimate was 0.9–2.5 h), check OK |
    | 4 | 33183 | catch-up | compute00/01/02/06 | about 17:06 | nothing missing: all 842 keys already ok, 0 launches run |

    Each dependency released its job about 3–4 min after the previous one ended, as the test predicted. The sweep finished at 17:06, before the estimated 17:30–19:30 window, because S6b was faster than estimated.
  - **What S6b measured** (IPoIB, 4 nodes x 16 PPN = 64 ranks, Alltoall; median of 5 repeats of 10 iterations, `data/sweep_ipoib.csv`):
    - linear and linear_sync stall at **every** size, 1 B included: 211–535 ms per call (230 ms at 1 B).
    - The default stalls from 256 B to 2 KiB: 243–280 ms per call, while modified Bruck needs 0.34–1.4 ms. That makes the default **198x to 708x slower than the best algorithm** at those four sizes, and 2.0x slower at 4 KiB. At 1–128 B and from 8 KiB up it is within 1.1x of the best except 131072 B (1.4x).
    - The default's pattern (fast like modified Bruck up to 128 B, linear-like from 256 B to 2 KiB, pairwise-like from 4 KiB) is consistent with Open MPI's fixed decision rule switching algorithms at those sizes. Not checked against the source yet.
- **Totals.** 842 of 842 launches ok, **17,682 rows** (IB: 402 launches, 8,442 rows; IPoIB: 440 launches, 9,240 rows). `check_sweep.py` over all seven plans together: RESULT OK, 0 failed, 0 missing, 0 duplicates (`data/p3_check_all.txt`; per job `data/p3_check_S1.txt` to `data/p3_check_S6b.txt`). No launch needed a retry (attempts = 1 everywhere). Measured launch time: IB 1.07 h, IPoIB 3.14 h, total 4.21 h (Phase 2 estimate for these repeats: 4.5–7.3 h; S6b's `-i 10` accounts for most of the difference).
- **Final re-check, 2026-11-28 17:20 (your request). Phase 3 closed.**
  - None of the chain jobs (33154, 33155, 33181, 33182, 33183) is left in the queue.
  - `data/sweep_ib.csv`, `data/sweep_ipoib.csv`, both ledgers, and the chain jobs' logs and .out/.err files are byte-identical (sha256) to the copies on the cluster.
  - All four chain .err files (S2, S4, S6b, catch-up) are empty (0 bytes).
  - Re-running `check_sweep.py` for S2, S4, S6b, the catch-up job and all seven plans gives RESULT OK each time, identical to the saved reports: **842 of 842 launches, 0 missing, 0 failed, 0 duplicates**. The catch-up report is now saved too (`data/p3_check_catchup.txt`).
- **Hosts in the data:** 1-node runs on compute06 only; 2-node runs on compute01+02 only; 4-node runs on compute00/01/02/06 only (compute00 is HT on; ranks bound to physical cores).
- **8 nodes: not available.** Checked again 2026-11-28 17:12: compute03/04/05 each run a 16-core student2 job and compute07 still doesn't run jobs, so only compute00/01/02/06 are free. The node split stays at the fallback, train 1–2 nodes / test 4.

### Phase 4a (2026-11-28): reproduction analysis on the IB data (Q1)
- **Script:** `analysis/analyze.py` (CLAUDE.md 7.6 + 7.7). Run `py analysis/analyze.py` for the full run (10 seeds, 1200 s on the laptop's 18 threads). `--replot` rebuilds the figures and tables from the saved CSVs in seconds. `--transport ipoib --out-tag ipoib` runs the same pipeline on IPoIB.
- **Outputs:**
  - `data/p4a_report_ib.txt` holds every number below.
  - `data/p4a_configs_ib.csv`: per-config times, oracle, noise, default rule.
  - `data/p4a_predictions_ib.csv`: per-config choices and regret.
  - `data/p4a_runs_ib.csv`: per-seed metrics.
  - `paper/figs/fig2a_ib.pdf`, `fig2b_ib.pdf`; `paper/tables/table1_ib.tex` (Table I), `table2_ib.tex` (our Table II), `table3_ib.tex` (our Table III).
- **Laptop Python:** 3.14.7 via `py`; numpy 2.5.5, pandas 3.1.1, scikit-learn 1.9.1 (PML-MPI used 1.2.2), matplotlib 3.11.2.
- **Data:** 504 configs (2 collectives x 12 node/PPN pairs x 21 sizes), 3 repeats each; label = fastest forced algorithm (oracle); features log2(size), nodes, PPN, nprocs.
- **Noise.** The repeat spread of the oracle algorithm has a median of 1.1% for both collectives (p90 3.9% / 3.6%).
  - **Decidable** (repeat ranges of the best and second-best don't overlap): Allgather 203 of 252 (80.6%), Alltoall 194 of 252 (77.0%). By node count: 1 node 62% / 57%, 2 nodes 82% / 85%, 4 nodes 98% / 89%.
  - Exhaustive tuning re-measured (pick on 2 repeats, score on the 3rd) loses only 0.31% / 0.42% mean, so measured regrets above about 0.5% are real.
- **What the default runs (new check).** Open MPI 2.1.1's fixed rules match the timings: t(default)/t(rule's algorithm) has a median of 1.000 (Allgather) and 0.998 (Alltoall), within ±5% in 244 and 241 of 252 configs. The rules are:
  - Allgather: two_proc at 2 ranks; recursive doubling if size x ranks < 50,000 B (power-of-two counts); neighbor exchange above.
  - Alltoall: two_proc at 2 ranks; modified Bruck below 200 B when more than 12 ranks; linear below 3000 B; pairwise above.
  - 200/3000 are the `coll_tuned_alltoall_small_msg`/`intermediate_msg` defaults, also printed by `ompi_info`. The 50,000 B Allgather threshold isn't an MCA parameter.
  - **All of these were verified against the actual source on 2026-11-28** (see "Default rules verified" below and `data/ompi_default_rules.txt`).
- **Default rules verified from the source (2026-11-28, your request).**
  - **Where the source is:** the cluster keeps the tree our library was built from at `/home/apps/scratch/source/openmpi-2.1.1`. Its `config.log` says `./configure --prefix=/opt/apps/mpi/openmpi-2.1.1`, the same prefix as the module, and the library was built on 2021-02-16.
  - **It is the official release:** `ompi/mca/coll/tuned/coll_tuned_decision_fixed.c` is byte-identical to the copy in the cluster's `openmpi-2.1.1.tar.bz2`. That tarball's md5 and sha1 match the checksums listed on open-mpi.org, so nothing had to be downloaded.
  - **The rules:**
    - Allgather (line 549): `if (total_dsize < 50000)`, with `total_dsize = dsize * scount * communicator_size` (line 533). Below it: recursive doubling for power-of-two rank counts, Bruck otherwise. At or above it: neighbor exchange for even counts, ring for odd.
    - Alltoall (lines 125–139): Bruck if block < 200 B and more than 12 ranks; else basic linear if block < 3000 B; else pairwise.
    - Both have the 2-process special case (lines 112 and 525).
    - The code in `#if 0` and in the unreachable `USE_MPICH2_DECISION` block doesn't run.
  - **Message size really is bytes:** OMB 7.5.3 sends `MPI_CHAR` by default (`osu_allgather.c` line 29, `osu_alltoall.c` line 30), and our sweep never passed `-T`.
  - **Same functions as the forced runs:** forced Alltoall id 3 ("modified_bruck") calls the same Bruck function the default uses (`coll_tuned_alltoall_decision.c` line 164).
  - **Result:** the threshold and every other branch match `default_rule()` in `analysis/analyze.py` exactly. **No change to the analysis, tables or figures.** Only the code comment in `analyze.py` now cites the source lines.
  - **The default never picks linear_sync, yet linear_sync is the fastest Alltoall in 112 of 252 configs.** That's most of the Alltoall headroom.
- **Headroom (oracle vs default, mean over configs):** Allgather 3.5% (the default already picks the fastest in 73.4% of configs; median regret 0.4%), Alltoall 13.6% (35.3% of configs; median regret 5.1%).
- **Table I (`data/p4a_report_ib.txt`, section 3).** Random 70/30 test sets, mean ± s.d. over 10 seeds; numbers are Allgather / Alltoall; spd = speedup over default:

  | Selector | Acc. % | Mean regret % | Spd % |
  |---|---|---|---|
  | Library default | 73.2 / 34.5 | 3.77 / 13.20 | 0 / 0 |
  | Random choice (expected) | 19.7 / 24.6 | 64.7 / 61.3 | −33.6 / −28.1 |
  | Single best (neighbor / linear_sync) | 25.0 / 44.7 | 29.4 / 12.3 | −12.3 / +5.5 |
  | One size threshold | 64.3 / 56.3 | 4.38 / 9.70 | −0.1 / +7.6 |
  | **RF** | **81.4±3.2 / 83.8±4.5** | **1.99 / 1.28** | **+1.9 / +12.2** |
  | GB | 82.2 / 84.3 | 2.16 / 1.53 | +1.9 / +12.1 |
  | KNN | 76.6 / 78.9 | 3.11 / 1.56 | +0.9 / +11.8 |
  | SVM | 77.6 / 82.4 | 2.48 / 1.18 | +1.4 / +12.2 |
  | Oracle (exhaustive) | 100 / 100 | 0 / 0 | +3.8 / +13.2 |

  - The threshold rules chosen: Allgather recursive doubling below 512 B (7 seeds) or 1024 B (3 seeds), neighbor above; Alltoall linear_sync below 512 B, linear above.
  - CV AUC (RF): 0.961 / 0.977.
- **Node split** (train 1–2 nodes, test 4 nodes; Allgather / Alltoall):
  - RF acc 82.3±1.4 / 76.9±0.8, regret 3.46 / 9.47%.
  - Default: acc 79.8 / 48.8, regret 3.50 / 9.00%.
  - Threshold: regret 2.84 / 28.4%.
  - GB: 85.0 / 76.9, regret 2.22 / 9.85%.
  - SVM collapses (50.0 / 41.0%).
  - **On Alltoall the RF is no better than the default at 4 nodes.** It doesn't extrapolate to 64 ranks: at 4 x 16 it picks wrongly at 32–64 B (+190% / +90%) and at 16–128 KiB (+36 to +83%).
- **RF, 10-fold held-out** (nested grid search, 10 seeds):
  - Acc 82.2 / 85.0%, regret 1.66 / 0.87%, speedup over default +2.0 / +12.9%.
  - On decidable configs: RF acc 85.2 / 92.1%. On undecidable ones: 69.8 / 61.0%, but regret there is only 1.3 / 1.0%.
- **Factor over random:** RF 1.62x / 1.60x on average. At 4 x 16 (node-split RF) up to 2.99x / 3.70x.
- **Feature importance (RF Gini):** log2(size) 0.64 / 0.55, nprocs 0.22 / 0.30, PPN 0.09 / 0.06, nodes 0.06 / 0.10. Hardware features are constant on one cluster, so they aren't modelled.
- **Next to PML-MPI:**
  - Accuracy is 7 / 6 points lower (88.8 / 89.9 for them).
  - Our gap to exhaustive is lower (2.0 / 1.3% vs their 0.6–5.8%).
  - Our Alltoall gain over the default is far larger (12.2% vs 2.5% on MRI); our Allgather gain is smaller (1.9% vs 6.3%; the headroom is only 3.8%).
  - Node split: we match on Allgather (82.3 vs 79.8) and fall short on Alltoall (76.9 vs 86.7).
  - The plain-language write-up is in the Phase 4a reply; it goes into the paper in Phase 5.

### Phase 4b (2026-11-29): Part B (IB vs IPoIB) and Q3
- **Commands:**
  - `py analysis/analyze.py --transport ipoib --out-tag ipoib` runs the Phase 4a pipeline on IPoIB (1482 s).
  - `py analysis/analyze.py --part-b` runs Phase 4b on both sweeps (10 seeds, 1176 s).
  - `--part-b --replot` rebuilds Fig. 2c/2d and Table I from the saved CSVs in seconds.
- **Outputs:**
  - `data/p4a_{report,configs,predictions,runs}_ipoib.*`; `paper/figs/fig2{a,b}_ipoib.pdf`; `paper/tables/table{1,2,3}_ipoib.tex`.
  - `data/p4b_report.txt` holds every number below.
  - `data/p4b_pairs.csv`: one row per multi-node config, with both oracles, the change flags, the costs and the transferred-RF choices.
  - `data/p4b_runs.csv` (transport split, per seed), `data/p4b_lc.csv` (learning curve, per seed), `data/p4b_features_check.csv`.
  - `paper/figs/fig2c.pdf`, `paper/figs/fig2d.pdf`, and **`paper/tables/table1.tex` (Table I with the Part B rows)**.
- **Small code changes:**
  - PDFs are now saved without a timestamp, so re-running gives byte-identical files. The IB tables are unchanged byte for byte; the IB figures differ only in that timestamp.
  - The IPoIB node split now says "train on 2 nodes" (IPoIB has no 1-node runs). The rule is the same, `nodes <= 2`; only the label changed. The saved `p4a_report_ipoib.txt` still carries the old label, because it was written before the fix.
- **Pairing:** 336 config pairs, 2 collectives x (2 and 4 nodes) x PPN 2/4/8/16 x 21 sizes. Both transports ran on the same hosts (2 nodes compute01+02; 4 nodes compute00/01/02/06), so a pair differs only in the BTL.

#### B0. Hardware features (`data/p4b_features_check.csv`)
- On all 4 hosts, PML-MPI's 10 static features are identical under IB and IPoIB: 40 of 40 host x feature pairs, and every run of a host gives the same value. The two PCIe features are "not measured" under both transports.
- "threads" differs between hosts (40 on compute00), never between transports.
- Memory bandwidth: IB vs IPoIB on the same host differ by 0.01–0.29%; between hosts the medians span 61,894 to 79,770 MB/s (29% apart).
- What does change (Phase 2 point-to-point): 1 B latency 1.40 vs 13.96 µs (10.0x); 4 MiB bandwidth 3968 vs 1185 MB/s (0.30x).
- So a PML-MPI model gets the same 14 inputs for an IB config and its IPoIB twin, and must pick the same algorithm for both.

#### B1. Does the best algorithm change? (Q2)

| | Allgather | Alltoall | Both |
|---|---|---|---|
| Best algorithm changes | 53 / 168 (31.5%) | 108 / 168 (64.3%) | 161 / 336 (47.9%) |
| … beyond repeat noise¹ | 38 (22.6%) | 66 (39.3%) | 104 (31.0%) |
| … with IPoIB's oracle from 3 of 5 repeats | 55 (32.7%) | 113 (67.3%) | 168 (50.0%) |
| … among configs decidable on both² | 36 / 110 (32.7%) | 51 / 85 (60.0%) | 87 / 195 (44.6%) |
| IB's best on IPoIB > 10% slower | 40 (23.8%) | 66 (39.3%) | 106 (31.5%) |
| IB's best on IPoIB > 2x slower | 6 (3.6%) | 29 (17.3%) | 35 (10.4%) |
| Mean cost of IB's best on IPoIB | 13.7% | 1903% (44.3% without 4n x 16) | 958% (28.6%) |
| Median / max cost | 0.0% / 2.9x | 4.1% / 825x | 0.0% / 825x |
| Reverse: IPoIB's best on IB, > 10% slower | 31 (18.5%), mean 9.0% | 65 (38.7%), mean 25.5% | 96 (28.6%), mean 17.3% |

¹ Every IPoIB repeat of IPoIB's best beats every IPoIB repeat of IB's best. ² IPoIB judged on 3 repeats, the same number as IB.

- **Where it changes:**
  - Allgather mostly at 2–32 KiB: 24 of 40 configs change there, and 21 of those cost more than 10%. The biggest costs are ring → recursive doubling at 2 KiB (2.6–2.9x).
  - Alltoall at every size. The 4n x 16 stall is the extreme: IB's linear_sync is 227–825x slower than modified Bruck on IPoIB at 128 B–2 KiB.
- **The library default is transport-blind too.** Its timings still follow the fixed rule on IPoIB (median ratio 1.005; within ±5% in 281 of 336 configs).
  - Its mean regret on these configs: IB 4.1% / 11.1%; IPoIB 5.1% / 1215% (47.1% without 4n x 16) for Allgather / Alltoall.

#### Q1 on IPoIB (`data/p4a_report_ipoib.txt`; 168 configs per collective, 5 repeats)
- RF (random 70/30, 10 seeds): acc 90.0 / 81.8%, regret 1.02 / 6.10%. On Allgather that's closer to PML-MPI's 88.8 than our IB number.
- Default regret 5.5 / 1118%. Threshold rule 4.2 / 30.4%; the rules chosen were recursive doubling < 4 KiB ≤ neighbor, and modified Bruck < 8 KiB ≤ pairwise.
- 10-fold OOF RF: acc 90.5 / 81.1%, regret 1.18 / 4.47%.
- Node split (train 2 nodes, test 4): RF regret 2.35 / 324%. The Alltoall model never saw a 4n x 16 stall, and picks stalling algorithms at 4–64 KiB.
- Feature importance: log2(size) 0.77 / 0.55; Alltoall shifts weight to PPN (0.22).

#### B2. Transport split (`data/p4b_runs.csv`; 30% test sets of the target, 10 seeds)
Acc % / mean regret %, Allgather | Alltoall (in brackets: without 4n x 16):

| Selector | IB → IPoIB | IPoIB → IB |
|---|---|---|
| Library default | 78.4 / 5.5 \| 41.6 / 1118 (46.4) | 75.9 / 3.7 \| 42.0 / 11.2 |
| One size threshold (target-fitted) | 78.4 / 4.2 \| 49.0 / 30.4 | 72.0 / 2.8 \| 62.5 / 13.1 |
| **RF trained on the target (local)** | **90.0 / 1.0 \| 81.8 / 6.1** | **84.7 / 1.9 \| 83.1 / 1.7** |
| **RF trained on the other transport** | **69.2 / 12.4 \| 35.1 / 1700 (42.2)** | **69.2 / 9.1 \| 35.7 / 24.3** |
| Other transport's exhaustive table | 68.4 / 12.7 \| 34.7 / 1701 (42.5) | 68.6 / 9.4 \| 35.3 / 24.6 |
| RF pooled, with the 2 network features | 87.1 / 2.0 \| 81.8 / 5.1 | 83.7 / 2.5 \| 83.1 / 1.4 |

- **The transferred RF is effectively the other transport's exhaustive table.** Its accuracy and regret are within 1 point of the table's. So the model isn't failing: the labels are different.
- **On IPoIB, the IB-trained model is worse than the library default and the one-threshold rule on Allgather** (12.4 vs 5.5 vs 4.2%). On Alltoall it's no better than the default once the stall configs are left out (42.2 vs 46.4%).
- The median regret of the transferred model is 0 / 4.1%: it is exactly right in many configs and badly wrong in the rest. 21.8% / 39.8% of the test configs are more than 10% slow, against 2.7% / 2.4% for the local RF.
- Scored on all IPoIB configs (it never saw an IPoIB label), the transferred RF has acc 68.7 / 36.2% and regret 13.5 / 1903%.
- Training on all IB data instead (the 1-node configs too) changes nothing (12.7 / 1701%).
- **Pooled RF with network features.** One RF trained on IB plus IPoIB data, with log10 of the measured latency and bandwidth as two extra features, gets within about 1 point of mean regret of the local models on both transports (accuracy within 3 points). With only two transports these features act as a transport flag, so this shows that *a* network feature that separates the transports is enough. It doesn't show that latency and bandwidth are the right ones in general.

#### B3. Learning curve (`data/p4b_lc.csv`; IB → IPoIB, same test sets, nested random subsets of the 70% part)
Mean regret % on the IPoIB test sets (acc %):

| IPoIB configs used | 5% (8) | 10% (17) | 20% (34) | 40% (67) | 70% (117) | Transferred IB RF | Default |
|---|---|---|---|---|---|---|---|
| Allgather, IPoIB-only RF | 17.8 (68.0) | 11.3 (74.1) | 6.6 (76.5) | 4.3 (84.1) | 1.0 (90.0) | 12.4 (69.2) | 5.5 (78.4) |
| Allgather, pooled + network | 11.8 (69.2) | 10.3 (70.8) | 8.5 (74.7) | 6.0 (81.0) | 2.0 (87.1) | | |
| Alltoall, IPoIB-only RF | 102 (55.9) | 75.5 (66.9) | 23.9 (73.3) | 20.5 (78.6) | 6.1 (81.8) | 1700 (35.1) | 1118 (41.6) |
| Alltoall, pooled + network | 817 (51.6) | 62.4 (65.1) | 12.8 (72.2) | 10.5 (80.4) | 5.1 (81.8) | | |

- **17 IPoIB configs (10%) already beat the transferred IB model** on both accuracy and mean regret for Allgather (just: 11.3 vs 12.4%). For Alltoall 8 configs are enough.
- Beating the library default on Allgather takes about 67 configs (40%).
- Points with fewer than 25 configs use the RF's first grid point (scikit-learn defaults, 200 trees) instead of a grid search. The variance is large at 5–10%: s.d. over seeds is 11–14 points (Allgather) and about 150 (Alltoall).
- Fig. 2d plots the means; the shaded bands are the 25–75% range over seeds.

#### B4. Q3: is ML needed?
- **Decidable fraction:**
  - IB: 80.6 / 77.0% of all configs, 89.9 / 86.9% of multi-node configs.
  - IPoIB: 54.8 / 47.0% on 5 repeats, 67.9 / 57.1% on 3 repeats (same count as IB).
  - IPoIB noise is 4–6x IB's on the same number of repeats (7–9x on all 5): the oracle's repeat spread has a median of 5.7 / 4.3% on 3 repeats and 8.3 / 7.0% on 5, vs 0.9 / 1.0% for IB on the same configs.
- **Trivial rules vs RF** (random 70/30 split, mean regret %, Allgather / Alltoall):
  - IB: default 3.8 / 13.2; threshold 4.4 / 9.7; RF 2.0 / 1.3.
  - IPoIB: default 5.5 / 1118; threshold 4.2 / 30.4; RF 1.0 / 6.1.
  - **On Allgather a one-threshold rule (or the default) is within 2–3 points of the RF on both transports, so ML adds little.** On Alltoall it doesn't come close (9.7 vs 1.3 on IB, 30 vs 6 on IPoIB), so ML, or at least a richer table, is needed.
- **Decidable vs undecidable** (10-fold OOF RF):
  - IB: acc 85.2 / 92.1% on decidable configs vs 69.8 / 61.0% on undecidable ones, but the regret on undecidable configs is only 1.3 / 1.0%.
  - IPoIB: decidable 90.0 / 95.8%; undecidable 91.2 / 68.0%, regret 0.27 / 1.69%.
  - 73–98% of the default's total regret sits in decidable configs (IB 92.6 / 73.3%, IPoIB 80.1 / 97.7%). The RF's misses are mostly where the choice doesn't matter.
  - The transferred IB RF on IPoIB loses most where it matters: regret 19.6% on decidable Allgather configs vs 6.1% on undecidable ones.

### Phase 5 (2026-11-29/30): the 2-page paper
- **`paper/main.pdf`** (IEEEtran conference, built from `paper/main.tex` with MiKTeX pdflatex): exactly 2 pages, including Fig. 1, Fig. 2, Table I and references. pdflatex reports no overfull boxes. I looked at both pages at 110–300 dpi for overlaps and unreadable labels and fixed what I found (Fig. 2c row labels, Fig. 1 arrow labels, a one-word line at the top of page 2's right column).
  - Title: *Is Link Speed Enough? Reproducing and Testing PML-MPI's Collective Algorithm Selection*. Structure as in the HiPC model paper: abstract with numbers; I. Introduction with the bold run-ins (limitation of the state of the art; approach and questions, saying what we built on, reproduced, changed and what is new; limitations); II. Design (a–d); III. Evaluation (Testbed with deviations, Q1, Q2, Q3); IV. Conclusion and Future Work (5 numbered items); Acknowledgment on AI use; 4 references, all from CLAUDE.md Section 9.
  - **Fig. 1** (pipeline): TikZ in `main.tex`. Two nodes, each with the openib and tcp BTLs feeding the same Connect-IB HCA, one 40 Gb/s link carrying both paths; the sweep → dataset → RF → tuning-table chain below.
  - **Fig. 2** (4 panels, full width): `analysis/paper_assets.py` → `paper/figs/fig2.pdf`, built from the saved Phase 4 CSVs without retraining anything. (a) Allgather crossovers, IB 4×16; (b) Alltoall RF/oracle/random vs default, IB 4×16; (c) slowdown when IB's best algorithm is kept on IPoIB, both collectives; (d) Allgather learning curve on IPoIB.
  - **Table I**: a trimmed copy of `paper/tables/table1.tex` (random split, node split, transport split).
- **Traceability.** `paper/NUMBERS.tsv` maps every claim to the exact source line; `py paper/check_numbers.py` checks the text, the source lines, and that no number in the body lacks a row. Result: 65 rows, 220 numbers (119 distinct), **RESULT: OK**. A test with two planted numbers made it fail as it should. While testing it I found and fixed a tokenizer bug: numbers before `\%` had been cut to their integer part.
  - New derived numbers are in `data/p5_paper_numbers.txt`: the IPoIB 4×16 Alltoall stall (211–535 ms per call), default vs fastest there (198–708× at 256 B–2 KiB), IB's best vs fastest (227–825× at 128 B–2 KiB), and the sweep cost from the ledgers (4.21 h, 9.64 node-hours).
  - PML-MPI's numbers (Tables I–III, the 6% bound, the MRI speedups, "less than a second") were re-checked against the text of `refs/pml-mpi.pdf`.
- **Cut to fit** (full list and reasons in `paper/README.md`): the transport table (now one sentence), several Table I rows (random, single best, oracle, GB/KNN/SVM moved to text), the IPoIB versions and second collectives of the old Fig. 2 panels, the reverse transport split, feature importance, the openib start-up workaround, and the Hunold et al. and Open MPI documentation references.
- **Deviations stated in the paper:** Open MPI 2.1.1 instead of MVAPICH2; IB 3 vs IPoIB 5 repeats; 8 nodes never free; compute00 HT on; 29% memory-bandwidth spread between hosts; S6b's 10 iterations. **Not stated (space):** the learning curve's 8- and 17-configuration points use the RF's first grid point instead of a grid search (it's in STATUS Phase 4b and `data/p4b_report.txt`).
- The author block has no e-mail; add one if the course wants it.

### Final-day task A (2026-12-10): measured validation of the tuned tables
Goal: measure with fresh runs how much faster Allgather/Alltoall are when Open MPI uses our tables instead of its default (prompt P14). Cluster budget pre-approved: 3 h on at most 4 nodes.

**Key findings so far (snapshot 2026-12-10 02:20 master clock, details in the steps below):**
- *Rules files:* the size Open MPI 2.1.1 matches is `msg_bytes × nprocs` for both Allgather and Alltoall. The first rule must be at size 0 or the whole file is silently ignored. The library is a non-debug build, so `coll_base_verbose` shows nothing and every check is by timing. Proof job 35580 showed that a rules file is applied (within 0.98–1.05× of the forced algorithm) and that a broken file falls back silently to the default.
- *Node split:* scale features (log2 nprocs, total volume) do **not** fix the 1–2 → 4 node generalisation. They help IB Allgather a little and make IPoIB worse. Both versions are kept as tables (b) node and (b') nodefx.
- *Tables:* 56 rules files (oof 20, node 8, nodefx 8, exh 20), 0 invalid choices, 0 read-back mismatches. A table keyed only by comm size would conflict in 59–72 of the 210 IB configs per collective. We pass one file per layout instead.
- *Stuck processes:* orphaned `pmi_proxy` processes (MPICH/MVAPICH Hydra launcher, uid `student3` = the shared account's job uid), about 7.5 days old, each at ~99% CPU: **7 on compute01 (one 37 days old), 6 on compute02, 6 on compute03.** **compute04 and compute05 are clean** (load 0.00, no strays, job 35597 HOSTDIAG). compute00 and compute06 are busy with other users' jobs and have not been inspected.
- *Effect (diag jobs 35591/35594, 2-node Allgather 1 B–4 KiB vs the Phase 3 default, median):* 01+02: PPN 8 1.00, PPN 16 15.59. 03+04: PPN 8 0.97, PPN 16 1.83. 04+05: PPN 8 0.96, PPN 16 0.95. So **PPN ≤ 8 is unaffected and PPN 16 is unusable on 01/02/03.**
- *Clean-node check:* the first V21 rows (compute04+05, 2 nodes IB) are 0.93–0.98× the Phase 3 times (medians) for every variant.

**Overnight rules from Sai (prompt P15, 02:30):**
- 1- and 2-node runs go on compute04+05. 4-node runs at PPN 2/4/8 may use the current hosts (01/02/03 + 04). 4×16 runs only on 4 clean nodes.
- Check every ~30 min for 4 clean nodes (load ~0, no strays). ~~If none by about 09:00, skip 4×16~~ **Changed by P16 (02:40): cutoff 11:30, step 6 report by 09:00 on finished data, rerun if 4×16 finishes later.** Outcome: 4 clean nodes never came free, and 4×16 was skipped (35619 cancelled at 12:25).
- The stray processes may be paused or killed **only if proven ours**: their cmdline or cwd points to `~/BT2024209`, or they come from one of our finished job ids, and no live PBS job is on the node. Otherwise don't touch them and avoid those nodes.
- Budget: 3 h of cluster time on at most 4 nodes. Record every decision in STATUS.md (decision log below), and commit and push after each step. Do step 6 when everything is finished.

**Decision log (task A, overnight):**
- 02:17: V4A moved from 01/02/03/06 to 01/02/03/04. compute06 kept picking up another user's 2 h jobs, and PPN ≤ 8 is unaffected on 01/02/03.
- 02:21: **ownership probe of the strays** (job 35608, read-only, `cluster/owner_probe.sh`, log `data/raw/35608_p6_owner.log`). We can't ssh to compute nodes outside a job, so this ran as a 3-node PBS job.
  - All 19 processes are **Intel MPI 2018 Hydra `pmi_proxy`** (`/opt/apps/intel/compilers_and_libraries_2018.2.199/.../pmi_proxy`), ppid 1, cwd `/home/student3`, no PBS variables in their environment. Their control port is on **compute00**.
  - 18 belong to 6 four-node launches (proxy ids 1–3 on 01/02/03) started **2026-12-02 13:13–13:37**. One on compute01 was started **2026-11-02 14:23** (`--rmk user`, ssh key of the shared account).
  - **Not ours:** we only ever launch Open MPI 2.1.1 by full path (`orted`), always from `~/BT2024209/pmlmpi`. Our cluster jobs were 32801–33183 (Nov 27–28) and 35580+ (Dec 10). No file in the project directory is dated Nov 30–Dec 9. Nov 2 is before the project began (first commit Nov 27). The shared `~/.pbs_route/output` has other users' jobs from Dec 2 around those times (34048–34068).
  - **Decision: not touched in any way. compute01/02/03 are avoided for PPN 16.** The opt-in SIGSTOP/SIGCONT helper (`strays_signal`, `--pause`) was removed from `bench_lib.sh` and `make_validation.py`, never used.
- 02:23–02:26: **clean-host gate** added (`clean_gate` in `bench_lib.sh`, `make_validation.py job ... --gate DEADLINE_EPOCH`). It is read-only. On every host it counts `pmi_proxy` processes and processes averaging ≥ 50% CPU for ≥ 10 min, and runs only if all are 0 and the start is before the deadline.
  - Tested on the dirty hosts (jobs 35609, 35610): GATE_RESULT ok=0. 35610 counted pmi_proxy 7/6/6 and busy_procs 7/6/6.
  - 35609 exposed a bug (`ps -eo pcpu=,etimes=` makes `,etimes=` a header, so busy_procs read 0). Fixed before 35610.
- 02:28: **4×16 (V4B) submitted as job 35611**, pinned to **compute00/04/05/06**, afterany 35606, with the gate and deadline 1796873400 = 09:00 IST by the compute-node clock (about 09:13 master).
  - These are the only possible clean hosts: 04/05 are clean, 00/06 currently run other users' jobs, 01/02/03 have the strays, and compute07 doesn't run jobs. compute00 was also one of Phase 3's 4-node hosts.
  - PBS starts it only when all four are free. If any host is dirty at start, or it starts after the deadline, it makes no launches. If it hasn't started by about 09:15 master, it is cancelled and 4×16 is skipped.
  - Node availability is checked every ~30 min and logged in `data/p6_node_checks.txt`.
- 02:29: **dependency chain broke.** Jobs 35605 and 35606 (catch-ups) and 35611 (V4B), all held on a dependency, **vanished from the queue** between 02:23:52 and 02:29:30. PBS here keeps no job history and `tracejob` shows nothing, so the cause is unknown.
  - What we saw: 35597 still listed `beforeany:35598`, a job deleted at 02:17 with the site wrapper's `qdel -W force`, and **no** link to its new dependent 35603. So 35603 might never have been released either.
  - Note also that the shared-account `qdel` wrapper lets any student4 user delete any `student4_*` job.
  - **Decision: no more dependency chains.** 35603 was cancelled. V4A and V4B were resubmitted **without dependencies**, pinned to their hosts with `place=excl`, so PBS starts each one only when all its hosts are free. Each job does its own catch-up: a second `run_sweep` pass over the same plans runs only launches missing from the ledger (`make_validation.py --repass`).
  - V4A = **35613** (01/02/03/04). It can't start before V21 (35597) releases compute04, and it was submitted before V4B, so it goes first when 04 frees. V4B = **35614** (00/04/05/06, gate + 09:00 deadline).
  - If V21 has missing launches when it ends, its catch-up is submitted by hand. I check the queue every few minutes and resubmit anything that disappears.
- 02:40: **4×16 cutoff moved from 09:00 to 11:30 (Sai, prompt P16); the clean-node gate stays.** A queued job's script is fixed at submission, so 35614 was cancelled and resubmitted as **35619**. Same hosts compute00/04/05/06, `GATE_DEADLINE=1796882400` = 11:30 IST by the compute-node clock (about 11:43 master), in-job catch-up pass.
  - **Reporting plan (P16):** step 6 runs on everything finished as soon as V21 and V4A are done (expected ~03:40), and again at 09:00 if anything changed. 4×16 rows are left out until job 35619 has completed. So `data/p6_validation_report.txt`, the figure and the table are ready by 09:00 for the paper.
  - If 35619 finishes later (by about 12:15 at the latest), step 6 is rerun including 4×16, and the report, figure and table are updated. If 4×16 never gets clean nodes before 11:30, that is recorded and the 09:00 report is final. Without 4×16, the figure uses 4 nodes × 8 PPN and says so.
- 02:48: **V21 (35597) finished: 264/264 launches OK** (`analysis/check_sweep.py`: 5544 rows, 0 log mismatches, RESULT OK; `data/p6v_check_35597.txt`). No V21 catch-up needed. Data in `data/p6v_{ib,ipoib}.csv` + ledgers, log `data/raw/35597_p6_v21.log`.
  - Note: compute05 has hyperthreading on (40 ncpus). Phase 3's 2-node pair 01+02 had it off. All variants ran on the same pair, so tuned vs default is unaffected.
  - An interim step-6 report on V21 alone was written (`data/p6_validation_report.txt`, no figure yet) and will be replaced once V4A is in.
- 02:49: V4A (35613) didn't start when compute04 freed. Another student4 user's job 35622 (40 min walltime, non-exclusive, 4 cores each on 01/02/03/06) started at 02:44 on its hosts, so V4A waits until about 03:25 at the latest. compute04/05 are free and clean, but there's no free exclusive 4-node set without 01/02/03.
- 02:50–03:05: **diag3 (job 35624, compute04+05, 14 min; `analysis/p6_diag3.py` → `data/p6_diag3_report.txt`).** Why was the biggest V21 loss (IPoIB 2×16 Alltoall at 64 KiB: tables 8–15× slower than the default) so large?
  - On compute04+05, **forced** linear and linear_sync are just as slow as the rules runs that select them. At 64 KiB: linear 13.6×, linear_sync 6.9× the default. At 128 KiB: 8.8× and 5.6×. Pairwise (the default's choice) is fine.
  - On Phase 3's compute01+02, the same forced algorithms were the *fastest* at 64 KiB (linear 7375 µs vs default 9814 µs).
  - ib0 is identical on 04 and 05 (connected mode, MTU 65520, same kernel and TCP buffers). compute05 has HT on.
  - **Conclusion: a host effect, not a rules-file effect.** The best IPoIB algorithm at ≥ 64 KiB changes between two node pairs whose extracted hardware features are identical. That is the same "hidden network behaviour" point as Part B, now seen between node pairs on one transport.
  - The job took 14 min, not the ~3 I estimated, because linear stalls at 64–128 KiB. Cluster time for task A so far is about 1.0 h.
- 04:10: step 6 report v1 on V21 + V4A (block below).
- 09:00: **no rerun needed.** No job had finished since v1 (35619 had not started), so v1 is exactly the "step 6 on everything finished by 09:00" report.
  - The node watcher stopped with exit code 4 after its 06:08 check (cause not recorded), so `data/p6_node_checks.txt` has no lines between 06:08 and 12:25. 35619 was still queued at 12:25, so PBS never found its four hosts free in that gap either.
- 12:25: **4×16 not measured. Job 35619 cancelled** (`qdel`, 12:25:57 master; it had been queued since 02:40 with "Insufficient amount of resource: host"). It needed exclusive use of compute00/04/05/06, the only four clean nodes (01/02/03 have the strays, compute07 runs no jobs).
  - compute04 and compute05 were idle, but compute00 and compute06 ran other users' jobs at every logged check (02:32–06:08 and 12:25).
  - It never started, so it used no cluster time and made no launches: no log, no `p6v_*` rows, no wrapper output.
- 12:30: **step 6 final** (block below). `p6_validate.py` now lists layouts with no validation data (`--why-missing` gives the reason), and section 3 shows the 4×8 figure layout instead of an empty 4×16 heading. Numbers are unchanged from v1, `data/p6_validation_configs.csv` is unchanged, and the figure is byte-identical.

- **Step 1: dynamic rules format verified from the source** (`data/ompi_dynamic_rules.txt`, quoted lines with paths and line numbers).
  - Switches: `--mca coll_tuned_use_dynamic_rules 1 --mca coll_tuned_dynamic_rules_filename <file>`.
  - File format: number of collectives, then per collective its id (Allgather 0, Alltoall 3), number of comm sizes, then per comm size the number of rules and lines `<msg size> <alg id> <fan-in/out> <segsize>`. `#` starts a comment.
  - The first rule must be at size 0, or the whole file is rejected. The last rule with size ≤ the computed size wins, and comm sizes match the same way.
  - **The size matched is `type_size × comm_size × count` for both collectives** (`coll_tuned_decision_dynamic.c` 117–119 and 405–407), i.e. `msg_bytes × nprocs` with OMB. Note that the fixed Alltoall rule uses the per-rank block size instead.
  - Algorithm ids = forced ids; 0 = fixed rule. A file rule beats a forced algorithm.
  - linear_sync's request limit is 0 ("no limit") on both paths, so the file and forced variants behave the same.
  - **The library is a non-debug build (`OPAL_ENABLE_DEBUG 0`).** So `coll_base_verbose` prints nothing from coll/tuned, and a bad file is ignored *silently*. Every check is therefore by timing.
- **Step 4: a rules file is really applied** (job 35580, compute01+02, IB 2×4, 24 launches, all OK, 62 s; `data/p6_proof_report.txt`, check `data/p6_proof_check.txt` RESULT OK).
  - The hand-written table `cluster/rules/proof/` sets Allgather ring → Bruck at 64 B → linear at 8 KiB, and Alltoall linear_sync → modified Bruck at 32 B → linear at 4 KiB, with thresholds in `msg × nprocs` units.
  - The rules launch is within 0.981–1.050× (Allgather) and 0.994–1.014× (Alltoall) of the expected forced algorithm at all 21 sizes. It is the nearest forced algorithm at 19/21 and 18/21 sizes; the others are where two forced algorithms are within a few percent of each other.
  - At the 6 sizes per collective where a per-rank reading would pick another algorithm, the rules launch is 0.34–0.79× or 1.66–2.09× that algorithm. So the `× nprocs` unit is confirmed.
  - The deliberately broken file (first rule not at 0) gives the default's time at every size (ratio 0.978–1.014): silent fallback, as the source says.
  - `cluster/bench_lib.sh`: the plan `alg` field may now name a rules table (`cluster/README.md`). A missing file is a SKIP, never a silent default.
- **Step 2: node-split features, mostly a negative result** (`analysis/node_split_features.py`; `data/p6_node_features_report_rf.txt`, per seed `data/p6_node_features_runs_rf.csv`).
  - Candidates F0 (Phase 4a: log2 msg, nodes, PPN, nprocs) and F1–F5, built from log2 nprocs, log2 PPN, log2(msg×nprocs) and log2(msg×PPN).
  - Selection never touched 4-node data: train on 1 node, validate on 2 nodes, RF, 5 seeds, lowest validation regret averaged over both transports, per collective. IPoIB has no 1-node runs, so its selection trains on the shared intra-node runs.
  - Chosen: **Allgather F2** (F1 + total volume; 8.54% vs F0 10.29%). **Alltoall F3** (F1 + both volumes) by a negligible margin: 39.35% vs F0 39.42%, just past the 0.05-point tie rule.
  - **One test on 4 nodes, RF, 10 seeds, mean regret (F0 → chosen; default):**
    - IB Allgather: 3.46 → 2.75% (default 3.50).
    - IB Alltoall: 9.47 → 8.92% (default 9.00). So it's now level with the default, not better.
    - IPoIB Allgather: 3.51 → 4.75% (default 5.32). Worse.
    - IPoIB Alltoall: 302 → 311% (default 2384). Worse.
  - IPoIB here trains on the shared 1-node runs + IPoIB 2-node. The Phase 4a protocol (IPoIB 2 nodes only, F0) gives 2.35 / 324%.
  - **Conclusion: the scale features do not fix the node split.** They help IB Allgather a little and hurt IPoIB. Since the result is mixed, table (b) is kept in both versions.
  - **Full run with GB and the random-split check** (`data/p6_node_features_report.txt`, per seed `data/p6_node_features_runs.csv`; 2006 s on the laptop). Its seed-0 RF choices (`data/p6_node_choices_fullrun.csv`) are identical to the quick run's in all 672 rows.
    - **GB node split** (mean regret, F0 → chosen; default): IB Allgather 2.22 → 1.91% (3.50); IPoIB Allgather 3.41 → 2.33% (5.32); IB Alltoall 9.85 → 9.38% (9.00), so still worse than the default; IPoIB Alltoall 268 → 333% (2384). GB does a little better than RF on Allgather, but neither model beats the default on 4-node IB Alltoall.
    - **Random 70/30 split, F0 → chosen (mean regret): the new features make IB worse.** IB Allgather RF 1.99 → 2.50%, GB 2.16 → 2.48%. IB Alltoall RF 1.28 → 2.96%, GB 1.53 → 2.12%. On IPoIB, Allgather improves (RF 1.02 → 0.67%, GB 1.01 → 0.46%) and Alltoall is mixed (RF 6.10 → 4.69%, GB 6.17 → 8.47%).
    - So the scale features are not a free improvement, and F0 stays the main feature set. Table (a) oof uses F0, as before.
- **Step 3: rules tables** (`analysis/make_rules.py`; `data/p6_rules_report.txt`, `data/p6_tables.csv`; files in `cluster/rules/<table>/<tr>_n<N>_p<P>.rules`).
  - Tables: **oof** (a) = RF out-of-fold, seed 0, 20 layouts. **node** (b) = RF trained on 1–2 nodes, F0, 8 four-node layouts; for IB it is identical to Phase 4a's `rf_node_choice_seed0`. **nodefx** (b') = the same with F2/F3, 8 layouts. **exh** (c) = Phase 3 oracle, 20 layouts.
  - 56 files, 0 invalid choices. Read back with a Python copy of Open MPI's parser and matching: 0 mismatches over all 21 sizes × 2 collectives.
  - **Predicted from the Phase 3 sweep** (mean / geo speedup over default): IB Allgather oof +2.03 / +1.55%, exh +3.53 / +3.06%; IB Alltoall oof +12.76 / +11.29%, exh +13.57 / +12.23%. IPoIB numbers are in the report; the IPoIB Alltoall means are dominated by the 4×16 stall.
  - **Conflicts in a comm-size-keyed table:** IB has 210 configs per collective in layouts that share a process count with another layout. Of these, 68 / 59 (oof, Allgather / Alltoall) and 72 / 71 (exh) have differing choices. IPoIB: 2 / 42 (oof) and 2 / 44 (exh) of 126.
  - For the exhaustive table, one compromise choice per (nprocs, size) costs 2.37% / 3.60% mean (max 14.2% / 14.8%) on IB. Our runs avoid the conflict by passing one file per layout.
- **Step 5: validation sweep.** The first chain (35586–35589, prefix `p6val`) was cancelled. A second chain (prefix `p6v`) is running on hosts checked to be clean. 4×16 is held for a decision.
  - Time estimate (`cluster/make_validation.py estimate`, `data/p6_estimate.txt`): 584 launches, **1.72 h** of launch time, so no cuts were needed (the rule was to cut only above ~2.5 h). Split: V21 (2 nodes IB+IPoIB, 1 node IB) ≈ 0.46 h, V4A (4 nodes, PPN 2/4/8) ≈ 0.59 h, V4B (4×16) ≈ 0.68 h.
  - Design: default + (a) oof + (c) exh for every layout, plus (b) node and (b') nodefx at 4 nodes. Same OMB settings and repeats as Phase 3 (IB 3, IPoIB 5); `-i 10 -x 2` only for IPoIB 4×16 Alltoall, as S6b. Shuffled rounds per plan (`cluster/plans/p6_v*.txt`). Results go to `results/p6v_{ib,ipoib}.csv`. Each job logs the sha256 of all 56 rules files, plus a `### HOSTDIAG` load and top-process snapshot of every host at the start.
  - **Why the first chain was cancelled.** In 35586 (compute01+02), PPN ≤ 8 matched Phase 3 within about 1–2%, but the 2×16 launches were 17–21× slower. Diagnostic jobs 35591 and 35594 (`data/raw/35591_p6_diag.log`, `35594_p6_diag2.log`) found **orphaned `pmi_proxy` processes** (MPICH/MVAPICH Hydra, owned by the shared account's `student3` uid), about 7.5 days old, each at ~99% CPU: **7 on compute01 (one of them 37 days old), 6 on compute02, 6 on compute03; none on compute04 or compute05.** They are not ours, so we did not kill them.
    - 2-node Allgather 1 B–4 KiB, osu default vs the Phase 3 default (median ratio): 01+02 PPN 8 1.00, PPN 16 15.59; 03+04 PPN 8 0.97, PPN 16 1.83; **04+05 PPN 8 0.96, PPN 16 0.95**.
    - So any layout that uses all 16 cores on 01/02/03 is unusable while these run. PPN ≤ 8 leaves enough free cores and is unaffected.
    - The 37-day orphan on compute01 was already there during Phase 3. It may have added noise to Phase 3's 16-PPN runs on compute01; one busy core out of 20 is far smaller than today's 6–7.
    - The 35586 partial rows are kept apart (`data/p6_aborted_35586/`) and never used. The new prefix `p6v` guarantees they can't be resumed into the new CSV.
  - **New chain (master clock):**

    | Order | Job | What | Hosts |
    |---|---|---|---|
    | 1 | 35597 | V21: 2 nodes IB+IPoIB, then 1 node IB (264 launches, est. 0.46 h); started 02:11:52 | compute04+05 (1-node part on compute04) |
    | 2 | 35603 | V4A: 4 nodes, PPN 2/4/8, IB+IPoIB (240 launches, est. 0.59 h), afterany 35597 | compute01/02/03/04 |
    | 3 | 35605 | catch-up of V4A (only missing launches), afterany 35603 | compute01/02/03/04 |
    | 4 | 35606 | catch-up of V21, afterany 35605 | compute04+05 |

    V4A was first submitted on 01/02/03/06 (35598, with catch-ups 35599/35600). Those were cancelled at 02:17, before they started, because compute06 had picked up three 2 h jobs from another user and more kept arriving. PPN ≤ 8 on 01/02/03 is unaffected by the orphans (diag: PPN 8 ratio 0.97–1.00), and compute04 is clean.
  - **V4B = 4 nodes × PPN 16** (IB, IPoIB Allgather, IPoIB Alltoall `-i 10`; plans `cluster/plans/p6_v4b_*.txt`, 80 launches, est. 0.68 h): job 35611, then 35614, then 35619, which **never ran** and was cancelled at 12:25 (see the decision log above).
  - **Host deviations from Phase 3:** 2 nodes on compute04+05 (Phase 3: 01+02); 1 node on compute04 (Phase 3: 06); 4 nodes on 01/02/03/04 (Phase 3: 00/01/02/06). All are the same CPU with HT off. Tuned vs default is unaffected, because every variant runs in the same job on the same hosts. The measured-vs-predicted comparison does include the host change, and the report shows the default now vs in Phase 3. The first V21 rows (2 nodes, IB) are 2–7% faster than Phase 3 for every variant (medians 0.93–0.98).
  - **Expected finish (master clock):** V21 ends about 02:40. V4A then runs about 02:40 → 03:20, and the catch-ups add a few minutes, so the chain should be done by **about 03:30**. One risk: queued job 35540 (another student4 user, compute04+06, 30 min) may be given compute04 first, but it also needs compute06, which is busy.
  - Note: the `### JOB start=` stamps in the logs come from the compute-node clocks, which are about 13.5 min behind the master (35597: master stime 02:11:52, log start 01:58:19).
  - Cluster time used by task A so far: proof 35580 (1 min), 35586 (about 3.3 min logged before the qdel), diags 35591/35594 (under 1 min each). With V21 + V4A (≈ 1.05 h) the total stays well under the 3 h approval; V4B would add about 0.7 h.
  - Submissions are logged in `data/p6_submissions.csv`.

- **Step 6, final report (v1 written 04:10; finalised 12:30 with the 4×16 note; numbers unchanged).** 4×16 was **not measured** (job 35619 cancelled, see the decision log), so these numbers cover 1×2 … 4×8. Jobs 35597 + 35613: 504/504 launches OK (`check_sweep.py` RESULT OK, 10584 rows; `data/p6v_check_35613.txt`). V4A started 03:24 master and ran 38 min; its in-job catch-up pass found nothing to redo. Report `data/p6_validation_report.txt`, per config `data/p6_validation_configs.csv`, figure `paper/figs/fig_p6_validation.pdf/.png` (4 nodes × **8** PPN, since 4×16 wasn't measured; the titles say so), table `paper/tables/table_p6_validation.tex`.
  - **Measured mean / geometric-mean speedup over the Open MPI default** (all layouts 1×2 … 4×8; (b) and (b') are 4-node only):

    | | (a) RF oof | (b) node, F0 | (b') node, new feat. | (c) exhaustive |
    |---|---|---|---|---|
    | IB Allgather | +1.04 / +0.51% | −0.26 / −0.68% | +0.97 / +0.64% | +2.08 / +1.57% |
    | IB Alltoall | +13.28 / +11.70% | +7.85 / +5.92% | +8.03 / +6.11% | +13.67 / +12.15% |
    | IPoIB Allgather | +1.96 / +1.39% | +2.83 / +1.79% | +1.15 / +0.61% | +3.41 / +2.83% |
    | IPoIB Alltoall | +40.58 / +28.81% | +41.45 / +32.14% | +42.28 / +33.54% | +45.41 / +35.51% |

  - **Maximum speedups:** IB Allgather ×2.39 ((a), 2n×16, 1 KiB). IB Alltoall ×1.92 (4n×2, 4 KiB). IPoIB Allgather ×1.62 (4n×8, 32 KiB). IPoIB Alltoall ×3.65 (a) and ×3.84 (c) (2n×16, 256 B).
  - **Where the tuned table loses** (it runs a different algorithm and every repeat is slower than every repeat of the default):
    - IB Allgather (a) 19 of 231 configs, (c) 7. IB Alltoall (a) 10, (c) 6. IPoIB Allgather 0 and 0. IPoIB Alltoall (a) 4, (c) 1. (b)/(b') of 63: IB AG 8/5, IB A2A 7/7, IPoIB AG 5/5, IPoIB A2A 0/0.
    - **Worst cases:**
      - IPoIB Alltoall 2n×16 at 64 KiB: (a) **8.4× slower** (+742.7%), (c) 7.7× (+673.4%). This is a host effect (diag3 above).
      - IPoIB Alltoall 4n×8 at 256 KiB: (a) 7.6× slower. Here the RF's out-of-fold choice (linear) was a misprediction that the Phase 3 sweep already showed to be 8.6× slower.
      - IB Allgather (a) +45.9% at 1n×4, 4 KiB. IB Alltoall (b) +68.4% at 4n×8, 64 KiB.
  - **Measured vs predicted (from the Phase 3 sweep):** for tables (a) and (c), measured is at or below predicted in every cell, e.g. IB Alltoall (a) 13.28 vs 13.76%, IPoIB Allgather (a) 1.96 vs 4.21%. *Corrected 2026-12-10 (task C):* this does not hold for (b)/(b'). IPoIB Allgather (b) is 2.83 vs 1.95% predicted, (b') 1.15 vs 0.11%, and IB Alltoall (b') 8.03 vs 7.84%; IB Alltoall (b) matches exactly (7.85 vs 7.85%). Correlation of per-config log ratios is 0.72–0.99.
  - **IB Allgather gains are small.** At 1 node the tables are 0.2–3.4% *slower* than the default. Most of those configs run the same algorithm as the default, and section 4 of the report shows why: **the dynamic-rules path itself costs a median +0.02–0.03 µs per call** (table slower in 94–97% of same-algorithm configs under 2 µs, i.e. about 3% of a 0.6 µs intra-node call, and nothing measurable above 20 µs).
  - Default now vs Phase 3 (median ratio): IB 0.99/0.99, IPoIB 0.97/0.97. The 2-node runs on 04+05 are 3–8% faster than on 01+02, and the 4-node runs are within 2%.
  - **4×16 was not measured** (job 35619 never got four clean nodes and was cancelled at 12:25). The report header and the LaTeX note say so. Phase 3's IPoIB 4×16 Alltoall stall therefore has no measured validation.
  - In the LaTeX table, `%+.1f` gives (b) IB Alltoall +7.8 (report: +7.85) and (b) IPoIB Alltoall +41.4 (report: +41.45).
  - Cluster time for task A, final: about 1.65 h of the 3 h approved (V21 37 min, V4A 38 min, diag3 14 min, small jobs about 6 min; 35619 used none).

### Final-day task C (2026-12-10): paper updated with the measured validation
- **`paper/main.pdf`**: still exactly 2 pages (IEEEtran 10 pt, no text shrunk), no overfull boxes. Both pages rendered at 100–150 dpi and inspected: no overflow, no overlaps.
  - Fig. 1 natural width is 251.9 pt, under the 252 pt column, so it isn't scaled and its text is 7 pt. Before this it was 271 pt and scaled to 93%, i.e. 6.5 pt.
  - Fig. 2 is one column, 3.5 in wide, with all text at 7 pt.
  - `py paper/check_numbers.py`: 71 rows, 281 numbers (122 distinct), **RESULT: OK**.
- **What changed**:
  - **Abstract, Q1 and conclusion** give the measured speedup of Open MPI with the RF table over its default: 1.0/13.3% IB, 2.0/40.6% IPoIB, within 1.2/0.5% of the exhaustive table (IB). They compare it with PML-MPI's 6.3/2.5% and its 6% bound.
  - **Q1** also has the sweep's 12.2% (the default never uses linear-sync, the fastest Alltoall in 112 of 252 configs) and the losses with their causes:
    - 8.4×/7.7× at IPoIB Alltoall 2×16, 64 KiB: a host effect;
    - 7.6× at 4×8, 256 KiB: an RF misprediction, 8.6× in the sweep;
    - 1 node: the rules lookup (0.02–0.03 µs, about 3% of a sub-2 µs call) plus a few misses make the IB Allgather table 0.2–3.4% slower per layout.
  - **Layouts** are spelled out wherever measured numbers appear: IB 1–2 nodes × PPN 2–16 and 4 × 2–8; IPoIB 2 × 2–16 and 4 × 2–8. One line says 4×16 wasn't validated because four clean nodes never became free.
  - **Node split reconciled:** the sweep regret (no better than the default) is dominated by 4×16, where the node-split RF's mean speedup is −8.8%. At 4 × PPN 2–8 the sweep predicts +7.85%, which is exactly what was measured. The scale-feature attempt is one sentence: 4-node IB Alltoall regret only fell to 8.92%, IPoIB got worse, and IB random-split regret rose from 1.28 to 2.96%.
  - **Q2 node-pair finding** (diag3): at 2×16, 64 KiB, linear-sync and linear were the two fastest IPoIB Alltoall algorithms on compute01/02 in the sweep (7323/7375 µs vs the default's 9814), but 6.9×/13.6× slower than the default on compute04/05.
  - **One Table I** (sweep accuracy, regret, measured speedup) replaces the two tables. Huge regrets are written as "× the fastest time": default 12.2×, IB-trained RF 18.0× (formerly 1118% / 1700%).
  - **Fig. 2** now has 2 panels: (a) measured IB Alltoall at 4×8 for each table over the default; (b) the simplified sweep slowdown map. The old sweep panels and the learning curve were dropped; the learning curve is still in `paper/figs/fig2d.pdf`.
  - **"What we did" sentence** at the end of the Introduction: what was reproduced, changed and added.
  - **`paper/README.md`** has the full cut list, the "× slower" table and the deviations.
- **Reviewer pass: mismatches found and fixed:**
  - The node-pair sentence first said forced *linear* was the fastest at 2×16, 64 KiB in the sweep. The fastest was linear-sync (7323 µs), with linear 0.7% behind. Fixed to "linear and linear-sync".
  - "Random-split regret rose" with scale features is true only on IB; on IPoIB it fell (Allgather 1.02 → 0.67%, Alltoall RF 6.10 → 4.69%). Now says "IB random-split regret rose".
  - The 1-node slowdown was first attributed to the rules lookup alone. The exhaustive table is faster than the RF table at 1n × 8/16 (+1.37/+1.51 vs −0.16/−0.63%), so misses contribute too. Now says "the rules lookup … and some misses".
  - The STATUS claim "measured ≤ predicted in every cell" is false for (b)/(b'). Corrected in the task A section above.
  - Hardware: the paper already had Connect-IB `mlx5_0`, 4X QDR, 40 Gb/s and 125.6 GiB, matching `data/features.json` and `CLUSTER_FACTS.md`. CLAUDE.md's old ConnectX-3/FDR10 never appeared in the paper.
  - compute05 has hyperthreading on, so the two node pairs are **not** identical in every PML-MPI feature (the thread count differs). The paper says "same CPU model, HCA, link and `ib0` settings", and the Testbed lists compute05's hyperthreading.
- `data/p7_paper_numbers.txt` (new, from `analysis/paper_assets.py`) has the measured gap to exhaustive (1.23/0.48% IB, 1.60/11.17% IPoIB; 6.45% without the 4×8 256 KiB miss), the two losses, and the 1-node same-algorithm counts. `data/p5_paper_numbers.txt` is unchanged.
- No bibtex: the four references are an inline `thebibliography`.
- **Revision (14:10): Fig. 2a is now a bar chart.** It shows the measured mean speedup over Open MPI's default for the RF held-out and exhaustive tables, in four groups, with values printed on the bars.
  - One dot per layout; red if slower than the default (RF 7 of 36, exhaustive 4 of 36, at most 3.4%). The y-axis is "Measured speedup over default (%)". All text is 7 pt.
  - It replaces the per-size line plot of IB Alltoall at 4×8. The caption and the text changed with it:
    - the node-split sentence now reads "at 4×8 it still loses 26–68% at five sizes", without the figure reference;
    - Q1 now counts every losing layout (red dots), not only the 1-node ones. IPoIB Allgather at 2×2 and 2×8 and IB Alltoall at 1×2 also lose, by at most 3.4%, which the text had not mentioned.
  - To stay at 2 pages, wording was trimmed in the Limitation-of-the-state-of-the-art, Testbed, Q1 and Q2 paragraphs and the Table I footnote. No number or claim was removed; "(TCP stalls at 4×16)" left the footnote and stays in Q2.
  - The figure data is in `data/p7_paper_numbers.txt` ("Fig. 2a data"). NUMBERS.tsv has 71 rows; check RESULT OK. Both pages rendered at 150 dpi: no overflow, no overlaps, no overfull boxes.
- **Revision (18:35, branch `fig4`, merged): Fig. 2 is one full-width four-panel `figure*` at the top of page 2.**
  - Panels: (a) the measured speedup bars; (b) IB Alltoall 4×8, each algorithm over the fastest per size, default dashed (sweep); (c) the IB-best-on-IPoIB map; (d) the IPoIB Allgather learning curve vs the IB-trained RF and the default.
  - Only existing data (`p6_validation_configs.csv`, `p4a_configs_ib.csv`, `p4b_pairs.csv`, `p4b_lc.csv`, `p4b_runs.csv`).
  - Every figure text is 7 pt (checked on all 49 text objects), and the figure is exactly 516 pt wide, so it is not scaled.
  - Still 2 pages, no overfull boxes; the one underfull line is the old one. Every earlier number is still in the paper; only duplicates were dropped (see `paper/README.md`). NUMBERS.tsv: 71 rows, RESULT OK.
  - `paper/main_safe.pdf` (local, not committed) is the 2-panel version from before this revision.

### Final-day task D (2026-12-10): video materials and live demo
- **Live demo** `demo/run_demo.ps1` (VS Code PowerShell terminal). Over `ssh nhpc` it picks two free nodes among compute04/05/06 and submits a 2-node, 2-minute, `place=excl` job (`cluster/demo/demo.pbs.in`, via `cluster/demo/demo_remote.sh`). The job runs `clean_gate`, then IB Alltoall on 2 nodes x 8 PPN, 1 B to 8 KiB, default vs `cluster/rules/oof/ib_n2_p8.rules` (the validation file), 3 repeats each, interleaved (`cluster/plans/demo_ib_n2_p8.txt`). The laptop copies the log to `demo/out/` and prints the table (`demo/demo_table.py`, which reuses `parse_omb.blocks` and `make_rules.read_rules/lookup`).
  - Why this configuration: in validation (job 35597) every repeat of the table beat every repeat of the default at 1 B to 256 B and 4 to 8 KiB (1.14x to 1.63x); 512 B to 2 KiB is within 1% (same or equivalent algorithm). At 16 KiB the table loses (0.85x); the printout says so. The Phase 3 sweep on compute01+02 predicted the same speedups, so the win does not depend on the host pair.
  - **Tests (cluster time about 1 min in all):**
    - Job 35999 (compute05+06): 13 s end to end; 1.32x to 1.62x at 1 to 128 B, within 0.03x of validation at every size.
    - Job 36000 (compute02+03): the clean check found `pmi_proxy`=6 on each (busy_procs 6 and 16), so the job ran no benchmark. The other user's strays are still there at 18:53 master time. After this, compute01/02/03 were dropped from the demo's automatic choice. compute05+06 were busy at that moment only because of our own job 35999's exit lag (about 3 min).
    - Job 36001 (compute05+06), final script: 13 s; 1.30x to 1.61x at 1 to 128 B.
  - The fallback `demo/show_saved.py` prints the same table from `data/p6v_ib.csv` (job 35597) in about 1 s. It was tested, and so were the "node busy" path (`-Hosts compute04,compute05` while compute04 was taken) and the "not clean" path (job 36000). If PBS keeps the job queued for more than 20 s, the script cancels its own job.
  - Windows PowerShell 5.1 strips embedded double quotes from native arguments, which broke an inline `ssh` command during testing. Hence the plain-word subcommands of `demo_remote.sh`. The execution policy is RemoteSigned (CurrentUser), so the local script runs as is.
- **`video/RECORDING_GUIDE.md`**: "Before you hit record" checklist, 16 timed steps (TIME / DO / SAY / NOTE), fallbacks, "After recording", and a source for every spoken number. SAY text is 626 words, about 4:28 at 140 words a minute, ending at about 4:48 with window switches. The code-tour line numbers were checked against the current files: `bench_lib.sh` 206–213, 232–233, 353–358; `parse_omb.py` 96–117; `analyze.py` 140–157, 248–261; `make_rules.py` 90–100; `ib_n2_p8.rules` 14–23.
- **`video/slides.tex` → `video/slides.pdf`**: 5 beamer slides (16:9, 11 pt): title; problem, PML-MPI and the gap; key results (+13.3%, +40.6%, 0.5%, 47.9%) with `paper/figs/fig2.pdf`; challenges and solutions; conclusion and future work. No overfull boxes; all 5 pages were rendered and inspected.
- **`video/background_notes.md`** (plain-words explanations of every concept, incl. why linear sync can beat modified Bruck, hedged: Open MPI's `coll_base_alltoall.c` shows basic linear and linear sync use the same staggered order, but basic linear creates and frees persistent requests on every call; not profiled) and **`video/qa_cheatsheet.md`** (10 hard questions plus spares).
- **`video/SIMPLE_SCRIPT.md`** (19:35, user request): the short version to present from. No slides; each part is SHOW (paper page and heading, figure panel, or file and lines) then SAY; 590 spoken words. The long guide stays as reference.
- `paper/` untouched.

## Next
0. ~~Task A step 6~~ **Done (12:30).** ~~Put the measured validation into the paper~~ **Done in task C (13:30).** ~~Video materials~~ **Done in task D (19:20).**
1. Rehearse with `video/SIMPLE_SCRIPT.md` (no slides; the long guide is reference) and a timer, test the demo once at least 10 minutes before recording, then record (at most 5:00), upload to Google Drive with "Anyone with the link" sharing, and test the link in an incognito window.
2. Read the PDF end to end yourself and mark anything unclear or wrong; re-run `py paper/check_numbers.py` after any edit, and recompile to confirm it's still 2 pages.
3. Class talk (explained for a 10th-standard audience): `video/slides.pdf` is a starting point; the old two-collective figures in `paper/figs/` have more detail for backup slides.
4. README for the repository and final tidy-up.

## Decisions taken
- 2026-11-27: Library = **Open MPI 2.1.1** as planned. 4.0.0rc5 isn't installed on the compute nodes, so there's no real alternative.
- 2026-11-27: Remote dir = `~/BT2024209/pmlmpi`.
- 2026-11-27: Paper PDFs in `refs/` are git-ignored (copyright). Renamed to `refs/pml-mpi.pdf` and `refs/hipc-model-paper.pdf`.
- 2026-11-27: OMB 7.5.3, default OMB iteration counts (1000 per size up to 8 KiB, 100 above; warm-up 100/10), `-f` for min/max/iterations, sizes 1 B to 1 MiB.
- 2026-11-27: Every launch preloads `cluster/initfix/libinitfix.so`. It touches only `MPI_Init`, and timings with and without it match. It goes in the paper as a reproducibility note.
- 2026-11-27: The "default" baseline = IB transport flags with no algorithm flags. Runs with no BTL flags at all aren't used, because a failed openib start-up would silently fall back to TCP.
- 2026-11-27: Run logs go to `results/` (mode 1733), with a full copy in the wrapper's `.out` file. Raw logs are kept in `data/raw/`.
- 2026-11-27 (your decision): **Repeats: IB 3, IPoIB 5.** IPoIB is much noisier than IB (osu_bw varies 23% vs under 1%), so its extra repeats use the spare budget where they help Q2/Q3 most. Full sweep estimate: 4.5–7.3 h (mid 5.9 h), under the 8 h budget.
  - Note for the analysis (not part of the decision): with unequal repeat counts, the Q3 noise/decidability comparison between transports should either use the same number of repeats on both or state the difference.
- 2026-11-27 (your decision): **compute00 fallback for 4-node jobs.** If four non-hyperthreaded nodes (01/02/03/04/06) aren't free when a 4-node job is due, compute00 (HT on, 40 ncpus) may be one of the four. Conditions:
  - Ranks are bound to physical cores only (`--bind-to core`, PPN ≤ 16, so no two ranks share a core).
  - Non-HT nodes are always preferred whenever free.
  - Hostnames are recorded. Every CSV row already carries `hosts`, so the analysis can compare runs with and without compute00 and check for any effect.
  - On compute00 the "threads" hardware feature reads 40 instead of 20.
- 2026-11-28 (your decision): **S6b rerun with OMB `-i 10 -x 2`** (10 timed iterations and 2 warm-up for every size) for all 5 algorithms of IPoIB 4 nodes x 16 PPN Alltoall. The reason: TCP retransmission stalls of about 0.3 s per call from 256 B up (job 33153). Logged in `make_sweep.py` (OVERRIDES). It's a stated deviation from the 1000/100 iterations used everywhere else; the CSV `iters` column shows 10.
- 2026-11-28 (Phase 4a, analysis definitions; my choices, change them if you disagree):
  - Label/oracle = fastest **forced** algorithm (median of repeats). The default is a policy, not a label. For its accuracy we use the algorithm Open MPI 2.1.1's fixed rule names, which the timings confirm (±5% in 485 of 504 configs). Its regret always uses its own measured time.
  - Decidable = repeat ranges (min–max) of the best and second-best don't overlap.
  - Random baseline = expected time of a uniformly random valid algorithm.
  - An invalid prediction (e.g. two_proc on more than 2 ranks) is charged the default's time and counted. This happened only for KNN: 1.3 per seed on the Allgather random split.
  - Single-best and threshold rules are fitted on the training part of each split (two_proc excluded, since it's valid only at 2 ranks).
  - Gap to exhaustive = mean regret on held-out configs. Speedup over default = mean over configs of t(default)/t(choice) − 1.
  - Fig. 2a shows time relative to the fastest algorithm (crossovers are easy to see) rather than absolute time.
- 2026-11-29 (Phase 4b, analysis definitions; my choices, change them if you disagree):
  - Pairs = multi-node configs (2 and 4 nodes) measured on both transports. 1-node configs are left out of every Part B comparison: they are intra-node, so they'd be the same on both transports.
  - Times on IPoIB = median of all 5 repeats. Decidability and noise are also reported on repeats 1–3, to match IB.
  - Transport split: the target transport's 30% test sets are the same as Phase 4a's random split. For IPoIB the splits match exactly, so "RF trained on IPoIB" equals the Phase 4a IPoIB RF. The transferred RF trains on all 168 multi-node source configs per collective.
  - Learning curve: nested random subsets of the 70% training part; fractions are of all 168 target configs per collective.
  - Mean regret is kept as the headline (PML-MPI's metric). Because the IPoIB 4n x 16 stall dominates the Alltoall means, the median, the share of configs more than 10% slow, and the mean without 4n x 16 are always reported alongside it.
- 2026-11-28 (your request): the remaining jobs run as a **PBS dependency chain** (`#PBS -W depend=afterany:...` inside the job file), ending with a catch-up job, so the sweep finishes without the laptop.

## Open questions / risks
- **Jobs being deleted from the shared account** (matters again for any re-runs). Twice overnight, every running or queued `student4_*` job of ours was stopped or removed at once (see Phase 3 above). The `qdel` wrapper only checks the `student4_` prefix, which every user of the shared account has. Asking the other student4 users to check a job's script before deleting it would help, for example with `qstat -f <id> | grep -i job_name`, matched against `~/.pbs_route/audit.log`. Resume limits the loss to the launch in progress, but a removed queued job waits until someone resubmits it.
- **compute07 unusable**, so at most 7 nodes, and the 8-node node-split run can't happen as planned (fallback: train 1–2 / test 4). Checked again 2026-11-28 00:15 and 00:30: compute07 is still listed "free" but doesn't run jobs; compute03/04/05 each hold a 16-core student2 job; only compute00/01/02/06 are free. So 8 nodes aren't available, and even 6 (train 1/2/4, test 6) isn't right now. Re-check at each job boundary.
- **Node contention:** 4-node jobs need four of 01/02/03/04/06 free at once. If they aren't, compute00 is the agreed fallback (see Decisions).
- Resolved: 4-node times were measured (factor 2.0–2.9 at PPN 16); the TCP many-to-many case was worse, as feared, and was handled with `-i 10` for S6b.
- Resolved (Phase 4b): **IPoIB noise** is 4–6x IB's on equal repeats, and only 57–68% of IPoIB configs are decidable on 3 repeats (vs 87–90% for IB on the same configs). The Part B "beyond noise" counts take this into account.
- PCIe version/lanes can't be read without root.
- Clocks are unsynchronised: compute01 ran about 12 min behind the master today. CSV timestamps come from the first node of each job and are approximate.
- ssh sessions to the master that stay open for more than about 10 minutes get reset. Keep remote commands short and poll instead.
