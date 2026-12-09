"""Final-day task A, step 5: validation sweep (default vs tuned rules tables).

Fresh OMB runs that compare, for every (transport, collective, nodes, PPN)
layout of the Phase 3 grid, the library default against the rules tables
written by analysis/make_rules.py:
    0       library default (no coll flags)
    oof     (a) RF out-of-fold choices
    node    (b) RF node split, F0 features            (4-node layouts only)
    nodefx  (b') RF node split, step-2 feature set     (4-node layouts only, if it exists)
    exh     (c) exhaustive best from Phase 3          (upper bound)
Same OMB settings as Phase 3 ("-f -m 1:1048576", OMB's default iterations), the
same repeats (IB 3, IPoIB 5) and, for IPoIB 4 nodes x 16 PPN Alltoall only,
"-i 10 -x 2" as in Phase 3's S6b. Inside each plan the launches are shuffled
rounds (one round = every launch once, fixed seed), as in Phase 3.

Jobs (a PBS dependency chain, so it runs without the laptop):
  V2  2 nodes, IB section then IPoIB section          hosts compute01 compute02
  V4  4 nodes, IB, IPoIB, IPoIB a2a PPN 16 (-i 10)     hosts given with --hosts4
  V1  1 node, IB                                       host compute06
  VC  catch-up: re-runs only launches still missing (all plans)
Results: results/p6val_<transport>.csv and _ledger.csv (run_sweep, resumable),
raw logs results/<job>_<name>.log. Every job logs the sha256 of every rules file.

Usage (laptop, repo root):
  py cluster/make_validation.py plans                    write cluster/plans/p6_*.txt
  py cluster/make_validation.py estimate                 time estimate from the Phase 3
                                                         ledgers -> data/p6_estimate.txt
  py cluster/make_validation.py job V2 [--depend ID ...] write cluster/jobs/p6_v2.pbs
  (same for V4 --hosts4 h1 h2 h3 h4, V1, VC --hosts4 ...)
"""
import argparse
import random
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
PLANS = ROOT / "cluster" / "plans"
JOBS = ROOT / "cluster" / "jobs"
REPEATS = {"ib": 3, "ipoib": 5}
PPNS = [2, 4, 8, 16]
COLLS = ["allgather", "alltoall"]
OMB_DEFAULT = "-f -m 1:1048576"
OMB_I10 = "-f -m 1:1048576 -i 10 -x 2"
B = "/home/student4/BT2024209/pmlmpi"


def tables():
    t = pd.read_csv(ROOT / "data" / "p6_tables.csv", nrows=1)
    out = ["oof", "node"]
    if "nodefx" in t.columns:
        out.append("nodefx")
    return out + ["exh"]


def variants(nodes):
    tb = tables()
    v = ["0", "oof", "exh"]
    if nodes == 4:
        v[2:2] = [x for x in tb if x.startswith("node")]
    return v


# name -> list of sections (plan stem, transport, nodes, collectives, PPNs, omb args, seed)
SECTIONS = {
    "V2": [("p6_v2_ib", "ib", 2, COLLS, PPNS, OMB_DEFAULT, 621),
           ("p6_v2_ipoib", "ipoib", 2, COLLS, PPNS, OMB_DEFAULT, 622)],
    "V4": [("p6_v4_ib", "ib", 4, COLLS, PPNS, OMB_DEFAULT, 641),
           ("p6_v4_ipoib", "ipoib", 4, COLLS, PPNS, OMB_DEFAULT, 642),  # minus a2a PPN 16
           ("p6_v4_ipoib_a2a16", "ipoib", 4, ["alltoall"], [16], OMB_I10, 643)],
    "V1": [("p6_v1_ib", "ib", 1, COLLS, PPNS, OMB_DEFAULT, 611)],
}
WALL = {"V2": "01:30:00", "V4": "03:00:00", "V1": "00:30:00", "VC": "02:00:00"}


