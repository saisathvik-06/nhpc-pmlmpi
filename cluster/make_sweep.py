"""Phase 3 sweep: the job list, its plan files and its PBS job files.

The grid is CLAUDE.md 7.4: Allgather and Alltoall; IB on 1, 2 and 4 nodes,
IPoIB on 2 and 4 nodes (1-node runs are shared memory only, the same for both
transports, so they run once, under IB); PPN 2, 4, 8, 16; every valid forced
algorithm plus the library default; 21 sizes 1 B..1 MiB; repeats IB 3,
IPoIB 5 (decision of 2026-11-27, STATUS.md).

Skip rules come from make_plan.valid_algs (two_proc only at 2 ranks,
recursive doubling only for a power-of-two rank count, neighbor only for an
even one). Inside every job the repeats are shuffled rounds (make_plan), so
all algorithms of a configuration are measured in the same job, spread over
its whole run time.

The grid is cut into jobs of at most 4 nodes and well under 3 h each (the
queue has no limits of its own; 3 h is the CLAUDE.md rule 7 line). Each job
is resumable (run_sweep in bench_lib.sh): submitting the same job file again
skips every launch already recorded as ok.

Usage (laptop, repo root):
  py cluster/make_sweep.py list
      print the job list
  py cluster/make_sweep.py plans
      (re)write cluster/plans/s*.txt; fixed seeds, so the result is the same every time
  py cluster/make_sweep.py job S3 --hosts compute00 compute01 compute02 compute06
      write cluster/jobs/s3_ib_n4.pbs for those hosts (the number of hosts
      must match the job). Hosts are chosen at submit time from pbsnodes.
      Options:
        --depend ID [ID ...]   start only after these jobs have ended (any exit
                               status): writes "#PBS -W depend=afterany:ID:ID".
                               The site's qsub wrapper passes no command-line
                               options, but it does copy every #PBS line of the
                               file (tested 2026-11-28, cluster/dep_test.sh).
        --omb-args "..."       OMB arguments for this job instead of the default
                               "-f -m 1:1048576" (e.g. fewer iterations)
        --suffix S             appended to the job file and log name
  py cluster/make_sweep.py catchup --hosts compute00 compute01 compute02 compute06 \\
         --one-node compute06 --two-node compute01 compute02 [--depend ID]
      write cluster/jobs/catchup.pbs: one job that runs run_sweep over all
      seven plans, so only launches still missing (killed, timed out, cut by
      a walltime) run; 1- and 2-node launches go to the hosts given.
"""
import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from make_plan import valid_algs  # noqa: E402

REPEATS = {"ib": 3, "ipoib": 5}
PPNS = [2, 4, 8, 16]
COLLS = ["allgather", "alltoall"]

# name, file stem, transport, nodes, collectives, PPNs, walltime, seed
JOBS = [
    ("S1", "s1_ib_n1", "ib", 1, COLLS, PPNS, "00:45:00", 101),
    ("S2", "s2_ib_n2", "ib", 2, COLLS, PPNS, "00:45:00", 102),
    ("S3", "s3_ib_n4", "ib", 4, COLLS, PPNS, "01:30:00", 103),
    ("S4", "s4_ipoib_n2", "ipoib", 2, COLLS, PPNS, "02:00:00", 104),
    ("S5", "s5_ipoib_n4_allgather", "ipoib", 4, ["allgather"], PPNS, "02:30:00", 105),
    ("S6a", "s6a_ipoib_n4_alltoall_p2-8", "ipoib", 4, ["alltoall"], [2, 4, 8], "01:15:00", 106),
    ("S6b", "s6b_ipoib_n4_alltoall_p16", "ipoib", 4, ["alltoall"], [16], "03:00:00", 107),
]

# Per-job changes decided after the job list was approved.
#  S6b: at 4 nodes x 16 PPN over IPoIB, Alltoall default/linear/linear_sync
#  stall on TCP retransmission timeouts from 256 B up (job 33153: 294 ms per
#  call at 256 B, about 1.1 s of wall time per iteration), so with OMB's
#  1000/100 iterations each such launch would hit the 30-min cap. Decision
#  2026-11-28 (STATUS.md): 10 timed iterations and 2 warm-up for every size,
#  for all 5 algorithms of this one configuration. The CSV "iters" column
#  shows 10 for these rows.
OVERRIDES = {
    "S6b": {"omb_args": "-f -m 1:1048576 -i 10 -x 2", "suffix": "_i10"},
}

