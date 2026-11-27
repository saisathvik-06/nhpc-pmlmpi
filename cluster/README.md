# cluster/: benchmark jobs

Everything that runs on the NHPC cluster. The remote copy lives in
`/home/student4/BT2024209/pmlmpi/cluster/` and is synced from this folder
with `scp` (Git Bash on the laptop has no rsync).

| File | What it is |
|---|---|
| `bench_lib.sh` | Shared launch logic, sourced by every job. Reads a plan file and runs one `mpirun` of an OSU benchmark per line with the right transport flags, forced-algorithm flags, rank placement and a per-launch timeout. Each launch's raw output goes into one log per job, between `### BEGIN ...` and `### END rc=.. secs=..` marker lines. |
| `make_plan.py` | Writes a plan file: every valid (transport, collective, algorithm, nodes, PPN) combination, repeated in shuffled rounds. Runs on the laptop. |
| `plans/*.txt` | Plan files (one launch per line: `transport bench alg nodes ppn repeat [extra OMB args]`). |
| `jobs/TEMPLATE.pbs` | Copy this to make a new job. Header comments list what to edit. |
| `jobs/p2_*.pbs` | Phase 2 jobs (transport check + smoke test, pilot + calibration). |
| `initfix/` | `initfix.c` and its built `libinitfix.so`: works around an Open MPI 2.1.1 openib start-up bug (see the comment in the file and CLUSTER_FACTS 7a). Preloaded into every launch; `INITFIX=0` in a job switches it off. |
| `probe/` | Phase 1 probe scripts and outputs. |

## How a benchmark run works

1. Write a plan on the laptop, e.g.
   `py cluster/make_plan.py --transports ib --colls allgather --nodes 2 --ppn 4 --repeats 3 --out cluster/plans/p2_pilot.txt`
2. Copy `bench_lib.sh`, the plan and the job file to the cluster:
   `scp cluster/plans/X.txt nhpc:BT2024209/pmlmpi/cluster/plans/` (same for `jobs/`).
3. Submit from the master: `ssh nhpc 'cd ~/BT2024209/pmlmpi/cluster/jobs && qsub X.pbs 2>&1'`.
4. The log grows in `~/BT2024209/pmlmpi/results/<jobnum>_<JOBNAME>.log` while the job runs
   (a full copy also lands in `~/.pbs_route/output/<tag>.out` at the end).
5. Copy the log to `data/raw/` and turn it into CSV:
   `py analysis/parse_omb.py data/raw/<log> --coll-csv data/X_coll.csv --launch-csv data/X_launches.csv`

Testing a plan without the cluster's compute nodes: run the job body on the
master with `DRYRUN=1` and a fake `PBS_NODEFILE`; every launch then only
prints its `mpirun` command line.

## Settings used by every launch

```
mpirun --prefix /opt/apps/mpi/openmpi-2.1.1 -x LD_LIBRARY_PATH --hostfile <first N job hosts>
       --mca plm_rsh_args -oBatchMode=yes --mca hwloc_base_mem_bind_failure_action silent
       --bind-to core -x LD_PRELOAD=.../initfix/libinitfix.so -np N*PPN --map-by ppr:PPN:node
       <transport flags> <algorithm flags> osu_<bench> -f -m 1:1048576
IB    : --mca pml ob1 --mca btl openib,vader,self
IPoIB : --mca pml ob1 --mca btl tcp,vader,self --mca btl_tcp_if_include ib0
forced: --mca coll_tuned_use_dynamic_rules 1 --mca coll_tuned_<bench>_algorithm <N>
default algorithm: no algorithm flags at all
```

OSU Micro-Benchmarks 7.5.3 is built in `~/BT2024209/pmlmpi/omb/install`
(configured with `CC=mpicc CFLAGS="-O2 -std=gnu99"`; gcc 4.8.5 needs the
`-std=gnu99`).