def plan_lines(stem, tr, nodes, colls, ppns, seed):
    launches = []
    for coll in colls:
        for p in ppns:
            if stem == "p6_v4_ipoib" and coll == "alltoall" and p == 16:
                continue  # its own section with -i 10 -x 2
            for v in variants(nodes):
                launches.append((tr, coll, v, nodes, p))
    rng = random.Random(seed)
    lines = []
    for rep in range(1, REPEATS[tr] + 1):
        rnd = launches[:]
        rng.shuffle(rnd)
        lines += ["%s %s %s %d %d %d" % (*x, rep) for x in rnd]
    return lines


def write_plans():
    for name, secs in SECTIONS.items():
        for stem, tr, nodes, colls, ppns, omb, seed in secs:
            lines = plan_lines(stem, tr, nodes, colls, ppns, seed)
            hdr = ["# Task A validation plan %s (cluster/make_validation.py, seed %d)" % (stem, seed),
                   "# variants: %s; OMB args: %s; %d repeats in shuffled rounds"
                   % (", ".join(variants(nodes)), omb, REPEATS[tr]),
                   "# transport bench alg nodes ppn repeat"]
            (PLANS / f"{stem}.txt").write_text("\n".join(hdr + lines) + "\n", encoding="ascii",
                                               newline="\n")
            print("%s: %d launches" % (stem, len(lines)))


def select_line(hosts):
    return "+".join("1:ncpus=20:mpiprocs=16:host=%s" % h for h in hosts)


def write_job(name, hosts4, depend):
    if name == "VC":
        hosts = hosts4
        body = ['HOSTS_FOR_1="compute06"', 'HOSTS_FOR_2="compute01 compute02"', "job_begin",
                "log_rules"]
        for n in ["V2", "V4", "V1"]:
            for stem, tr, nodes, colls, ppns, omb, seed in SECTIONS[n]:
                body.append('OMB_COLL_ARGS="%s"; run_sweep catchup_%s $B/cluster/plans/%s.txt'
                            % (omb, stem, stem))
        desc = ("Task A validation catch-up job: run_sweep over every validation plan; only "
                "launches still missing run (1-node on compute06, 2-node on compute01+02).")
    else:
        hosts = {"V2": ["compute01", "compute02"], "V4": hosts4, "V1": ["compute06"]}[name]
        body = ["job_begin", "log_rules"]
        for stem, tr, nodes, colls, ppns, omb, seed in SECTIONS[name]:
            body.append('OMB_COLL_ARGS="%s"; run_sweep %s $B/cluster/plans/%s.txt'
                        % (omb, stem, stem))
        desc = "Task A validation job %s: %s." % (name, ", ".join(s[0] for s in SECTIONS[name]))
    lines = ["#!/bin/sh",
             "#PBS -l select=" + select_line(hosts),
             "#PBS -l place=excl",
             "#PBS -l walltime=" + WALL[name]]
    if depend:
        lines.append("#PBS -W depend=afterany:" + ":".join("%s.master.local" % d for d in depend))
    lines += ["# " + desc,
              "# Written by: py cluster/make_validation.py job %s%s%s" % (
                  name, (" --hosts4 " + " ".join(hosts4)) if name in ("V4", "VC") else "",
                  (" --depend " + " ".join(depend)) if depend else ""),
              "# Resumable: launches already ok in results/p6val_<tr>_ledger.csv are skipped.",
              "JOBNAME=p6_%s" % name.lower(),
              ". %s/cluster/bench_lib.sh" % B,
              "SWEEP_PREFIX=p6val",
              "log_rules() {",
              '    echo "### RULES_FILES dir=$RULES_DIR" >> "$LOG"',
              '    for f in $RULES_DIR/oof/*.rules $RULES_DIR/node*/*.rules $RULES_DIR/exh/*.rules; do',
              '        echo "### RULE $f sha256=$(sha256sum < $f | cut -c1-16)" >> "$LOG"',
              "    done",
              "}"] + body + ["job_end"]
    path = JOBS / f"p6_{name.lower()}.pbs"
    path.write_text("\n".join(lines) + "\n", encoding="ascii", newline="\n")
    print("wrote", path.relative_to(ROOT))


