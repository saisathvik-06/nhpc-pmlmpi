# Background notes for the video

Plain-words explanations of everything the video mentions, so you know what
you're saying and can answer follow-ups. Numbers are from `data/` (sources in
`RECORDING_GUIDE.md`, "Where every number comes from", and in `STATUS.md`).

---

## 1. The project in five lines

1. MPI collectives like Allgather and Alltoall can run with several algorithms.
   The fastest one depends on message size, number of nodes, processes per node
   (PPN) and hardware.
2. PML-MPI (Han et al., IPDPSW 2024) trains a random forest once, on 18 clusters,
   with hardware features (CPU, cache, memory, **InfiniBand link speed and width**),
   and ships it with MVAPICH2 to pick the algorithm on a new cluster.
3. Their data, code and model aren't public, so we **reproduced the per-cluster
   pipeline** on our one cluster with Open MPI 2.1.1: exhaustive sweep, feature
   script, four models, accuracy splits, baselines, and a **measured** test of
   Open MPI running our tuned tables.
4. **Extension:** on the same card we switched only the transport (InfiniBand
   verbs vs. TCP over IPoIB). Every PML-MPI feature stays identical, but the best
   algorithm changes in 47.9% of cases. So link speed and width are not enough.
5. Measured: our table makes Open MPI's Alltoall 13.3% (IB) / 40.6% (IPoIB) faster
   than its default, within 0.5% of the exhaustive table on IB. Allgather gains
   are small (1.0% / 2.0%).

---

## 2. MPI and collectives

- **MPI**: the standard library for programs that run as many processes on many
  machines and exchange messages. Each process has a number, its **rank**.
- **Collective**: an operation that all processes call together.
- **Allgather**: every process has one block; at the end, every process has
  everybody's blocks (like everyone sharing their notes with everyone).
- **Alltoall**: every process has a *different* block for each other process
  (like a postman sorting: block j of process i goes to process j). It moves
  the most data of the common collectives.
- **Message size** (what OSU calls "size"): the bytes in one block, i.e. sent from
  one process to one other process. 1 B to 1 MiB in powers of two = 21 sizes.
- **Layout**: nodes × processes per node, e.g. 2 × 8 = 16 processes.
- **PPN**: processes per node. We used 2, 4, 8, 16 (nodes have 20 cores).

## 3. The algorithms (Open MPI 2.1.1 names)

With p processes:

**Alltoall**
- **Linear (basic linear)**: post all p−1 receives and all p−1 sends at once, then
  wait. One round, many messages in flight.
- **Linear sync**: the same idea and the same send/receive order, but with a
  limit on how many requests are in flight. In our runs the limit is 0, which
  means "no limit".
- **Pairwise**: p−1 rounds; in round k, exchange with the process k steps away.
  Few messages at a time, good for large messages.
- **Modified Bruck**: about log₂(p) rounds; data is packed and forwarded in
  steps. Few rounds, so good for small messages and many processes, but it
  copies data around.
- **Two-proc**: special case for exactly 2 processes.

**Allgather**
- **Recursive doubling**: log₂(p) rounds; partners exchange everything they have,
  so the data doubles each round. Needs p to be a power of two.
- **Bruck**: log₂(p) rounds, works for any p.
- **Ring**: p−1 rounds; each process passes a block to its right neighbour.
  Good for large messages (bandwidth).
- **Neighbor exchange**: p/2 rounds, exchanging with alternate neighbours. Needs even p.
- **Linear**: gather everything to one process, then broadcast it.
- **Two-proc**: exactly 2 processes.

**Why can linear sync beat modified Bruck for small messages on InfiniBand?**
We measured it but didn't profile it. A likely reason: modified Bruck needs
log₂(16) = 4 dependent rounds with packing and copying, while linear sync sends
all 15 small messages in one round, and InfiniBand handles many small messages
in flight very well. **Why linear sync and not plain linear?** In the Open MPI
2.1.1 source (`coll_base_alltoall.c`, functions at lines 331 and 555) both use
the same staggered order (receive from rank+1, rank+2, ...; send to rank−1,
rank−2, ...). Basic linear creates and frees "persistent" requests in every call;
linear sync posts plain non-blocking sends and receives. That overhead is one
plausible reason; we haven't proven it.

