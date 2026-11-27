"""Estimate the wall time of the full Phase 3 sweep from the Phase 2 pilot job.

Inputs (written by analysis/parse_omb.py from the pilot job's log):
  --launches  launch CSV (one row per OMB launch, with its wall time `secs`)
  --coll      coll CSV (one row per message size, with avg_us and iters)

What was measured: every algorithm of both collectives on both transports
at 2 nodes x PPN 4 and 2 nodes x PPN 16 (tags `pilot` and `calib`).
Everything else in the CLAUDE.md 7.4 grid is extrapolated, with these
stated assumptions:

  * Launch time = T0 + V, where T0 is a fixed cost per mpirun (start-up,
    buffer allocation, the barrier after every iteration) and V is the
    timed OMB loop. T0 is measured as the median of (secs - timed loop)
    over all measured launches; the timed loop of one launch is
    sum over sizes of (iters + warm-up) x avg_us, with OMB's warm-up of
    iters/10 (100 for small, 10 for large messages).
  * PPN 2 and 8: V follows a power law in PPN through the measured PPN 4
    and PPN 16 points (per transport, collective and algorithm).
  * 4 nodes: V(4 nodes) = f x V(2 nodes). For Allgather and Alltoall the
    data each node receives over the network grows with (nodes - 1), so
    3x; latency-bound algorithms (ring, linear) grow with the rank count,
    so about 2x; TCP may do worse under many-to-many load. We report
    f = 2 (low), 3 (mid) and 4 (high).
  * 1 node: shared memory only. V(1 node) = g x V(2 nodes, IB) with
    g = 0.5 (low), 0.75 (mid), 1.0 (high).
  * two_proc at 2 ranks (1 node x PPN 2) is costed like the default.

Usage:
  py analysis/estimate_sweep.py --launches data/p2_pilot_launches.csv \
     --coll data/p2_pilot_coll.csv
"""
import argparse
import csv
import math
import statistics as st
from collections import defaultdict

ALGS = {"allgather": [1, 2, 3, 4, 5, 6], "alltoall": [1, 2, 3, 4, 5]}
TWO_PROC = {"allgather": 6, "alltoall": 5}
NODE_F = {"low": 2.0, "mid": 3.0, "high": 4.0}
ONE_NODE_G = {"low": 0.5, "mid": 0.75, "high": 1.0}


def valid_algs(coll, nprocs):
    out = [0]
    for a in ALGS[coll]:
        if a == TWO_PROC[coll] and nprocs != 2:
            continue
        out.append(a)
    return out


