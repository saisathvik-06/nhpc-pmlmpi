# CLAUDE.md: NHPC project, reproducing and extending PML-MPI

Claude Code reads this file at the start of every session. Keep `STATUS.md` updated (see Rules), so a new session can carry on where the last one stopped.

---

## 1. Who I am and what this project is

- Sai Sathvik, 3rd-year CSE, IIIT Bangalore (roll BT2024209). NHPC course, Prof. Karthik. The project is about 50% of the grade.
- **Final deliverables (due in about one week):** a report of at most 2 pages in IEEE two-column style, a class presentation (explained as if to a 10th-standard student), documented code, and the prompts used to generate it.
- **Base paper:** M. Han et al., "PML-MPI: A Pre-Trained ML Framework for Efficient Collective Algorithm Selection in MPI", IPDPSW (iWAPT) 2024, DOI 10.1109/IPDPSW63119.2024.00140. PDF in `refs/pml-mpi.pdf`.
- **Model of the expected format and level:** C. Choudhary, "Emulating a CXL Shared-Memory KV Cache over One-Sided RDMA for Disaggregated LLM Inference", HiPC SRS 2026 (`refs/hipc-model-paper.pdf`). It's a former student's course project built on a different base paper (TraCT), on **this same cluster**. Copy its *shape*, not its topic: what the base paper does, what we couldn't get, what we did instead, a few sharp questions each answered with a measurement, several options compared in one table and one multi-panel figure, limitations stated up front, numbered future work, and an AI-use acknowledgment.
- **Grading points:** presentation; code (AI-generated is allowed, prompts must be shared); code documentation; how the paper could be extended; extra innovation or results on our cluster. Reproduction and new ideas both earn extra weight.
- **My level:** strong in algorithms and theory, basic coding, weak in applied ML. I know the NHPC theory (collective algorithms, eager/rendezvous, RDMA, IB transports, IPoIB, PBS) and I've read PML-MPI fully. Don't re-teach those; explain anything new briefly.

## 2. How we work

- **Claude Code runs on my laptop. It reaches the cluster with `ssh nhpc` and `rsync`/`scp`**, using a key-based alias I set up myself. Never ask for or type my password.
- Remote project directory: `/home/student4/BT2024209/pmlmpi` (shared `student4` account; set in Phase 1). Work **only** inside it.
- **Never run heavy work on the master/login node.** Compiling, small `ompi_info` checks and `qsub` are fine there. All benchmarks go through PBS (`qsub`) on compute nodes.
- This site's qsub wrapper writes job output to `~/.pbs_route/output/` (`.out` and `.err`), **not** to the submit folder. Look there for results of every job.
- Analysis (Python, scikit-learn, matplotlib) runs **on my laptop** from CSVs copied back from the cluster. Install Python packages locally as needed.
- The cluster is shared with classmates. Use **up to 4 nodes** by default. Use 6 to 8 only when `pbsnodes`/`qstat` show them free, and only for short jobs (the node-split test).

## 3. Rules

1. **No invented numbers.** Every number in the paper, slides or STATUS must come from a CSV produced on the cluster. If something wasn't measured, say so.
2. **No invented citations.** Use only references verified in this repo (`refs/`) or in PML-MPI's own reference list.
3. **Negative results are results.** "The default was already within 2% of the best" is a finding. Don't tune the analysis to get a nicer story.
4. **Verify before assuming.** MCA parameter names, algorithm numbers, module names and interface names change between versions. Check on the cluster (`ompi_info`, `ip -br addr`, `module avail`) and use what it prints.
5. **Log prompts.** Append every prompt I give that produces code or text to `PROMPTS.md`, with the date and a one-line note of what it produced. The professor asked for the prompts.
6. **Keep `STATUS.md`** current: what's done, what's running (job IDs), what's next, and any decisions taken. Update it at the end of every phase.
7. **Ask before** submitting jobs that use more than 4 nodes or are estimated to run longer than 3 hours, and before deleting anything on the cluster.
8. **Short explanations.** When I need to do something by hand, give me the exact step and what to paste back.
9. **Commit to git** (local repo on my laptop) at the end of each phase, **then push** to the private GitHub backup (`origin`, `saisathvik-06/nhpc-pmlmpi`). Standing instruction from 2026-11-28; no need to ask each time.