## 4. Open MPI's choices: default, forced, rules file

- **coll/tuned**: the Open MPI component that holds these algorithms and decides
  which one to run.
- **Default (fixed rule)**: built-in thresholds, verified line by line in
  `coll_tuned_decision_fixed.c` of the cluster's own Open MPI 2.1.1 source
  (`data/ompi_default_rules.txt`):
  - Alltoall: 2 processes → two-proc; block < 200 B **and** more than 12
    processes → modified Bruck; block < 3000 B → linear; otherwise pairwise.
  - Allgather: 2 processes → two-proc; total data (block × processes) < 50,000 B
    → recursive doubling (Bruck if p is not a power of two); otherwise neighbor
    exchange (ring if p is odd).
  - **It never picks linear sync**, yet linear sync was the fastest Alltoall in
    112 of 252 IB configurations. That's most of the Alltoall headroom.
- **MCA parameters**: Open MPI's run-time settings, given as
  `--mca name value` to `mpirun`.
- **Forcing an algorithm**: `--mca coll_tuned_use_dynamic_rules 1 --mca
  coll_tuned_alltoall_algorithm 4` (4 = linear sync). That's how the sweep timed
  every algorithm.
- **Dynamic rules file**: a text file that says "for this collective and this
  number of processes, from size X use algorithm N". Passed with
  `--mca coll_tuned_dynamic_rules_filename file`. Things we verified in the source
  (`data/ompi_dynamic_rules.txt`):
  - the size it matches on is **block size × number of processes**, not the
    block size;
  - **the first rule must be at size 0, or Open MPI ignores the whole file
    without any message** and silently uses its default;
  - our library is a non-debug build, so verbose output shows nothing; every
    check had to be done by timing. Proof job 35580: a rules file runs within
    0.98–1.05× of the forced algorithm it names; a broken file gives the
    default's times.
- **Rules lookup cost**: reading the rules adds a median of about 0.02–0.03 µs
  per call. That's only visible for tiny 1-node calls (about 3% of a 0.6 µs call).

## 5. The network: InfiniBand, verbs, IPoIB