def load(path):
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--launches", required=True)
    ap.add_argument("--coll", required=True)
    ap.add_argument("--repeats", type=int, default=3)
    ap.add_argument("--large", type=int, default=262144,
                    help="the 'drop sizes above this' cut (bytes)")
    a = ap.parse_args()

    launches = [r for r in load(a.launches) if r["status"] == "ok"
                and r["bench"] in ALGS and r["tag"] in ("pilot", "calib")]
    coll = load(a.coll)

    # Timed-loop seconds per launch, and the share above --large and above 8 KB.
    key = lambda r: (r["job_id"], r["timestamp"], r["transport"],
                     r.get("collective", r.get("bench")), r["algorithm_id"],
                     r["nodes"], r["ppn"], r["repeat_id"])
    loop = defaultdict(float)
    loop_big = defaultdict(float)
    loop_8k = defaultdict(float)
    for r in coll:
        it = float(r["iters"])
        s = 1.1 * it * float(r["avg_us"]) * 1e-6
        k = key(r)
        loop[k] += s
        if int(r["msg_bytes"]) > a.large:
            loop_big[k] += s
        if int(r["msg_bytes"]) > 8192:
            loop_8k[k] += s

    overhead = [float(r["secs"]) - loop[key(r)] for r in launches if key(r) in loop]
    T0 = st.median(overhead)

    # Measured V (median over repeats) and size shares at 2 nodes.
    V = defaultdict(list)
    share_big = defaultdict(list)
    share_8k = defaultdict(list)
    for r in launches:
        k = key(r)
        c = (r["transport"], r["bench"], int(r["algorithm_id"]), int(r["ppn"]))
        V[c].append(max(float(r["secs"]) - T0, 0.0))
        if loop.get(k):
            share_big[c].append(loop_big[k] / loop[k])
            share_8k[c].append(loop_8k[k] / loop[k])
    V = {c: st.median(v) for c, v in V.items()}
    share_big = {c: st.median(v) for c, v in share_big.items()}
    share_8k = {c: st.median(v) for c, v in share_8k.items()}

    def v2(tr, coll_, alg, ppn):
        """V at 2 nodes for any PPN, from the PPN 4 and 16 measurements."""
        v4, v16 = V.get((tr, coll_, alg, 4)), V.get((tr, coll_, alg, 16))
        if v4 is None or v16 is None:
            raise KeyError("no measurement for %s %s alg %d" % (tr, coll_, alg))
        if ppn == 4:
            return v4
        if ppn == 16:
            return v16
        b = math.log(max(v16, 1e-3) / max(v4, 1e-3)) / math.log(4.0)
        return v4 * (ppn / 4.0) ** b

    def sh(table, tr, coll_, alg, ppn):
        p = 4 if ppn <= 4 else 16
        return table.get((tr, coll_, alg, p), 0.0)

    grid = [("ib", 1), ("ib", 2), ("ib", 4), ("ipoib", 2), ("ipoib", 4)]
    ppns = [2, 4, 8, 16]
    print("T0 (fixed cost per mpirun launch) = %.1f s, median over %d launches"
          % (T0, len(overhead)))
    print()
    totals = {}
    for case in ("low", "mid", "high"):
        rows = defaultdict(lambda: [0, 0.0, 0.0, 0.0])  # launches, secs, secs>large, secs>8K
        for tr, n in grid:
            for coll_ in ALGS:
                for p in ppns:
                    for alg in valid_algs(coll_, n * p):
                        alg_m = 0 if alg == TWO_PROC[coll_] else alg
                        tr_m = "ib" if n == 1 else tr
                        v = v2(tr_m, coll_, alg_m, p)
                        if n == 4:
                            v *= NODE_F[case]
                        elif n == 1:
                            v *= ONE_NODE_G[case]
                        t = (T0 + v) * a.repeats
                        r = rows[(tr, n, p)]
                        r[0] += a.repeats
                        r[1] += t
                        r[2] += v * sh(share_big, tr_m, coll_, alg_m, p) * a.repeats
                        r[3] += v * sh(share_8k, tr_m, coll_, alg_m, p) * a.repeats
        totals[case] = rows

    print("Full grid (CLAUDE.md 7.4): IB nodes 1/2/4, IPoIB nodes 2/4, PPN 2/4/8/16,")
    print("both collectives, every valid algorithm + default, %d repeats, 1 B..1 MiB." % a.repeats)
    print()
    print("%-6s %5s %4s %8s %9s %9s %9s" % ("trans", "nodes", "ppn", "launches",
                                            "low[h]", "mid[h]", "high[h]"))
    for k in sorted(totals["mid"]):
        print("%-6s %5d %4d %8d %9.2f %9.2f %9.2f" % (
            k[0], k[1], k[2], totals["mid"][k][0],
            totals["low"][k][1] / 3600, totals["mid"][k][1] / 3600,
            totals["high"][k][1] / 3600))

    def summary(rows, keep=lambda k: True, rep_scale=1.0, drop_big=False, half_large_iters=False):
        s = 0.0
        for k, (nl, t, tbig, t8k) in rows.items():
            if not keep(k):
                continue
            x = t
            if drop_big:
                x -= tbig
            if half_large_iters:
                x -= 0.5 * t8k
            s += x * rep_scale
        return s / 3600

    print()
    print("%-58s %7s %7s %7s" % ("scenario (cumulative cuts in CLAUDE.md order)", "low[h]", "mid[h]", "high[h]"))
    sc = [
        ("full grid, 3 repeats", {}),
        ("cut 1: repeats 3 -> 2", {"rep_scale": 2 / 3}),
        ("cut 2: + drop PPN 16", {"rep_scale": 2 / 3, "keep": lambda k: k[2] != 16}),
        ("cut 3: + drop sizes > 256 KB",
         {"rep_scale": 2 / 3, "keep": lambda k: k[2] != 16, "drop_big": True}),
        ("alt: 3 repeats, all sizes, large-msg iterations 100 -> 50",
         {"half_large_iters": True}),
        ("alt: 2 repeats, all PPN, sizes <= 256 KB",
         {"rep_scale": 2 / 3, "drop_big": True}),
        ("alt: 3 repeats, all PPN, sizes <= 256 KB", {"drop_big": True}),
    ]
    for name, kw in sc:
        print("%-58s %7.2f %7.2f %7.2f" % (name, summary(totals["low"], **kw),
                                           summary(totals["mid"], **kw),
                                           summary(totals["high"], **kw)))
    print()
    print("By transport (mid case, full grid): IB %.2f h, IPoIB %.2f h"
          % (summary(totals["mid"], keep=lambda k: k[0] == "ib"),
             summary(totals["mid"], keep=lambda k: k[0] == "ipoib")))


if __name__ == "__main__":
    main()
