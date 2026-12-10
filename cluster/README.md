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
| `make_sweep.py` | Phase 3: the sweep's job list (S1–S6b), its plan files (`plans/s*.txt`, fixed seeds) and, given hosts, its job files (`jobs/s*.pbs`). `py cluster/make_sweep.py list` prints the list. |
| `features/` | `extract_features.sh` (PML-MPI's 11 hardware features of one node, normal-user commands only) and `stream_lite.c` (our own STREAM-style bandwidth kernel; the binary is built on the master and git-ignored). |
| `jobs/p3_test.pbs` | Phase 3 test: features under both transports, plus a crash/resume test of `run_sweep` (plan `plans/p3_resume.txt`). |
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

## Phase 3 sweep (resumable, one CSV per transport)

`run_sweep <tag> <plan>` in `bench_lib.sh` runs a plan like `run_plan`, but
after every launch that exited 0 with all 21 sizes it appends the rows
(CLAUDE.md 7.5 schema) to `results/sweep_<transport>.csv`. It also writes one
line per finished launch to `results/sweep_<transport>_ledger.csv`
(`key,status,rows,rc,secs,attempts,job_id,hosts,timestamp`; key =
`transport:bench:alg:nodes:ppn:repeat`). If a job is resubmitted, every key
already `ok` (or failed twice) is skipped, so **a crashed or timed-out job is
simply submitted again**. Rows are written only after a launch has finished,
so a crash leaves nothing partial behind. Concurrent jobs append under a
mkdir lock. Each sweep job first runs `features_all_hosts <transport>`
(hardware features of its hosts).

1. On the laptop, write the job file for the hosts that are free:
   `py cluster/make_sweep.py job S3 --hosts compute00 compute01 compute02 compute06`
2. Copy it over: `scp cluster/jobs/s3_ib_n4.pbs nhpc:BT2024209/pmlmpi/cluster/jobs/`
3. Submit it from the master: `ssh nhpc 'cd ~/BT2024209/pmlmpi/cluster/jobs && qsub s3_ib_n4.pbs 2>&1'`
4. Once it has finished, copy back the log, the wrapper's .out/.err, and
   `results/sweep_<tr>.csv` plus its ledger into `data/` and `data/raw/`. Then run
   `py analysis/check_sweep.py --plan cluster/plans/s3_ib_n4.txt --csv data/sweep_ib.csv --ledger data/sweep_ib_ledger.csv --log data/raw/<job>_s3_ib_n4.log --out ... --err ...`
5. Hardware features: `py analysis/build_features.py data/raw/*.log --out data/features.json`

## Final-day task A: rules tables and the validation sweep

A plan line's `alg` field may also name a **rules table** (any name starting
with a letter). `launch()` then runs OMB with
`--mca coll_tuned_use_dynamic_rules 1 --mca coll_tuned_dynamic_rules_filename $RULES_DIR/<table>/<transport>_n<nodes>_p<ppn>.rules`
(`RULES_DIR` defaults to `cluster/rules`). A missing file makes the launch a
SKIP, never a silent default. The CSV gets `algorithm_id=<table>` and
`algorithm_name=rules_<table>`; the ledger key is the same as before.

- Format and matching are verified in the Open MPI 2.1.1 source:
  `data/ompi_dynamic_rules.txt`. Rule sizes are `msg_bytes * nprocs`. The
  library is a non-debug build, so `coll_base_verbose` prints nothing from
  coll/tuned and a rejected file is ignored silently. That's why every check
  is done by timing.
- `cluster/rules/proof/`, `proofbad/`: hand-written step-4 test tables, used by
  `jobs/p6_proof.pbs` (job 35580; `data/p6_proof_report.txt`).
- `cluster/rules/{oof,node,nodefx,exh}/`: written by `analysis/make_rules.py`.
- `cluster/make_validation.py` writes the validation plans
  (`plans/p6_v2_*`, `p6_v1_ib`, `p6_v4a_*` for 4 nodes PPN 2/4/8, `p6_v4b_*`
  for 4x16), the job files (`python cluster/make_validation.py job V21|V4A|V4B
  --hosts ... [--depend ID] [--catchup] [--one-node HOST] [--pause]`, e.g.
  `jobs/p6_v21.pbs`, `p6_v4a.pbs`, catch-ups `p6_cv4a.pbs`, `p6_cv21.pbs`) and
  the time estimate (`data/p6_estimate.txt`). Results go to
  `results/p6v_<tr>.csv` and its ledger (`SWEEP_PREFIX=p6v`). Every job logs
  the sha256 of every rules file at start.
- Every job (`job_begin`) also logs a `### HOSTDIAG` snapshot of each host
  (load average and top processes). That's how the orphaned `pmi_proxy`
  processes on compute01/02/03 were found (diag jobs `jobs/p6_diag.pbs`,
  `p6_diag2.pbs`). The first chain (`p6val`, jobs 35586-35589) was cancelled
  because of them; its partial rows are in `data/p6_aborted_35586/`, unused.
- `strays_signal STOP|CONT` (opt-in, only in jobs written with `--pause`)
  sends SIGSTOP to `student3` `pmi_proxy` processes older than one day on
  the job's hosts at the start, and SIGCONT at the end, on EXIT, and on
  TERM/INT. Each pid is logged (`### STRAY ...`). Use it only with explicit
  approval; it touches processes we don't own.

## Final-day task D: live demo for the video

`demo/run_demo.ps1` on the laptop drives `demo/demo_remote.sh` on the master
over `ssh nhpc` (subcommands `nodes`, `submit HOSTA HOSTB`, `status JOBNUM`,
`cancel JOBNUM`; plain words only, because Windows PowerShell 5.1 drops
embedded double quotes). `submit` fills `demo/demo.pbs.in` into
`jobs/demo.pbs` and runs `qsub`. The job runs `clean_gate` and, only if both
hosts are clean, `run_plan demo plans/demo_ib_n2_p8.txt` with
`OMB_COLL_ARGS="-f -m 1:8192"`: IB Alltoall, 2 nodes x 8 PPN, default vs
rules table `oof`, 3 repeats each, interleaved. The log is
`results/<jobnum>_demo.log`. See `demo/README.md`.
