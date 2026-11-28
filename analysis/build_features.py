"""Collect the hardware-feature lines from job logs into data/features.json.

cluster/features/extract_features.sh prints, on every host of a job and
once per transport the job ran it under,

    ### FEAT host=compute01 transport=ib cpu_max_mhz=3100.0000

This script gathers those lines from any number of job logs (the Phase 3
test job runs it under both transports; every sweep job runs it under its
own transport) and writes one JSON file with:

  pml_mpi_features   the 11 PML-MPI hardware features, how each is read here
  per_node           host -> transport -> the 11 features + extra details,
                     and every run's STREAM-style triad bandwidth
  transport_check    per host: are the 10 static features identical under IB
                     and IPoIB? (memory bandwidth is measured, so it is
                     compared as a relative difference instead)
  cluster_view       each feature's value if every node agrees, else per node
                     (what a PML-MPI model would be fed for this cluster)
  not_measured       features with no value, and why

Usage:
  py analysis/build_features.py data/raw/32973_p3_test.log [more logs] --out data/features.json
"""
import argparse
import json
import os
import re
import statistics as st
from collections import OrderedDict, defaultdict

FEAT = re.compile(r"^### FEAT host=(\S+) transport=(\S+) ([A-Za-z0-9_]+)=(.*)$")
JOBLINE = re.compile(r"^### JOB job=(\S+)")

# PML-MPI's 11 hardware features (Han et al. 2024, Sec. III) -> our key, source
FEATURES = OrderedDict([
    ("cpu_max_clock", ("cpu_max_mhz", "lscpu 'CPU max MHz'", "MHz")),
    ("l3_cache", ("l3_cache", "lscpu 'L3 cache' (per socket)", "")),
    ("memory_bandwidth", ("mem_bw_triad_mbs",
                          "STREAM-style triad, our own kernel cluster/features/stream_lite.c, "
                          "one thread per physical core, best of 19 timed runs", "MB/s (1e6 B/s)")),
    ("cores", ("cores", "lscpu sockets x cores per socket", "")),
    ("threads", ("threads", "lscpu 'CPU(s)'", "")),
    ("sockets", ("sockets", "lscpu 'Socket(s)'", "")),
    ("numa_nodes", ("numa_nodes", "lscpu 'NUMA node(s)' (numactl not installed)", "")),
    ("pcie_lanes", ("pcie_lanes", "sysfs current_link_width, else lspci -vv LnkSta", "")),
    ("pcie_version", ("pcie_version", "sysfs current_link_speed, else lspci -vv LnkSta", "")),
    ("hca_link_speed", ("hca_link_speed", "ibv_devinfo -v active_speed (per lane)", "")),
    ("hca_link_width", ("hca_link_width", "ibv_devinfo -v active_width", "")),
])
MEASURED = {"mem_bw_triad_mbs"}
STATIC = [v[0] for v in FEATURES.values() if v[0] not in MEASURED]