## 4. Cluster facts (from earlier checks; re-verify in Phase 1)

- Master node plus 8 compute nodes, `compute00` to `compute07`, under PBS.
- 2 x Xeon E5-2630 v4 per node (20 cores). compute00/05/07 have hyperthreading on (40 ncpus); compute01/02/03/04/06 have it off (20 ncpus). **Prefer 01/02/03/04/06** so every run sees identical hardware, and always record hostnames.
- ~~Mellanox ConnectX-3 (`mlx4_0`), FDR10~~ **Corrected in Phase 1:** Mellanox **Connect-IB (`mlx5_0`)**, 4X **QDR**, 40 Gb/s, on every working node. MemTotal about 125.6 GiB per node.
- MPI modules: **`mpi/openmpi-2.1.1`** (that's the exact module name), `mpich-3.2.1`, `mvapich2-2.0`; Intel MPI 2018 is loaded by `.bashrc`, so `module purge` first. Open MPI 4.0.0rc5 exists on the master only, not on the compute nodes.
- **Phase 1 answered the unknowns.** See `CLUSTER_FACTS.md`, which takes precedence over this section: multi-node works with `mpirun --prefix`, `ib0` is up in connected mode, there's no OSU build for Open MPI 2.1.1, compute nodes have only Python 2.7, and nodes are pinned with `select=...:host=computeNN` plus `place=excl`. compute07 currently doesn't run jobs.

## 5. What PML-MPI did (checked against the full paper)

- **Problem:** choosing the fastest flat algorithm for `MPI_Allgather` and `MPI_Alltoall` (MVAPICH2). The best one depends on message size, nodes, processes per node (PPN) and hardware. Default heuristics are often wrong. Exhaustive offline micro-benchmarking is accurate but costs huge core-hours on every new cluster. ACCLAiM-style online ML still pays training at runtime.
- **Idea:** train once offline on many clusters, adding hardware features; ship the model with the library. On a new cluster, a feature-extraction script (built-in Linux commands like `lscpu`) feeds the model, which writes a JSON tuning table in under a second at build time.
- **Algorithms (MVAPICH):** Allgather: Recursive Doubling, Ring, Bruck, RD-Communication. Alltoall: Bruck, Scatter_Dest, Pairwise, RD, Inplace.
- **Features (14):** MPI: nodes, PPN, message size. Hardware (11): CPU max clock, L3 cache, memory bandwidth, cores, threads, sockets, NUMA nodes, PCIe lanes, PCIe version, HCA link speed, HCA link width. Threads-per-core excluded; HCA name replaced by link speed and width. Top 5 kept by Random Forest Gini importance (the final five aren't listed). Message size dominates; L3 matters for Allgather; interconnect speed and lanes matter for Alltoall.
- **Dataset (Table I):** 18 clusters, about 9,600 samples. Per cluster 1 to 6 nodes, PPN 2 to 10, 21 message sizes (16 for MRI). Results averaged over multiple iterations; network noise acknowledged.
- **Model:** classification of the best algorithm. RF vs GradientBoost vs KNN vs SVM, scikit-learn 1.2.2, hyperparameter tuning, **AUC as the cross-validation metric** (class imbalance). Table II test accuracy: Allgather RF 88.8 / GB 80.5 / KNN 64.1 / SVM 67.3; Alltoall RF 89.9 / GB 78.4 / KNN 61.9 / SVM 60.4.
- **Table III accuracy:** random 70/30 split 88.8 (Allgather) / 89.9 (Alltoall); cluster split 84.4 / 82.7; node split (train small, test large) 79.8 / 86.7.
- **Evaluation:** OSU Micro-Benchmarks (OMB), MVAPICH2 2.3.7. Frontera (Xeon 8280, IB EDR; 1 to 16 nodes, PPN 28/56) and MRI (EPYC 7713, IB HDR; 1 to 8 nodes, PPN 64/128). Bar charts use message sizes 1 B to 32 KB.
  - vs random selection (Frontera 16 nodes x 56 PPN): up to 15.48x / 9.39x (Allgather), 8.32x / 3.73x (Alltoall, large messages).
  - vs MVAPICH2 default: large wins at particular sizes; **MRI averages 6.3% (Allgather) and 2.5% (Alltoall)**; vs random 2.96x / 2.76x.
  - **vs exhaustive offline tuning: slowdown 0.6% / 5.6% (Frontera), 5.1% / 5.8% (MRI), "bounded by 6%".**
  - vs Open MPI 5.1.0a: wins mostly above 4 KB.
  - Node split runtime: Frontera train 1/2/4/8, test 16; MRI train 1/2/4, test 8.
  - Applications: Gromacs +2.90% over default (+19.39% over random); MiniFE +4.43% (+20.66%).
- **Their future work:** more collectives, especially ones with more complex communication hierarchies.
- **No public dataset, code or model** is mentioned, so the 18-cluster training can't be reproduced. That's our "unavailable resource", the same way CXL hardware was for the HiPC paper.

## 6. Our project

### Working title
*Is Link Speed Enough? Reproducing PML-MPI's Collective Algorithm Selection on One InfiniBand Cluster and Testing Its Network Features*

### Part A: Reproduction (scaled down, single cluster)
Do on our cluster what PML-MPI did per cluster, then evaluate as they did:
1. **Exhaustive offline micro-benchmarking** of every Allgather and Alltoall algorithm. This builds our dataset and is also their "exhaustive" baseline (the oracle).
2. **Feature extraction script** that reproduces their 11 hardware features with Linux commands (`lscpu`, `/proc/meminfo`, `ibstat`/`ibv_devinfo`, `lspci`, `numactl -H`). Memory bandwidth can come from a quick STREAM-style run or be marked as not measured.
3. **Model comparison**: RF vs GB vs KNN vs SVM with AUC-based cross-validation, giving our version of Table II.
4. **Accuracy splits**: random 70/30 (repeated over seeds) and node split (train 1 to 2 nodes, test 4; plus train 1 to 4, test 8 if 8 nodes were free). Our version of Table III.
5. **Runtime comparison**, mirroring their Figs. 8 to 10: predicted choice vs library default vs random choice vs exhaustive best, reported as normalized runtime per message size, average speedup over default, and gap to exhaustive (their claim: within 6%).
6. *(Optional, only if ahead of schedule)* Write the predicted tuning table as an Open MPI dynamic rules file and run MiniFE with default vs predicted rules (their Fig. 13).

**Library:** use **Open MPI 2.1.1**. Its algorithms can be forced at runtime with documented flags, and its TCP transport is needed for Part B. MVAPICH2 2.0 would match the paper's algorithm names but has no simple IPoIB path. State the substitution as a limitation.

### Part B: Extension (the main novelty)
**Gap:** PML-MPI describes the network only by the HCA's link speed and width, and in its dataset the network never changes alone (each row is a different cluster with different CPU, cache and node setup). So the paper can't tell whether those two features capture what matters.

**Approach:** keep everything fixed and change only the transport between nodes: native InfiniBand verbs (`openib` BTL, RDMA) vs TCP over IPoIB on the **same** card (`tcp` BTL on `ib0`). The extracted hardware features are identical in both cases (show this with the feature script), but the communication behaviour isn't.

**Questions for the paper (each answered with a measurement):**
- **Q1, Reproduction.** On our cluster, how accurate is the RF, how far is its choice from exhaustive tuning, and how much better is it than the default and random choice? Compare side by side with PML-MPI's numbers.
- **Q2, Is link speed enough?** Between native IB and IPoIB, for what fraction of configurations does the best algorithm change? A model trained on native IB and applied to IPoIB sees identical hardware features: how much time does it lose compared with a model trained on IPoIB data? How many IPoIB samples are needed to close the gap?
- **Q3, Is ML needed here?** Analysis only, from the same data: what fraction of configurations have a best algorithm that beats the second-best by more than run-to-run noise ("decidable")? Accuracy on decidable vs undecidable cases separately. Does a trivial rule (one fixed algorithm, or one message-size threshold) do as well as the RF?

Allreduce and Bcast (their future work) are added **only if** the sweep finishes early; otherwise they go in Future Work.

### Limitations to state in the paper
- Open MPI 2.1.1 `coll/tuned` algorithms stand in for MVAPICH2's; they overlap (Bruck, recursive doubling, ring, pairwise) but aren't identical.
- One cluster: hardware features are constant in our data, so the model effectively learns from nodes, PPN and message size only. Part B measures the penalty that hidden network differences cause; it doesn't validate hardware features in general.
- Up to 4 nodes (8 if free), PPN up to 16, shared cluster, so medians over repeats.
- Inside a node, shared-memory traffic is identical across transports.

## 7. Experiment design

### 7.1 Benchmark tool
Prefer **OSU Micro-Benchmarks** (`osu_allgather`, `osu_alltoall`, plus `osu_latency`/`osu_bw` for transport checks), the same tool the paper used. Download the tarball on my laptop, copy it to the cluster, build it with the Open MPI 2.1.1 `mpicc`. If the newest release doesn't build with the cluster's old GCC, try an older release. Fallback only if OMB fails: a small `bench_coll.c` doing OSU-style timing (warm-up, timed loop, max over ranks, average per iteration).

One `mpirun` launch covers **all message sizes** for one (transport, collective, algorithm, nodes, PPN, repeat), which keeps the number of launches small.

### 7.2 Forcing algorithms (Open MPI 2.1.1; confirm with `ompi_info --param coll tuned --level 9`)
```
--mca coll_tuned_use_dynamic_rules 1 --mca coll_tuned_<coll>_algorithm <N>
```
Expected values: allgather 1 linear, 2 bruck, 3 recursive_doubling, 4 ring, 5 neighbor, 6 two_proc; alltoall 1 linear, 2 pairwise, 3 modified_bruck, 4 linear_sync, 5 two_proc. Use the list `ompi_info` prints. No flags = library default (the "default" baseline). Skip `two_proc` unless there are exactly 2 processes. Keep process counts powers of two so recursive doubling is valid. Once per algorithm, confirm the forced algorithm really runs (`--mca coll_base_verbose` or a timing difference).

### 7.3 Transports (confirm component and interface names in Phase 1)
```
IB    : --mca pml ob1 --mca btl openib,vader,self
IPoIB : --mca pml ob1 --mca btl tcp,vader,self --mca btl_tcp_if_include ib0
```
Prove they differ: run `osu_latency` and `osu_bw` between two nodes on each transport. The table of latency and bandwidth goes in the paper.

### 7.4 Grid (shrink after the pilot if needed)
- Collectives: Allgather, Alltoall.
- Nodes: 1, 2, 4 (8 for one node-split run if free). PPN: 2, 4, 8, 16. Same PPN on every node, `--map-by ppr:<PPN>:node --bind-to core`.
- Message sizes: 1 B to 1 MiB in powers of two (21 sizes, like Table I). The paper's runtime figures use 1 B to 32 KB, so report those too.
- Algorithms: all valid forced ones plus default.
- Repeats: 3 separate launches per configuration, spread over the job in **shuffled order** so slow periods hit all algorithms equally.
- Transports: IB first (Part A), then IPoIB (Part B).
- Node 1 runs are intra-node only, so they're the same on both transports: run them once.

Run a **pilot** first (2 nodes, PPN 4, Allgather, IB) and time it. Extrapolate the full sweep. If it's over budget, cut in this order: repeats 3 to 2, PPN 16, sizes above 256 KB, then 8 nodes.

### 7.5 CSV schema (one row per message size per launch)
```
timestamp,job_id,hosts,transport,collective,algorithm_id,algorithm_name,
nodes,ppn,nprocs,msg_bytes,avg_us,min_us,max_us,iters,repeat_id
```
Keep raw OMB output files too.

### 7.6 Metrics
- Time of (config, algorithm) = median over repeats of `avg_us`.
- **Oracle** = fastest algorithm for a config (config = transport, collective, nodes, PPN, size).
- **Regret** of a choice = `t(choice)/t(oracle) - 1`. Report median and mean over configs. **Gap to exhaustive** in the paper's sense = mean regret of the model's choice.
- **Speedup over default** = `t(default)/t(choice) - 1`, averaged the way the paper does (per message size, then averaged).
- **Noise** = spread of repeats; a config is **decidable** if best and second-best differ by more than that spread.
- **Accuracy** = fraction of configs where predicted = oracle.

### 7.7 ML (laptop, scikit-learn)
- Features: log2(message size), nodes, PPN (+ nprocs). Label: oracle algorithm. One model per collective and transport.
- Models: RF, GradientBoosting, KNN, SVM. Small hyperparameter grid with `roc_auc_ovr` cross-validation, as the paper did. Fixed seeds.
- Baselines in every table: default, random, single best algorithm overall, simple size-threshold rule, oracle.
- Splits: random 70/30 (10 seeds, mean and spread); node split; **transport split** (train IB, test IPoIB, and the reverse); learning curve of IPoIB-trained models with 5/10/20/40/70% of IPoIB data vs the transferred IB model.
- Also report RF feature importance (only meaningful for the MPI features here, and say so).

### 7.8 Paper artefacts
- **Table I:** rows = default, random, single-best, threshold rule, RF (random split), RF (node split), RF (IB to IPoIB), oracle. Columns = accuracy and mean regret for Allgather and Alltoall, with PML-MPI's numbers in a row or column for comparison where they exist.
- **Fig. 1:** pipeline diagram (feature script + OMB sweep, then dataset, then RF, then tuning table), with the two transports drawn on the same InfiniBand card.
- **Fig. 2 (four panels):** (a) time vs size per algorithm at 4 nodes x 16 PPN, IB, showing crossovers; (b) normalized runtime of RF vs default per message size (like their Fig. 9); (c) best algorithm per config, IB vs IPoIB (where it changes); (d) regret of transferred vs local model, or the learning curve.
- Small transport table: `osu_latency` and `osu_bw` for IB vs IPoIB.

## 8. One-week schedule

| Day | Work |
|---|---|
| 1 | Phase 0 setup, Phase 1 probe, Phase 2 build OMB + smoke test + pilot |
| 2 | Phase 3 IB sweep (overnight if needed); write the feature script |
| 3 | Phase 3 IPoIB sweep; grab 8 nodes for the node-split run if free; Phase 4 reproduction analysis |
| 4 | Phase 4 extension analysis; Allreduce/Bcast only if well ahead |
| 5 | Phase 5 paper draft |
| 6 | Phase 6 review, Phase 7 slides |
| 7 | Buffer: fixes, re-runs, README |

## 9. References (verified; take exact entries from PML-MPI's reference list)
1. PML-MPI (base paper, above).
2. S. Hunold, A. Bhatele, G. Bosilca, P. Knees, "Predicting MPI collective communication performance using machine learning," IEEE CLUSTER 2020 (PML-MPI ref [4]).
3. M. Wilkins et al., "ACCLAiM: Advancing the practicality of MPI collective communication autotuning using machine learning," IEEE CLUSTER 2022 (PML-MPI ref [11]).
4. R. Thakur, R. Rabenseifner, W. Gropp, "Optimization of collective communication operations in MPICH," IJHPCA 2005 (PML-MPI ref [13]).
5. OSU Micro-Benchmarks (PML-MPI ref [22]).
6. Open MPI documentation on the `tuned` collective component (forced algorithms, dynamic rules).
7. Optional: S. Hunold and S. Steiner, "OMPICollTune," PMBS 2022 (PML-MPI ref [16]).