HT_NODES = {"compute00", "compute05", "compute07"}
NEVER = {"compute07"}  # does not start jobs (CLUSTER_FACTS.md 2)


def configs(job):
    _, _, tr, n, colls, ppns, _, _ = job
    return [(tr, c, alg, n, p) for c in colls for p in ppns for alg in valid_algs(c, n * p)]


def plan_lines(job):
    import random
    rng = random.Random(job[7])
    cfg = configs(job)
    lines = []
    for r in range(1, REPEATS[job[2]] + 1):
        block = list(cfg)
        rng.shuffle(block)
        lines += ["%s %s %d %d %d %d" % (tr, c, alg, n, p, r) for (tr, c, alg, n, p) in block]
    return lines


def find(name):
    for j in JOBS:
        if j[0].lower() == name.lower():
            return j
    sys.exit("no job %s (have: %s)" % (name, " ".join(j[0] for j in JOBS)))


def cmd_list(_):
    print("%-4s %-28s %-6s %5s %-20s %-11s %4s %8s %9s" % (
        "job", "stem", "trans", "nodes", "collectives", "ppn", "reps", "launches", "walltime"))
    tot = 0
    for j in JOBS:
        nl = len(plan_lines(j))
        tot += nl
        print("%-4s %-28s %-6s %5d %-20s %-11s %4d %8d %9s" % (
            j[0], j[1], j[2], j[3], "+".join(j[4]), "/".join(map(str, j[5])),
            REPEATS[j[2]], nl, j[6]))
    print("total launches: %d" % tot)


def cmd_plans(_):
    for j in JOBS:
        lines = plan_lines(j)
        path = os.path.join(HERE, "plans", j[1] + ".txt")
        with open(path, "w", newline="\n") as f:
            f.write("# Phase 3 sweep job %s, written by: py cluster/make_sweep.py plans\n" % j[0])
            f.write("# %s, %d node(s), %s, PPN %s, %d configurations x %d repeats "
                    "= %d launches, shuffled rounds (seed %d)\n" % (
                        j[2], j[3], "+".join(j[4]), "/".join(map(str, j[5])),
                        len(configs(j)), REPEATS[j[2]], len(lines), j[7]))
            f.write("# transport bench alg nodes ppn repeat\n")
            f.write("\n".join(lines) + "\n")
        print("%s: %d launches" % (os.path.relpath(path), len(lines)))


PBS = """#!/bin/sh
#PBS -l select={select}
#PBS -l place=excl
#PBS -l walltime={walltime}
{depend}# Phase 3 sweep job {name}: {what}.
# Written by: py cluster/make_sweep.py job {name} --hosts {hosts}
# Plan: cluster/plans/{stem}.txt ({nl} launches, shuffled rounds).
# Results: results/sweep_{tr}.csv (rows appended after each complete launch),
#          results/sweep_{tr}_ledger.csv (one line per finished launch),
#          results/<jobnum>_{stem}.log (raw OMB output).
# Resumable: if this job crashes or hits its walltime, submit this same file
# again; every launch already "ok" in the ledger is skipped.
JOBNAME={stem}{suffix}
{ombline}. /home/student4/BT2024209/pmlmpi/cluster/bench_lib.sh
job_begin
features_all_hosts {tr}
{bindings}run_sweep {tag} $B/cluster/plans/{stem}.txt
job_end
"""


def depend_line(ids):
    if not ids:
        return ""
    ids = [i if "." in i else i + ".master.local" for i in ids]
    return "#PBS -W depend=afterany:%s\n" % ":".join(ids)


def check_hosts(hosts):
    if len(set(hosts)) != len(hosts):
        sys.exit("duplicate host")
    for h in hosts:
        if h in NEVER:
            sys.exit("%s never runs jobs (CLUSTER_FACTS.md 2)" % h)


