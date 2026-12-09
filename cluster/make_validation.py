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

Jobs (PBS dependency chains, so they run without the laptop): see JOBSPEC.
  V21  2-node IB + IPoIB, then 1-node IB        hosts compute04 compute05 (clean)
  V4A  4-node IB + IPoIB, PPN 2/4/8              hosts compute01 compute02 compute03 compute06
  V4B  4-node IB + IPoIB, PPN 16                 hosts decided separately (needs clean nodes)
  --catchup writes the same job as a catch-up (only missing launches run).
Results: results/p6v_<transport>.csv and _ledger.csv (run_sweep, resumable),
raw logs results/<job>_<name>.log. Every job logs the sha256 of every rules file
and (bench_lib.sh host_diag) the load and busiest processes of every host.

Usage (laptop, repo root):
  py cluster/make_validation.py plans                    write cluster/plans/p6_*.txt
  py cluster/make_validation.py estimate                 time estimate from the Phase 3
                                                         ledgers -> data/p6_estimate.txt
  py cluster/make_validation.py job V21 --hosts compute04 compute05 --one-node compute04
  py cluster/make_validation.py job V4A --hosts compute01 compute02 compute03 compute06 --depend ID
  (--catchup for the catch-up version; --gate DEADLINE_EPOCH runs only on clean hosts before the deadline)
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


# Plan sections: stem -> (transport, nodes, collectives, PPNs, omb args, seed).
# 2026-12-10: the first chain (35586-35589) was cancelled after its 2x16 launches
# ran 17-21x slower than Phase 3. Cause: 6-7 orphaned pmi_proxy processes at
# ~99% CPU on each of compute01/02/03 (job 35591; compute04/05 clean, job 35594).
# With PPN <= 8 there are spare cores and times match Phase 3; PPN 16 does not.
# So: 2-node + 1-node on the clean compute04+05; 4-node PPN 2/4/8 on
# compute01/02/03/06 (Phase 3 hosts except 00); 4-node PPN 16 separately (V4B).
SECTIONS = {
    "p6_v2_ib": ("ib", 2, COLLS, PPNS, OMB_DEFAULT, 621),
    "p6_v2_ipoib": ("ipoib", 2, COLLS, PPNS, OMB_DEFAULT, 622),
    "p6_v1_ib": ("ib", 1, COLLS, PPNS, OMB_DEFAULT, 611),
    "p6_v4a_ib": ("ib", 4, COLLS, [2, 4, 8], OMB_DEFAULT, 641),
    "p6_v4a_ipoib": ("ipoib", 4, COLLS, [2, 4, 8], OMB_DEFAULT, 642),
    "p6_v4b_ib": ("ib", 4, COLLS, [16], OMB_DEFAULT, 644),
    "p6_v4b_ipoib_ag": ("ipoib", 4, ["allgather"], [16], OMB_DEFAULT, 645),
    "p6_v4b_ipoib_a2a": ("ipoib", 4, ["alltoall"], [16], OMB_I10, 643),  # as Phase 3 S6b
}
# Jobs: name -> (sections, walltime, description). Hosts are given at write time.
JOBSPEC = {
    "V21": (["p6_v2_ib", "p6_v2_ipoib", "p6_v1_ib"], "01:30:00",
            "2-node IB + IPoIB, then 1-node IB (1-node launches on HOSTS_FOR_1)"),
    "V4A": (["p6_v4a_ib", "p6_v4a_ipoib"], "02:00:00", "4-node IB + IPoIB, PPN 2/4/8"),
    "V4B": (["p6_v4b_ib", "p6_v4b_ipoib_ag", "p6_v4b_ipoib_a2a"], "02:00:00",
            "4-node IB + IPoIB, PPN 16"),
}
PREFIX = "p6v"  # results/p6v_<tr>.csv; the cancelled first chain used p6val


def plan_lines(stem, tr, nodes, colls, ppns, seed):
    launches = []
    for coll in colls:
        for p in ppns:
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
    for stem, (tr, nodes, colls, ppns, omb, seed) in SECTIONS.items():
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