def num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("logs", nargs="+")
    ap.add_argument("--out", default="data/features.json")
    a = ap.parse_args()

    # runs[(host, transport)] = list of {key: value} (one per job that ran it)
    runs = defaultdict(list)
    sources = []
    for p in a.logs:
        job = None
        cur = {}
        with open(p, encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.rstrip("\n")
                m = JOBLINE.match(line)
                if m:
                    job = m.group(1)
                m = FEAT.match(line)
                if not m:
                    continue
                host, tr, k, v = m.groups()
                v = re.sub(r"_*\t[\t_]*", "_", v.strip()).strip("_\t ")  # job 32973 kept tabs
                d = cur.setdefault((host, tr), {"_job": job})
                d[k] = v
                if k == "done":
                    runs[(host, tr)].append(cur.pop((host, tr)))
        for key, d in cur.items():  # a run without its "done" line
            d["_incomplete"] = True
            runs[key].append(d)
        sources.append({"log": os.path.basename(p).replace("\\", "/"), "job": job})

    per_node = OrderedDict()
    for (host, tr) in sorted(runs):
        rs = runs[(host, tr)]
        last = rs[-1]
        feats = OrderedDict((name, last.get(key)) for name, (key, _, _) in FEATURES.items())
        extra = OrderedDict((k, v) for k, v in sorted(last.items())
                            if not k.startswith("_") and k not in {v_[0] for v_ in FEATURES.values()}
                            and k != "done")
        static_same = all(all(r.get(k) == last.get(k) for k in STATIC) for r in rs)
        per_node.setdefault(host, OrderedDict())[tr] = OrderedDict([
            ("features", feats),
            ("extra", extra),
            ("runs", [OrderedDict([("job", r.get("_job")),
                                   ("mem_bw_triad_mbs", num(r.get("mem_bw_triad_mbs"))),
                                   ("stream_triad_runs_mbs", r.get("stream_triad_runs_mbs",
                                                                   r.get("mem_bw_triad_mbs"))),
                                   ("complete", not r.get("_incomplete", False))]) for r in rs]),
            ("static_features_same_in_every_run", static_same),
        ])

    transport_check = OrderedDict()
    for host, by_tr in per_node.items():
        if not ("ib" in by_tr and "ipoib" in by_tr):
            continue
        fi, fp = by_tr["ib"]["features"], by_tr["ipoib"]["features"]
        differing = [n for n, (k, _, _) in FEATURES.items() if k not in MEASURED and fi[n] != fp[n]]
        bw_i = [r["mem_bw_triad_mbs"] for r in by_tr["ib"]["runs"] if r["mem_bw_triad_mbs"]]
        bw_p = [r["mem_bw_triad_mbs"] for r in by_tr["ipoib"]["runs"] if r["mem_bw_triad_mbs"]]
        bw = OrderedDict([("ib_median", st.median(bw_i) if bw_i else None),
                          ("ipoib_median", st.median(bw_p) if bw_p else None)])
        if bw_i and bw_p:
            bw["relative_difference"] = round(abs(bw["ib_median"] - bw["ipoib_median"])
                                              / max(bw["ib_median"], bw["ipoib_median"]), 4)
        transport_check[host] = OrderedDict([
            ("static_features_identical", not differing),
            ("differing", differing),
            ("memory_bandwidth", bw),
            ("btl_seen_by_script", OrderedDict([("ib", by_tr["ib"]["extra"].get("mca_btl")),
                                                ("ipoib", by_tr["ipoib"]["extra"].get("mca_btl"))])),
        ])

    cluster_view = OrderedDict()
    not_measured = OrderedDict()
    for name, (key, _, _) in FEATURES.items():
        vals = OrderedDict()
        for host, by_tr in per_node.items():
            for tr, d in by_tr.items():
                vals.setdefault(host, d["features"][name])
        if key in MEASURED:
            # per node: median over every run on that node, whatever the transport
            vals = OrderedDict()
            for host, by_tr in per_node.items():
                xs = [r[key] for d in by_tr.values() for r in d["runs"] if r.get(key)]
                vals[host] = OrderedDict([("median", st.median(xs) if xs else "not_measured"),
                                          ("min", min(xs) if xs else None),
                                          ("max", max(xs) if xs else None),
                                          ("runs", len(xs))])
            xs = [v["median"] for v in vals.values() if v["median"] != "not_measured"]
            cluster_view[name] = OrderedDict([
                ("median_over_nodes", st.median(xs) if xs else "not_measured"),
                ("per_node", vals)])
        elif len(set(vals.values())) == 1:
            cluster_view[name] = next(iter(vals.values()))
        else:
            cluster_view[name] = OrderedDict([("differs_between_nodes", True), ("per_node", vals)])
        if any(v == "not_measured" for v in vals.values()):
            reasons = set()
            for (host, tr), rs in runs.items():
                r = rs[-1].get(key + "_reason")
                if r:
                    reasons.add(r.replace("_", " "))
            not_measured[name] = sorted(reasons)

    out = OrderedDict([
        ("description", "PML-MPI's 11 hardware features on the NHPC cluster, read inside PBS jobs by "
                        "cluster/features/extract_features.sh, once per transport (IB = openib BTL, "
                        "IPoIB = tcp BTL on ib0). Values are as the commands print them "
                        "(spaces replaced by _)."),
        ("generated_by", "py analysis/build_features.py " + " ".join(
            os.path.basename(p) for p in a.logs)),
        ("sources", sources),
        ("pml_mpi_features", OrderedDict((n, OrderedDict([("key", k), ("source", s), ("unit", u)]))
                                         for n, (k, s, u) in FEATURES.items())),
        ("cluster_view", cluster_view),
        ("transport_check", transport_check),
        ("not_measured", not_measured),
        ("per_node", per_node),
    ])
    with open(a.out, "w", newline="\n") as f:
        json.dump(out, f, indent=2)
        f.write("\n")
    print("%s: %d host(s), %d host/transport run group(s)" % (a.out, len(per_node), len(runs)))
    for host, c in transport_check.items():
        print("  %s: static features identical under IB and IPoIB: %s%s; triad MB/s ib %s, ipoib %s" % (
            host, c["static_features_identical"],
            "" if not c["differing"] else " (differ: %s)" % ",".join(c["differing"]),
            c["memory_bandwidth"]["ib_median"], c["memory_bandwidth"]["ipoib_median"]))


if __name__ == "__main__":
    main()
