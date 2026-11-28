"""Measured 4-node / 2-node launch-time factor (IB), to check the sweep estimate.

estimate_sweep.py assumed that the timed part of a launch grows by a factor
f = 2 (low), 3 (mid) or 4 (high) from 2 to 4 nodes. This compares, per
(collective, algorithm, PPN), the median launch time at 4 nodes (Phase 3
ledger, job S3) with the 2-node Phase 2 launch (pilot + calibration), after
taking off the fixed per-launch cost T0 = 1.3 s (data/p2_estimate.txt).

Usage: py analysis/p3_node_factor.py [--ledger data/sweep_ib_ledger.csv]
"""
import argparse
import csv
import statistics as st
from collections import defaultdict

T0 = 1.3

ap = argparse.ArgumentParser()
ap.add_argument("--ledger", default="data/sweep_ib_ledger.csv")
ap.add_argument("--p2", default="data/p2_pilot_launches.csv")
a = ap.parse_args()

two = defaultdict(list)
for r in csv.DictReader(open(a.p2)):
    if r["status"] == "ok" and r["tag"] in ("pilot", "calib") and r["transport"] == "ib":
        two[(r["bench"], r["algorithm_id"], r["ppn"])].append(float(r["secs"]))
four = defaultdict(list)
tot4 = n4 = 0
for r in csv.DictReader(open(a.ledger)):
    tr, b, alg, n, p, rep = r["key"].split(":")
    if r["status"] == "ok" and n == "4":
        four[(b, alg, p)].append(float(r["secs"]))
        tot4 += float(r["secs"])
        n4 += 1
rat = defaultdict(list)
print("%-9s %4s %4s %8s %8s %7s" % ("coll", "alg", "ppn", "2n[s]", "4n[s]", "factor"))
for k, v in sorted(four.items()):
    if k in two:
        f = (st.median(v) - T0) / max(st.median(two[k]) - T0, 0.05)
        rat[(k[0], k[2])].append(f)
        print("%-9s %4s %4s %8.1f %8.1f %7.2f" % (k[0], k[1], k[2], st.median(two[k]), st.median(v), f))
print()
for k, v in sorted(rat.items()):
    print("%-9s ppn %2s: factor median %.2f, min %.2f, max %.2f (over %d algorithms)"
          % (k[0], k[1], st.median(v), min(v), max(v), len(v)))
print("\n4-node IB launches in ledger: %d, total launch time %.0f s (%.2f h)" % (n4, tot4, tot4 / 3600))