def write_job(name, hosts, depend, catchup=False, one_node=None, gate=None, repass=False):
    secs, wall, what = JOBSPEC[name]
    tag = ("c" if catchup else "") + name.lower()
    body = []
    if one_node:
        body.append('HOSTS_FOR_1="%s"' % one_node)
    body += ["job_begin", "log_rules"]
    runs = []
    for stem in secs:
        omb = SECTIONS[stem][4]
        runs.append('OMB_COLL_ARGS="%s"; run_sweep %s%s $B/cluster/plans/%s.txt'
                    % (omb, "catchup_" if catchup else "", stem, stem))
    if repass:
        # second pass in the same job: run_sweep skips launches already ok in the
        # ledger, so only failed/missing launches run again (in-job catch-up)
        runs += [r.replace("run_sweep ", "run_sweep catchup_") for r in runs
                 if "run_sweep catchup_" not in r]
    if gate:
        # clean-host gate (bench_lib.sh clean_gate); gate = deadline epoch (compute clock)
        body += ["GATE_DEADLINE=%d" % gate, "clean_gate",
                 'if [ "$GATE_OK" = 1 ]; then']
        body += ["    " + r for r in runs]
        body += ["else",
                 '    echo "### GATE FAIL: hosts not clean or past deadline; no launches" >> "$LOG"',
                 "fi"]
    else:
        body += runs
    desc = ("Task A validation %s%s: %s (%s)." % ("catch-up of " if catchup else "job ", name,
                                                    what, ", ".join(secs)))
    lines = ["#!/bin/sh",
             "#PBS -l select=" + select_line(hosts),
             "#PBS -l place=excl",
             "#PBS -l walltime=" + wall]
    if depend:
        lines.append("#PBS -W depend=afterany:" + ":".join("%s.master.local" % d for d in depend))
    lines += ["# " + desc,
              "# Written by: py cluster/make_validation.py job %s --hosts %s%s%s%s%s%s" % (
                  name, " ".join(hosts), " --catchup" if catchup else "",
                  (" --one-node " + one_node) if one_node else "", (" --gate %d" % gate) if gate else "",
                  " --repass" if repass else "",
                  (" --depend " + " ".join(depend)) if depend else ""),
              "# Resumable: launches already ok in results/%s_<tr>_ledger.csv are skipped." % PREFIX,
              "# A catch-up job runs the same plans; only launches still missing run.",
              "JOBNAME=p6_%s" % tag,
              ". %s/cluster/bench_lib.sh" % B,
              "SWEEP_PREFIX=%s" % PREFIX,
              "log_rules() {",
              '    echo "### RULES_FILES dir=$RULES_DIR" >> "$LOG"',
              '    for f in $RULES_DIR/oof/*.rules $RULES_DIR/node*/*.rules $RULES_DIR/exh/*.rules; do',
              '        echo "### RULE $f sha256=$(sha256sum < $f | cut -c1-16)" >> "$LOG"',
              "    done",
              "}"] + body + ["job_end"]
    path = JOBS / f"p6_{tag}.pbs"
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
    ap.add_argument("name", nargs="?", choices=sorted(JOBSPEC))
    ap.add_argument("--hosts", nargs="+", default=None)
    ap.add_argument("--depend", nargs="*", default=[])
    ap.add_argument("--catchup", action="store_true")
    ap.add_argument("--one-node", default=None, help="host for 1-node launches (HOSTS_FOR_1)")
    ap.add_argument("--repass", action="store_true",
                    help="run every plan a second time in the same job (only missing launches)")
    ap.add_argument("--gate", type=int, default=None, metavar="DEADLINE_EPOCH",
                    help="run only if every host is clean (no pmi_proxy, no process at >= 50%% "
                         "CPU for >= 10 min) and the job starts before this epoch "
                         "(bench_lib.sh clean_gate)")
    a = ap.parse_args()
    if a.what == "plans":
        write_plans()
    elif a.what == "estimate":
        estimate()
    else:
        if not a.hosts:
            sys.exit("--hosts needed")
        write_job(a.name, a.hosts, a.depend, a.catchup, a.one_node, a.gate, a.repass)


if __name__ == "__main__":
    main()