- **InfiniBand (IB)**: the fast network between HPC nodes.
- **HCA**: the network card. Ours: Mellanox **Connect-IB** (`mlx5_0`).
- **4X QDR, 40 Gb/s**: 4 lanes ("link width" 4X) × 10 Gb/s per lane ("link
  speed", QDR) = 40 Gb/s. These two are PML-MPI's network features.
- **Verbs / RDMA**: the native way to use IB. The card moves data directly
  between the two programs' memory without the operating system in the way
  (kernel bypass, zero copy). In Open MPI this is the **openib BTL**.
- **IPoIB**: "IP over InfiniBand". The same card pretends to be a normal network
  interface (`ib0`), so ordinary TCP/IP runs on it. Every message goes through
  the kernel's TCP stack: system calls, copies, interrupts. In Open MPI this is
  the **tcp BTL** restricted to `ib0`.
- **BTL**: Open MPI's "byte transfer layer", the plug-in that actually moves
  bytes. `vader` = shared memory inside one node, `self` = a process to itself.
- **Measured difference** (osu_latency / osu_bw, 1 process per node):
  1 B latency 1.40 µs (IB) vs 13.96 µs (IPoIB), about 10×; 4 MiB bandwidth
  3968 vs 1185 MB/s. Same card, same link speed and width.
- **Eager vs rendezvous**: small messages are sent at once (eager); large ones
  first ask the receiver ("rendezvous"). Limits here: 12 KiB for openib,
  64 KiB for tcp. Another hidden difference that link speed doesn't describe.
- **TCP incast**: many senders hit one receiver at the same moment; its buffers
  overflow, packets drop, and TCP waits for its retransmission timeout (minimum
  about 200 ms on Linux) before resending. At 4 nodes × 16 = 64 processes over
  IPoIB, linear and linear sync took 211–535 ms per call. Modified Bruck took
  0.34–1.4 ms, because only a few messages are in flight at once. Native IB has
  no such stall.

## 6. The cluster and PBS

- 8 compute nodes (compute00–07), each 2 × Xeon E5-2630 v4 (20 cores),
  125.6 GiB memory, one Connect-IB card. compute07 never starts jobs.
  compute00/05 have hyperthreading on (40 "CPUs"); we bind one process per
  physical core, so it doesn't matter for timing, but `lscpu` reports 40 threads.
- **PBS**: the job scheduler. You write a job file, `qsub` puts it in the
  queue, PBS runs it on compute nodes when they're free. `qstat` shows the
  queue, `qdel` deletes a job.
- `#PBS -l select=...:host=compute04` pins a node; `place=excl` means nobody else
  can use the node during our job; `walltime` is the time limit.
- **Exit lag**: after a job ends, PBS keeps it (state E) and its nodes for about
  3 minutes. That's why the demo needs a 4-minute gap between runs.
- **The site's qsub wrapper**: we log in as the shared account `student4`; the
  wrapper copies the job file and submits it as user `student3`. It takes **no
  command-line options**, only the file, but it keeps the `#PBS` lines inside the
  file. So job dependencies (`#PBS -W depend=afterany:<id>`) go inside the file.
  Its `qdel` lets any student4 user delete any student4 job.
- **Login node rule**: nothing heavy runs on the master; every benchmark runs
  inside a PBS job.

## 7. OSU Micro-Benchmarks (OMB)

- The standard MPI benchmark suite (version 7.5.3, the same tool PML-MPI used).
  `osu_alltoall` / `osu_allgather` time one collective at each size.
- For each size up to 8 KiB: 100 warm-up calls, then 1000 timed calls (above
  8 KiB: 10 warm-up, 100 timed).
  It prints the **average time per call** (avg_us), and with `-f` also min, max
  and iterations.
- One `mpirun` "launch" covers all 21 sizes for one algorithm and layout.

## 8. The experiment

- **Exhaustive sweep (Phase 3)**: every valid algorithm plus the default; IB on
  1, 2, 4 nodes; IPoIB on 2 and 4 nodes (1-node runs use shared memory, so they're
  the same on both transports); PPN 2/4/8/16; 21 sizes; repeats IB 3, IPoIB 5
  (IPoIB is noisier); **shuffled order** so a slow moment hits all algorithms
  equally. **842 launches, all OK, 17,682 rows, 4.21 hours.**
- **Resumable**: after every launch a line goes into a **ledger** file; a
  resubmitted job skips every launch already marked OK. Rows are written only
  after a launch finishes, so a killed job leaves nothing half-written.
- **Feature script**: reads PML-MPI's hardware features with normal Linux
  commands (`lscpu`, `/proc/meminfo`, `ibstat`, a STREAM-style memory bandwidth
  test). All static features were identical under IB and IPoIB on every host.
  PCIe lanes and version can't be read without root (`lspci` says access denied).
  Memory bandwidth differs about 29% between hosts, but under 0.3% between
  transports on one host.

## 9. Metrics

- **Configuration**: one (transport, collective, nodes, PPN, size).
- **Time** of an algorithm in a configuration: median over repeats of avg_us.
- **Oracle / exhaustive best**: the fastest forced algorithm. That's the label
  the model learns, and PML-MPI's "exhaustive tuning" baseline.
- **Accuracy**: how often the model picks exactly the oracle.
- **Regret**: t(choice) / t(oracle) − 1, how much slower your choice is than
  the best. Mean regret = PML-MPI's "gap to exhaustive tuning".
- **Speedup over default**: t(default) / t(choice) − 1, averaged over
  configurations (like PML-MPI). We also report the geometric mean.
- **Noise / decidable**: a configuration is **decidable** if every repeat of the
  best algorithm beats every repeat of the second best. IB: 80.6% (Allgather) and
  77.0% (Alltoall) are decidable. Mistakes on undecidable ones barely cost anything.

## 10. Machine learning

- **Features** (on one cluster the hardware is constant): log₂(size), nodes,
  PPN, number of processes. **Label**: the oracle algorithm.
- **Random forest (RF)**: many decision trees, each trained on a random part of
  the data; they vote. Robust, needs little tuning. PML-MPI's winner, ours too.
- **Gradient boosting (GB)**: trees added one after another, each fixing the
  previous ones' mistakes.
- **KNN**: copy the label of the nearest known configurations.
- **SVM**: finds boundaries that separate the classes with the widest margin.
- **Grid search + cross-validation**: try several settings, score each on parts
  of the training data held back in turn, keep the best.
- **AUC (one-vs-rest)**: a score of how well the model ranks the right class
  above the others (1.0 is perfect, 0.5 is guessing). Used, as PML-MPI did,
  because some algorithms are rarely the best (class imbalance), where plain
  accuracy misleads. Our RF: 0.961 / 0.977.
- **Held-out**: scored on configurations the model never saw. Random 70/30
  split, repeated with 10 seeds.
- **Out-of-fold (10-fold)**: split into 10 parts; predict each part with a model
  trained on the other 9. So every configuration gets a prediction from a model
  that never saw it. Those predictions are our rules table (a).
- **Node split**: train on 1–2 nodes, test on 4 nodes (can it extrapolate?).
- **Transport split**: train on IB, test on IPoIB (and back).
- **Learning curve**: how many IPoIB samples an IPoIB-trained model needs to beat
  the IB-trained one. 17 configurations (10%) were enough for Allgather, 8 for
  Alltoall.
- **Pooled RF with network features**: one model on both transports, with the
  measured latency and bandwidth as two extra inputs. It comes within about
  1 point of regret of the transport-specific models. With only two transports
  these act like a "which transport" flag, so this shows that *some* network
  feature beyond link speed helps, not that these two are the right ones.

## 11. The measured validation (final-day task A)

- Three tables turned into Open MPI rules files, one file per layout:
  **(a)** RF out-of-fold choices, **(b)** RF trained on 1–2 nodes only (4-node
  layouts), **(c)** exhaustive best (upper bound).
- Fresh runs, default and tables in the same jobs, on clean nodes: jobs 35597 +
  35613, **504 launches, all OK**. Layouts: IB 1–2 nodes × PPN 2–16 and 4 × 2–8;
  IPoIB 2 × 2–16 and 4 × 2–8. **4 × 16 was not measured**: four clean nodes were
  never free at the same time.
- Mean measured speedup of (a) over the default: IB Allgather +1.04%, IB
  Alltoall +13.28%, IPoIB Allgather +1.96%, IPoIB Alltoall +40.58%. The
  exhaustive table (c): +2.08 / +13.67 / +3.41 / +45.41%. Gap of (a) to (c) on IB: 1.23% / 0.48%.
- **Where we lose** (be ready to say this):
  - 7 of 36 RF layout means are slower than the default, by at most 3.4%, 5 of
    them on one node (mostly IB Allgather), where the table mostly runs the
    default's own algorithm and only adds the rules lookup cost, plus a few misses.
  - IPoIB Alltoall 2 × 16 at 64 KiB: 8.4× slower (RF) and 7.7× (exhaustive): a
    **host effect** (see below).
  - IPoIB Alltoall 4 × 8 at 256 KiB: 7.6× slower: the RF wrongly predicted
    linear. The sweep already showed linear 8.6× slower there.
- **Host effect / node-pair finding**: at 2 × 16, 64 KiB over IPoIB, linear and
  linear sync were the *fastest* on compute01+02 in the sweep (7323 and 7375 µs
  vs the default's 9814 µs) but 6.9× and 13.6× *slower* than the default on
  compute04+05. Same CPU model, card, link and `ib0` settings. Another case where
  hardware features don't capture network behaviour.

## 12. The answers to the three questions

- **Q1 reproduction**: RF accuracy 81.4 / 83.8% (PML-MPI 88.8 / 89.9%); mean
  regret 2.0 / 1.3% (PML-MPI's gap 0.6–5.8%); GB about the same, KNN and SVM
  lower (same ranking as PML-MPI). Measured speedups above.
- **Q2 is link speed enough? No.** Best algorithm changes in 47.9% of 336 IB/IPoIB
  pairs (31.0% beyond noise); keeping IB's choice on IPoIB is over 10% slower in
  31.5% of pairs, up to 825× (4 × 16 Alltoall, 128 B: TCP incast). The IB-trained
  RF on IPoIB Allgather has regret 12.4%, worse than Open MPI's default (5.5%)
  and a one-threshold rule (4.2%).
- **Q3 is ML needed?** For Allgather, barely: one size threshold has regret 4.4%
  vs RF 2.0% on IB. For Alltoall, yes: threshold 9.7% vs RF 1.3% on IB.

## 13. The challenges, in detail

- **Shared cluster, busy and broken nodes**: other students' jobs come and go;
  compute07 never runs jobs. We pin hosts, take them exclusively, record
  hostnames in every CSV row, and use the same hosts for both transports.
- **Jobs stopped or removed**: twice on the night of Nov 28, all our running and
  queued jobs were stopped or removed at once; the cause wasn't proven, and the
  shared account's `qdel` can delete anyone's student4 job. Fix: the resumable
  sweep (ledger) and a catch-up job that reruns only missing launches. Later a
  dependency chain also vanished, so we stopped using chains for the validation.
- **Stray processes**: 19 orphaned `pmi_proxy` processes (the per-node helper of
  Intel MPI's launcher), each at about 99% CPU, 7 on compute01, 6 on compute02, 6 on
  compute03. 16-PPN runs on compute01+02 were 15.6× slower than in the sweep.
  We found them with a load/process snapshot at the start of every job
  (`### HOSTDIAG`), then a read-only probe (job 35608) showed they were Intel MPI,
  started Dec 2 (one on Nov 2) from `/home/student3`, not from our runs (we only
  launch Open MPI 2.1.1 from our project folder). So we did **not** touch them,
  avoided those nodes, and added a **clean-node check** (`clean_gate`) that
  refuses to benchmark if any node has strays. The demo uses the same check.
- **qsub wrapper ignores options**: dependencies written as `#PBS` lines inside
  the job file (tested with jobs 33177–33179).
- **TCP stalls at 4 × 16 over IPoIB**: recognised as TCP incast; that one block
  (Alltoall, IPoIB, 4 × 16) used 10 timed iterations instead of 1000, a stated
  deviation.
- **Silent behaviour of Open MPI**: verbose output prints nothing in this build,
  so we read the source for the default rule and the rules-file format, and
  proved by timing that forced algorithms and rules files really run.
- **Open MPI start-up bug** (not in the speech): openib sometimes failed to open
  the card ("invalid comp_mask") because Open MPI left a field uninitialised. A
  tiny preloaded library (`cluster/initfix/`) zero-fills memory during
  `MPI_Init` only: failures went from 9 of 15 launches at 32 processes to 0, and
  timings didn't change.

## 14. The live demo

- `.\demo\run_demo.ps1` (in VS Code's PowerShell) → `ssh nhpc` → checks which of
  compute04/05/06 are free → submits a 2-node, 2-minute PBS job → the job runs
  the clean check, then IB Alltoall on 2 nodes × 8 processes, 1 B–8 KiB, 3 times
  with the default and 3 times with `cluster/rules/oof/ib_n2_p8.rules`,
  interleaved → the laptop copies the log and prints the table.
- Test run: job 35999, compute05 + compute06, 13 seconds end to end, 1.32–1.62×
  faster at 1–128 B, matching the validation run to within 0.03×.
- Fallback: `py demo\show_saved.py` prints the same table from the saved
  validation data (job 35597, compute04 + compute05).
- It's **one configuration**, chosen because validation showed a clear, stable
  win. At 16 KiB the same table is slower (0.85×), and the output says so.

## 15. AI use

- Claude Code (Opus 5.5) wrote the code and draft text and ran cluster jobs on
  request; every prompt is in `PROMPTS.md`. You chose the questions, the design
  (the transport test), the decisions (repeats, node choices, cut-offs), and
  checked the results. `paper/check_numbers.py` checks every number in the paper
  against `data/`.
