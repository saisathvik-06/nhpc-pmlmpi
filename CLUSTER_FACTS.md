# Cluster facts (verified in Phase 1, 2026-11-27)

Everything here was checked on the cluster on 2026-11-27, either on the master (small read-only commands) or inside PBS jobs on compute nodes. Raw job outputs are in `cluster/probe/*.out`. Where this file disagrees with CLAUDE.md Section 4, **this file wins**.

## 1. Access, accounts and the qsub wrapper

| Item | Finding |
|---|---|
| Login | `ssh nhpc` goes to `master.local` (172.16.201.12) as **`student4`**. This is a **shared account**: about 30 classmates have `BT20xxxxx/` folders in the same home. |
| Project dir | **`/home/student4/BT2024209/pmlmpi`** (created; my older course files in `~/BT2024209/` left untouched). |
| Direct ssh to compute nodes | **Not allowed** for student4 (`Permission denied (publickey…)`). Everything on compute nodes goes through `qsub`. |
| qsub | `~/bin/qsub` is a wrapper. It copies the script to `~/.pbs_route/scripts/<tag>.sh` and submits it with the real PBS `qsub` **as user `student3`** (via `ssh student3@localhost`). `<tag>` = `student4_YYYYMMDD_HHMMSS_<ns>`. |
| Job output | `~/.pbs_route/output/<tag>.out` and `.err`. The job id goes to stdout and the output path to stderr, so `qsub x.pbs 2>&1` gives both. |
| Wrapper quirks | Strips `#PBS -N/-o/-e`. Collects every `#PBS` line from anywhere in the file. Runs the body under `/bin/sh`. `PBS_O_WORKDIR` = `~/.pbs_route/scripts`. |
| **Consequence for writing results** | The job runs as **student3**. It can read our files (they're `o+rx`) but can only *write* where "others" have write permission. Results must either go to stdout (the `.out` file) or into a results folder made `o+rwx`. |
| qstat / qdel | `qstat` with no args shows only `student4_*` jobs (they're owned by student3). `/opt/pbs/bin/qstat -a` shows the whole queue. `qdel <id>` checks the tag belongs to student4, then force-deletes. |
| PBS | PBS Pro **14.0.1**, one queue `workq`, no resource limits shown, no job history (`qstat -x` disabled). |
| Job exit lag | Finished jobs stay in state **E** for a few minutes (2 to 3 min observed), and **keep their cores** until then. So run a sweep as a few long jobs with many `mpirun`s inside, not hundreds of small jobs. |
| Disk | `/home` (NFS from master, 14 TB) is **99% full, ~210 GB free**. `/opt/apps` has 2.4 GB free. Our CSVs are tiny, but don't keep big core files or tarballs around. |

## 2. Nodes

| Node | CPUs (PBS ncpus) | HT | HCA | ib0 (IPoIB) | Usable |
|---|---|---|---|---|---|
| compute00 | 40 | on | mlx5_0, 4X QDR | 10.1.2.10 | yes |
| compute01 | 20 | off | mlx5_0, 4X QDR | 10.1.2.11 | yes, tested multi-node |
| compute02 | 20 | off | mlx5_0, 4X QDR | 10.1.2.12 | yes, tested multi-node |
| compute03 | 20 | off | mlx5_0, 4X QDR | 10.1.2.13 | yes |
| compute04 | 20 | off | mlx5_0, 4X QDR | 10.1.2.14 | yes |
| compute05 | 40 | on | mlx5_0, 4X QDR | 10.1.2.15 | yes |
| compute06 | 20 | off | mlx5_0, 4X QDR | 10.1.2.16 | yes, tested `place=excl` |
| compute07 | 40 | on | ? | ? | **no**: 2 test jobs (32682, 32686) were placed there, went straight to state E without starting, and wrote no output |

Common to all 7 surveyed nodes (job outputs in `cluster/probe/hw_survey_all.out`):
- **CPU:** 2 x Intel Xeon E5-2630 v4 @ 2.20 GHz (max 3.1 GHz), 10 cores per socket, 2 NUMA nodes, L3 25600K per socket, L2 256K, L1d 32K.
- **Memory:** MemTotal 131,744,472 kB (about 125.6 GiB).
- **OS:** CentOS 7.4 kernel 3.10.0-693.el7, gcc 4.8.5.
- **HCA: Mellanox Connect-IB (MT27600, `mlx5_0`, vendor part 4113), firmware 10.10.5020, one port, `rate = 40 Gb/sec (4X QDR)`, active width 4X, active speed 10.0 Gbps per lane, active MTU 4096.**
  CLAUDE.md said ConnectX-3 / `mlx4_0` / FDR10. That's wrong for this cluster: it's Connect-IB at QDR rate (the HiPC paper's "QDR" agrees).
- **IPoIB:** `ib0` is up on every node, **connected mode, MTU 65520**, subnet 10.1.2.0/24, hostnames `compute0X-ib`. `eth0` is on 10.1.1.0/24.
- `ulimit -l` = unlimited inside jobs (good for RDMA registration).
- **Not available on compute nodes:** `numactl`, `python3` (only Python 2.7.5), `ip -br` (old iproute; use `ip -o -4 addr`).
- **PCIe link speed/width cannot be read** as a normal user: `lspci -vv` says `Capabilities: <access denied>`, and this kernel has no `current_link_speed`/`current_link_width` in sysfs. These two PML-MPI features will be "not measured" unless taken from a vendor datasheet we can cite.
- **Node clocks are not synchronised.** Jobs submitted within 2 seconds of each other printed times from 00:13 (compute00) to 00:58 (compute02). This doesn't affect MPI timing (each rank uses its own clock for durations), but CSV `timestamp`s should come from one node (the first node of the job) and be treated as approximate.

**Sharing:** PBS hands out nodes by core. During the probe, another user's 16-core, 3-hour jobs were running on compute03/04/05. Benchmarks must use `place=excl` so nobody else lands on our nodes mid-run.

## 3. MPI libraries

| Library | Where | On compute nodes? | Notes |
|---|---|---|---|
| **Open MPI 2.1.1** | module **`mpi/openmpi-2.1.1`** → `/opt/apps/mpi/openmpi-2.1.1` | **yes** (NFS) | Built Feb 2021, gcc 9.3.1. The planned library. |
| Open MPI 1.10.0 | module `openmpi-1.10.0` | yes | older |
| **Open MPI 4.0.0rc5** | `/usr/mpi/gcc/openmpi-4.0.0rc5` (MLNX_OFED 4.5 rpm, UCX 1.5.0, `pml ucx`, **no `openib` BTL**) | **no, master only** | Comes with prebuilt OSU 5.3.2 and IMB, but they can't run on compute nodes. |
| MPICH 3.2.1, 1.2.5.2 | modules | yes | |
| MVAPICH2 2.0 | module `mvapich2-2.0` | yes | |
| Intel MPI 2018 (+2013, oneAPI 2021.2) | modules / `/home/apps/oneapi` | yes | `module load intel-2018` runs in student4's `.bashrc`, so **always `module purge` first**. |

No system-wide Open MPI newer than 2.1.1 runs on the compute nodes. (Some classmates have private builds in their own folders; we don't use those.) The HiPC paper's Open MPI 4.1.6 isn't installed system-wide.

### Open MPI 2.1.1 components (`ompi_info`)
- **BTL:** `self`, `tcp`, `sm`, `vader`, `openib`
- **PML:** `ob1`, `cm`, `v` (no MTL installed, so `cm` is unusable)
- **coll:** `tuned` (priority 30), `basic`, `libnbc`, `sm` (priority 0, off), `inter`, `sync`, `self`
- **plm:** `rsh`, `slurm`, `isolated`. **No `tm` (PBS) support**, so `mpirun` doesn't read the PBS allocation and starts remote daemons over ssh (as student3).
- Eager limits: `btl_openib_eager_limit` = **12288 B**, `btl_tcp_eager_limit` = **65536 B** (a protocol-switch difference that may matter for Part B).
- `hwloc_base_mem_bind_failure_action` = warn. Open MPI's hwloc can bind processes to cores but **not memory**, so every run prints a long warning. Silence it in Phase 2.

### Forced algorithms (Open MPI 2.1.1, `ompi_info --param coll tuned --level 9`)
Need `--mca coll_tuned_use_dynamic_rules 1` (default false).

| `coll_tuned_allgather_algorithm` | `coll_tuned_alltoall_algorithm` |
|---|---|
| 0 ignore (library default) | 0 ignore (library default) |
| 1 linear | 1 linear |
| 2 bruck | 2 pairwise |
| 3 recursive_doubling | 3 modified_bruck |
| 4 ring | 4 linear_sync |
| 5 neighbor | 5 two_proc |
| 6 two_proc | |

These match CLAUDE.md 7.2 exactly. (Open MPI 4.0.0rc5 has the same two lists.) `coll_base_verbose 100` shows that `tuned` is selected but **not which algorithm runs**, so the forced algorithm has to be confirmed by timing differences in Phase 2.

## 4. Multi-node MPI: works (job 32674, compute01 + compute02, 2 ranks per node)

Working launch line (inside a PBS job):
```
O=/opt/apps/mpi/openmpi-2.1.1
$O/bin/mpirun --prefix $O -x LD_LIBRARY_PATH --hostfile $PBS_NODEFILE \
    -np 4 --map-by ppr:2:node --bind-to core <transport flags> ./prog
```
- `--prefix` is **required**. Without it, job 32673 failed with `orted: command not found`, because student3's non-interactive ssh shell doesn't have Open MPI on its PATH.
- `--hostfile $PBS_NODEFILE` is required (no `tm` support).
- `--map-by ppr:2:node --bind-to core` placed ranks 0,1 on compute01 and 2,3 on compute02, each bound to its own core.

Rough transport check: `cluster/probe/mpi_check.c` ping-pong, rank 0 (compute01) to rank 2 (compute02), **one run, our own probe code (not OSU)**, plus an Allgather+Alltoall correctness check (all passed):

| Flags | 8 B one-way latency | 1 MiB one-way bandwidth |
|---|---|---|
| `--mca pml ob1 --mca btl openib,vader,self` | 1.44 µs | 3859 MB/s |
| `--mca pml ob1 --mca btl tcp,vader,self --mca btl_tcp_if_include ib0` | 14.19 µs | 1048 MB/s |
| `--mca pml ob1 --mca btl tcp,vader,self --mca btl_tcp_if_include eth0` | 33.74 µs | 112.9 MB/s |
| no flags (library default) | 1.47 µs | 3859 MB/s |

So the default already uses `openib`, and IPoIB is clearly different from native IB on the same card: **about 10x the latency (14.19 vs 1.44 µs) and about 3.7x less bandwidth (1048 vs 3859 MB/s)**, while the hardware features PML-MPI would extract are identical. That's exactly the contrast Part B needs. eth0 (1 GbE-class, 112.9 MB/s) is slower again but isn't part of the plan. Proper `osu_latency`/`osu_bw` numbers come in Phase 2.

## 5. Requesting specific nodes in PBS (verified)
```
#PBS -l select=1:ncpus=20:mpiprocs=16:host=compute01+1:ncpus=20:mpiprocs=16:host=compute02
#PBS -l place=excl
```
- `host=` pins each chunk to a node (every probe job was placed on the host it asked for; the two compute07 jobs were placed there but never started).
- `mpiprocs=k` writes each host k times into `$PBS_NODEFILE`.
- `place=excl` gives the whole node: `pbsnodes compute06` showed `state = job-exclusive` while the 1-core test job 32685 ran. While compute04 had someone else's 16-core job on it, an `excl` job stayed queued instead of sharing.
- Free/busy check before submitting: `/opt/pbs/bin/pbsnodes -a | grep -E "^compute|state =|resources_assigned.ncpus" | paste - - -`

## 5a. Which nodes to use

- **First choice: HT-off nodes compute01, 02, 03, 04, 06** (20 ncpus each). With these, every run sees identical hardware, including the "threads" feature.
- **Fallback, only if 4 of those can't be had exclusively in reasonable time: HT-on nodes compute00 and compute05** (same CPU, 40 ncpus). Bind ranks to physical cores (`--bind-to core`; with PPN ≤ 16 there's no need to use the second hardware thread). Caveats:
  - On these nodes `lscpu` reports 40 threads instead of 20, so the "threads" hardware feature isn't constant any more.
  - Record hostnames in every CSV row so HT-node runs can be flagged or dropped in the analysis.
- **Never compute07** (doesn't start jobs, see Section 2).
- So the **maximum is 7 nodes**: 5 HT-off (01/02/03/04/06) + 2 HT-on (00/05). The planned 8-node node-split run is impossible. Use train 1–2 / test 4 instead, plus optionally train 1/2/4 / test 6, using one HT node, only if 6 nodes are free.
- Always request nodes with `place=excl` (Section 5). At probe time, another user's 16-core, 3-hour jobs held compute03/04/05.

## 5b. PML-MPI's 11 hardware features on this cluster

What the Phase 2 feature script can and can't get, using only commands that work for a normal user inside a job:

| Feature | Value seen (HT-off node) | Source that works | Status |
|---|---|---|---|
| CPU max clock | 3100 MHz | `lscpu` | measured |
| L3 cache | 25600K | `lscpu` | measured |
| Cores | 20 (2 x 10) | `lscpu` | measured |
| Threads | 20 (40 on HT nodes 00/05/07) | `lscpu` | measured; differs on HT nodes |
| Sockets | 2 | `lscpu` | measured |
| NUMA nodes | 2 | `lscpu` (`numactl` isn't installed on compute nodes) | measured |
| Memory bandwidth | — | needs a STREAM-style run | **not measured yet** (planned as a short job, otherwise reported as not measured) |
| PCIe lanes | — | `lspci -vv` → `<access denied>`; no `current_link_width` in sysfs | **can't measure without root** |
| PCIe version | — | same as above | **can't measure without root** |
| HCA link speed | 10.0 Gbps per lane (QDR), port rate 40 Gb/s | `/sys/class/infiniband/mlx5_0/ports/1/rate`, `ibv_devinfo` | measured |
| HCA link width | 4X | `ibv_devinfo` | measured |

PCIe lanes and version stay "not measured", unless we find a citable Connect-IB datasheet. They're constant on this cluster anyway, so they can't affect our model.

## 6. OSU Micro-Benchmarks and Python

| Tool | Finding |
|---|---|
| OSU for Open MPI 2.1.1 | **Not present.** The only OSU build (5.3.2) is linked to Open MPI 4.0.0rc5 and exists only on the master. **Build OMB from source** with `/opt/apps/mpi/openmpi-2.1.1/bin/mpicc` in Phase 2 (needs the tarball copied from the laptop). |
| Python on master | Python 3.6.8 (`/usr/bin/python3`). |
| Python on compute nodes | Only Python 2.7.5, no python3. Job scripts should use sh/awk, not Python. |
| Python on laptop | Python 3.14.7 via the `py` launcher (`python` is just the Microsoft Store alias). **numpy, pandas, scikit-learn and matplotlib are not installed yet** (needed in Phase 4). |
| Laptop tools | Git Bash has **no rsync**; use `scp`. |
