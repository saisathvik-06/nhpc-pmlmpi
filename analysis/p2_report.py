"""Phase 2 summary tables, computed only from the CSVs in data/.

Prints:
  1. Transport table: osu_latency / osu_bw medians (3 runs) for IB, IPoIB
     and the library default (no BTL flags), plus IPoIB/IB ratios.
  2. openib start-up failures with and without cluster/initfix.
  3. A/B check: timings with and without the initfix preload.
  4. Forced-algorithm check: median Allgather latency per algorithm at
     2 nodes x PPN 4 (pilot), and how far each forced algorithm is from
     the default.
  5. Pilot wall time.

Usage (from the repo root):  py analysis/p2_report.py
"""
import csv
import statistics as st
from collections import defaultdict

D = "data/"


def load(name):
    with open(D + name, newline="") as f:
        return list(csv.DictReader(f))


def med(xs):
    return st.median(xs) if xs else float("nan")


def transport_table():
    rows = load("p2_pt2pt.csv")
    v = defaultdict(list)
    for r in rows:
        v[(r["benchmark"], r["transport"], int(r["msg_bytes"]))].append(float(r["value"]))
    print("1. Transport check (compute01-compute02, 1 rank per node, median of 3 runs)")
    print("%-22s %10s %10s %10s %12s" % ("", "IB", "IPoIB", "default", "IPoIB/IB"))
    for bench, size, label in [("latency", 1, "latency 1 B [us]"),
                               ("latency", 8, "latency 8 B [us]"),
                               ("latency", 1024, "latency 1 KiB [us]"),
                               ("latency", 65536, "latency 64 KiB [us]"),
                               ("latency", 1048576, "latency 1 MiB [us]"),
                               ("bw", 65536, "bw 64 KiB [MB/s]"),
                               ("bw", 1048576, "bw 1 MiB [MB/s]"),
                               ("bw", 4194304, "bw 4 MiB [MB/s]")]:
        ib, ip, de = (med(v[(bench, t, size)]) for t in ("ib", "ipoib", "default"))
        print("%-22s %10.2f %10.2f %10.2f %11.2fx" % (label, ib, ip, de, ip / ib))
    # run-to-run spread of IPoIB bandwidth at large sizes
    spreads = []
    for (b, t, s), xs in v.items():
        if b == "bw" and t == "ipoib" and s >= 65536:
            spreads.append((max(xs) - min(xs)) / med(xs))
    print("IPoIB bw, sizes >= 64 KiB: (max-min)/median over the 3 runs = %.0f%% median, %.0f%% worst"
          % (100 * med(spreads), 100 * max(spreads)))
    print()


def initfix_table():
    rows = load("p2_pilot_launches.csv")
    print("2. openib start-up failure (32 ranks = 2 nodes x 16, small sizes, no retries)")
    for tag in ("fix_off", "fix_on"):
        rs = [r for r in rows if r["tag"] == tag]
        bad = [r for r in rs if r["status"] != "ok"]
        sig = [r for r in bad if "comp_mask" in r["note"] or "device attributes" in r["note"]]
        print("  %-8s launches %2d, failed %2d (openib start-up error: %d)"
              % (tag, len(rs), len(bad), len(sig)))
    retr = [r for r in rows if r["tag"] in ("pilot", "calib") and r["attempt"] != "1"]
    print("  pilot+calib launches that needed a retry (initfix on): %d" % len(retr))
    print()


def ab_table():
    off = load("p2_ab_off_coll.csv")
    on = load("p2_ab_on_coll.csv")
    t = defaultdict(lambda: ([], []))
    for i, rs in enumerate((off, on)):
        for r in rs:
            t[(r["collective"], r["algorithm_name"], int(r["msg_bytes"]))][i].append(float(r["avg_us"]))
    print("3. Does the initfix preload change timings? (2x4, IB, 3 launches each, medians)")
    by = defaultdict(list)
    for (c, a, s), (xo, xn) in sorted(t.items()):
        if xo and xn:
            by[(c, a)].append((s, med(xn) / med(xo), len(xo), len(xn)))
    for (c, a), lst in by.items():
        ratios = [x[1] for x in lst]
        print("  %-9s %-15s on/off ratio over %2d sizes: median %.3f, min %.3f, max %.3f (n=%d/%d)"
              % (c, a, len(lst), med(ratios), min(ratios), max(ratios), lst[0][2], lst[0][3]))
    print()


def forced_table():
    rows = [r for r in load("p2_pilot_coll.csv")
            if r["collective"] == "allgather" and r["transport"] == "ib"
            and r["nodes"] == "2" and r["ppn"] == "4"]
    pilot_ts = {r["timestamp"] for r in load("p2_pilot_launches.csv") if r["tag"] == "pilot"}
    rows = [r for r in rows if r["timestamp"] in pilot_ts]
    v = defaultdict(list)
    for r in rows:
        v[(r["algorithm_name"], int(r["msg_bytes"]))].append(float(r["avg_us"]))
    algs = ["default", "linear", "bruck", "recursive_doubling", "ring", "neighbor"]
    sizes = sorted({s for (_, s) in v})
    print("4. Allgather, 2 nodes x PPN 4, IB: median avg latency [us] over 3 repeats (pilot)")
    print("%8s " % "bytes" + " ".join("%10s" % a[:10] for a in algs) + "   best")
    for s in sizes:
        m = {a: med(v[(a, s)]) for a in algs}
        best = min(m, key=m.get)
        print("%8d " % s + " ".join("%10.2f" % m[a] for a in algs) + "   " + best)
    print("  forced vs default, |t_alg/t_default - 1| over all sizes:")
    for a in algs[1:]:
        d = [abs(med(v[(a, s)]) / med(v[("default", s)]) - 1) for s in sizes]
        print("    %-19s median %5.1f%%, max %6.1f%%" % (a, 100 * med(d), 100 * max(d)))
    spread = sorted((max(x) - min(x)) / med(x) for x in v.values() if len(x) >= 2)
    print("  run-to-run spread (max-min)/median over the 3 repeats, %d (alg, size) cells:"
          " median %.1f%%, 90th percentile %.1f%%, max %.1f%%"
          % (len(spread), 100 * med(spread), 100 * spread[int(0.9 * (len(spread) - 1))],
             100 * spread[-1]))
    print()


def pilot_time():
    rows = load("p2_pilot_launches.csv")
    for tag in ("pilot", "calib"):
        rs = [r for r in rows if r["tag"] == tag]
        secs = sum(float(r["secs"]) for r in rs if r["secs"])
        ok = sum(1 for r in rs if r["status"] == "ok")
        print("5. %-5s: %d launches (%d ok), sum of mpirun wall times %.1f s = %.1f min"
              % (tag, len(rs), ok, secs, secs / 60))


if __name__ == "__main__":
    transport_table()
    initfix_table()
    ab_table()
    forced_table()
    pilot_time()