def estimate():
    """Launch time from the Phase 3 ledgers: secs = a + c * sum(avg_us * (iters + warm-up))
    per transport (least squares over all ok Phase 3 launches); the default's own
    measured launch time is used for the default."""
    T = pd.read_csv(ROOT / "data" / "p6_tables.csv")
    rep = ["Task A step 5: time estimate for the validation sweep (cluster/make_validation.py "
           "estimate)"]
    tot = {}
    nl = 0
    for tr in ["ib", "ipoib"]:
        L = pd.read_csv(ROOT / "data" / f"sweep_{tr}_ledger.csv")
        L = L[L.status == "ok"].copy()
        k = L.key.str.split(":", expand=True)
        L["coll"], L["alg"], L["nodes"], L["ppn"], L["rep"] = k[1], k[2], k[3].astype(int), \
            k[4].astype(int), k[5].astype(int)
        S = pd.read_csv(ROOT / "data" / f"sweep_{tr}.csv")
        S["warm"] = np.where(S.iters == 10, 2, np.where(S.msg_bytes <= 8192, 100, 10))
        S["busy"] = S.avg_us * (S.iters + S.warm) / 1e6
        b = S.groupby(["collective", "algorithm_id", "nodes", "ppn", "repeat_id"]).busy.sum()
        L["busy"] = [b[(c, int(a), n, p, r)] for c, a, n, p, r in
                     zip(L.coll, L.alg, L.nodes, L.ppn, L.rep)]
        A = np.vstack([np.ones(len(L)), L.busy]).T
        (a0, c0), *_ = np.linalg.lstsq(A, L.secs.to_numpy(float), rcond=None)
        rep.append("%s: secs = %.2f + %.3f * busy (fit over %d Phase 3 launches)" % (tr, a0, c0, len(L)))
        it = S.groupby(["collective", "nodes", "ppn", "msg_bytes"]).iters.median()
        for (coll, n, p), g in T[T.transport == tr].groupby(["collective", "nodes", "ppn"]):
            secs = 0
            for v in variants(n):
                if v == "0":
                    secs += L[(L.coll == coll) & (L.nodes == n) & (L.ppn == p) &
                              (L.alg == "0")].secs.median()
                    continue
                busy = 0
                for _, r in g.iterrows():
                    its = it[(coll, n, p, r.msg_bytes)]
                    w = 2 if its == 10 else (100 if r.msg_bytes <= 8192 else 10)
                    busy += r["tpred_" + v] * (its + w) / 1e6
                secs += max(1.3, a0 + c0 * busy)
            tot[(tr, n, coll, p)] = secs * REPEATS[tr]
            nl += len(variants(n)) * REPEATS[tr]
    allh = sum(tot.values()) / 3600
    rep.append("Total launches %d, estimated launch time %.2f h" % (nl, allh))
    for tr in ["ib", "ipoib"]:
        for n in [1, 2, 4]:
            v = [s for (t, nn, c, p), s in tot.items() if t == tr and nn == n]
            if v:
                rep.append("  %-5s %d node(s): %.2f h" % (tr, n, sum(v) / 3600))
    pri = sum(s for (t, n, c, p), s in tot.items() if (n == 4 and p in (8, 16)) or
              (n == 2 and p == 16)) / 3600
    rep.append("Priority subset (4 nodes PPN 8/16, 2 nodes PPN 16): %.2f h" % pri)
    rep.append("Decision rule (task A): cut to the priority subset only if the total is over ~2.5 h.")
    (ROOT / "data" / "p6_estimate.txt").write_text("\n".join(rep) + "\n", encoding="utf-8")
    print("\n".join(rep))


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=["plans", "estimate", "job"])
    ap.add_argument("name", nargs="?", choices=["V2", "V4", "V1", "VC"])
    ap.add_argument("--hosts4", nargs=4, default=None)
    ap.add_argument("--depend", nargs="*", default=[])
    a = ap.parse_args()
    if a.what == "plans":
        write_plans()
    elif a.what == "estimate":
        estimate()
    else:
        if a.name in ("V4", "VC") and not a.hosts4:
            sys.exit("--hosts4 needed")
        write_job(a.name, a.hosts4, a.depend)


if __name__ == "__main__":
    main()