def cmd_job(a):
    j = find(a.name)
    name, stem, tr, n, colls, ppns, wall, _ = j
    ov = OVERRIDES.get(name, {})
    omb_args = a.omb_args or ov.get("omb_args")
    suffix = a.suffix if a.suffix is not None else ov.get("suffix", "")
    hosts = a.hosts
    if len(hosts) != n:
        sys.exit("%s needs %d host(s), got %d" % (name, n, len(hosts)))
    check_hosts(hosts)
    ncpus = 20  # an excl chunk gets the whole node either way; 20 fits every node
    select = "+".join("1:ncpus=%d:mpiprocs=16:host=%s" % (ncpus, h) for h in hosts)
    ht = [h for h in hosts if h in HT_NODES]
    bindings = ""
    if ht:  # decision 2026-11-27: show every rank gets its own physical core
        bindings = "report_bindings %d 16\n" % n
    what = "%s, %d node(s), %s, PPN %s, %d repeats" % (
        {"ib": "IB (openib)", "ipoib": "IPoIB (tcp on ib0)"}[tr], n, " + ".join(colls),
        "/".join(map(str, ppns)), REPEATS[tr])
    if ht:
        what += "; HT node(s) %s used as the agreed fallback" % ",".join(ht)
    if omb_args:
        what += "; OMB args '%s'" % omb_args
    ombline = 'OMB_COLL_ARGS="%s"\n' % omb_args if omb_args else ""
    text = PBS.format(select=select, walltime=wall, name=name, what=what, hosts=" ".join(hosts),
                      stem=stem, nl=len(plan_lines(j)), tr=tr, tag=name.lower(), bindings=bindings,
                      depend=depend_line(a.depend), suffix=suffix, ombline=ombline)
    path = os.path.join(HERE, "jobs", stem + suffix + ".pbs")
    with open(path, "w", newline="\n") as f:
        f.write(text)
    print("%s: %s on %s, walltime %s%s%s" % (
        os.path.relpath(path), name, "+".join(hosts), wall,
        ", after %s" % ",".join(a.depend) if a.depend else "",
        ", OMB '%s'" % omb_args if omb_args else ""))


CATCHUP = """#!/bin/sh
#PBS -l select={select}
#PBS -l place=excl
#PBS -l walltime={walltime}
{depend}# Phase 3 catch-up job: the last link of the dependency chain.
# Written by: py cluster/make_sweep.py catchup --hosts {hosts} --one-node {one} --two-node {two}
# Runs run_sweep over all seven sweep plans. Every launch already "ok" in the
# ledgers is skipped, so only launches that are still missing run (killed,
# timed out, or cut off by a walltime); a launch that has failed twice is not
# tried again. 1-node launches use {one}, 2-node launches {two} (the hosts of
# S1, S2 and S4), 4-node launches all four. If nothing is missing this job
# takes about a minute.
JOBNAME=catchup
. /home/student4/BT2024209/pmlmpi/cluster/bench_lib.sh
HOSTS_FOR_1="{one}"
HOSTS_FOR_2="{two}"
job_begin
{runs}job_end
"""


def cmd_catchup(a):
    check_hosts(a.hosts)
    for h in a.one_node + a.two_node:
        if h not in a.hosts:
            sys.exit("%s is not one of --hosts" % h)
    select = "+".join("1:ncpus=20:mpiprocs=16:host=%s" % h for h in a.hosts)
    runs = []
    for j in JOBS:
        ov = OVERRIDES.get(j[0], {})
        args = ov.get("omb_args", "-f -m 1:1048576")
        runs.append('OMB_COLL_ARGS="%s"; run_sweep catchup_%s $B/cluster/plans/%s.txt\n'
                    % (args, j[0].lower(), j[1]))
    text = CATCHUP.format(select=select, walltime=a.walltime, depend=depend_line(a.depend),
                          hosts=" ".join(a.hosts), one=a.one_node[0], two=" ".join(a.two_node),
                          runs="".join(runs))
    path = os.path.join(HERE, "jobs", "catchup.pbs")
    with open(path, "w", newline="\n") as f:
        f.write(text)
    print("%s: catch-up on %s, walltime %s%s" % (
        os.path.relpath(path), "+".join(a.hosts), a.walltime,
        ", after %s" % ",".join(a.depend) if a.depend else ""))


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("list")
    sub.add_parser("plans")
    pj = sub.add_parser("job")
    pj.add_argument("name")
    pj.add_argument("--hosts", nargs="+", required=True)
    pj.add_argument("--depend", nargs="+", default=[])
    pj.add_argument("--omb-args")
    pj.add_argument("--suffix")
    pc = sub.add_parser("catchup")
    pc.add_argument("--hosts", nargs="+", required=True)
    pc.add_argument("--one-node", nargs=1, required=True)
    pc.add_argument("--two-node", nargs=2, required=True)
    pc.add_argument("--depend", nargs="+", default=[])
    pc.add_argument("--walltime", default="03:00:00")
    a = ap.parse_args()
    {"list": cmd_list, "plans": cmd_plans, "job": cmd_job,
     "catchup": cmd_catchup}.get(a.cmd, lambda _: ap.print_help())(a)


if __name__ == "__main__":
    main()
