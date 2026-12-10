"""demo_table.py: the side-by-side table for the video demo (final-day task D).

One configuration only: IB Alltoall on 2 nodes x 8 processes per node
(16 ranks), message sizes 1 B to 8 KiB. It compares Open MPI 2.1.1's default
with our tuned rules file (table (a), RF out-of-fold choices,
cluster/rules/oof/ib_n2_p8.rules).

Two sources, same table:
  py demo/demo_table.py --log demo/out/<job>_demo.log   live run (run_demo.ps1 calls this)
  py demo/show_saved.py                                  saved validation run, job 35597

Time of a variant at a size = median over its repeats of OMB's avg_us
(the same statistic as the sweep and the validation). Speedup =
t(default) / t(tuned). Algorithm names: the default's comes from Open MPI's
fixed decision rule (verified in the source, data/ompi_default_rules.txt);
the tuned one is read out of the rules file with the same parser/lookup that
checked all 56 rules files (analysis/make_rules.py).
"""
import argparse
import csv
import os
import re
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "analysis"))
import parse_omb  # noqa: E402  (the parser used for every sweep log)
from make_rules import read_rules, lookup, ALG_NAME  # noqa: E402

TRANSPORT, COLL, NODES, PPN = "ib", "alltoall", 2, 8
NPROCS = NODES * PPN
MAX_BYTES = 8192
RULES_FILE = ROOT / "cluster" / "rules" / "oof" / f"{TRANSPORT}_n{NODES}_p{PPN}.rules"
VALID_CSV = ROOT / "data" / "p6v_ib.csv"
VALID_CONFIGS = ROOT / "data" / "p6_validation_configs.csv"
REPORT = ROOT / "data" / "p6_validation_report.txt"


def default_alg(msg):
    """Open MPI 2.1.1 fixed Alltoall rule (coll_tuned_decision_fixed.c 112-139),
    same as default_rule() in analysis/analyze.py."""
    if NPROCS == 2:
        return "two_proc"
    if msg < 200 and NPROCS > 12:
        return "modified_bruck"
    if msg < 3000:
        return "linear"
    return "pairwise"


def tuned_alg(msg):
    rules = read_rules(RULES_FILE.read_text())
    aid = lookup(rules, COLL, NPROCS, msg)
    return ALG_NAME[COLL].get(aid, "default") if aid else default_alg(msg)


def times_from_log(path):
    """{'default'|'tuned': {msg: [avg_us per repeat]}} from a demo job log."""
    out = {"default": {}, "tuned": {}}
    hosts = job = when = ""
    for meta, rows, _other, end in parse_omb.blocks(path):
        if meta.get("bench") != COLL or end.get("rc") != "0":
            continue
        var = {"0": "default", "oof": "tuned"}.get(meta.get("alg_id"))
        if var is None or meta.get("nprocs") != str(NPROCS):
            continue
        hosts, job, when = meta.get("hosts", ""), meta.get("job", ""), meta.get("ts", "")
        for nums, _words in rows:
            msg, avg = int(nums[0]), float(nums[1])
            if msg <= MAX_BYTES:
                out[var].setdefault(msg, []).append(avg)
    return out, hosts, job, when


def times_from_saved():
    """Same dict from the validation sweep (data/p6v_ib.csv, job 35597)."""
    out = {"default": {}, "tuned": {}}
    hosts = job = when = ""
    with open(VALID_CSV, newline="") as f:
        for r in csv.DictReader(f):
            if (r["collective"] != COLL or int(r["nodes"]) != NODES or int(r["ppn"]) != PPN
                    or int(r["msg_bytes"]) > MAX_BYTES):
                continue
            var = {"default": "default", "rules_oof": "tuned"}.get(r["algorithm_name"])
            if var is None:
                continue
            out[var].setdefault(int(r["msg_bytes"]), []).append(float(r["avg_us"]))
            hosts, job, when = r["hosts"], r["job_id"], r["timestamp"][:10]
    return out, hosts, job, when


def saved_speedups():
    """{msg: validation speedup} and the losses above MAX_BYTES, from the saved configs."""
    sp, losses = {}, []
    with open(VALID_CONFIGS, newline="") as f:
        for r in csv.DictReader(f):
            if (r["transport"] != TRANSPORT or r["collective"] != COLL
                    or int(r["nodes"]) != NODES or int(r["ppn"]) != PPN):
                continue
            m = int(r["msg_bytes"])
            ratio = float(r["m_default"]) / float(r["m_oof"])
            if m <= MAX_BYTES:
                sp[m] = ratio
            elif r["oof"] != r["default_rule"] and ratio < 0.95:
                losses.append((m, r["oof"], ratio))
    return sp, losses


def paper_means():
    """Mean measured speedups of table (a) over all layouts, from the report's summary."""
    out = {}
    pat = re.compile(r"^\s*(ib|ipoib)\s+(allgather|alltoall)\s+\(a\)\s+\d+\s+([+-][\d.]+)")
    for line in REPORT.read_text().splitlines():
        m = pat.match(line)
        if m:
            out[(m.group(1), m.group(2))] = m.group(3)
    return out


def size_label(b):
    return f"{b} B" if b < 1024 else f"{b // 1024} KiB"


def color(text, ratio, on):
    if not on:
        return text
    code = "32" if ratio >= 1.05 else ("31" if ratio <= 0.95 else "90")
    return f"\033[{code}m{text}\033[0m"


def print_table(times, hosts, job, when, title, compare=True):
    on = sys.stdout.isatty()
    if on and os.name == "nt":
        os.system("")  # switch on ANSI colours in a Windows console
    saved, losses = saved_speedups()
    sizes = sorted(set(times["default"]) & set(times["tuned"]))
    if not sizes:
        print("No complete data for the comparison (no default or no tuned launches).")
        return 1
    nrep = min(len(v) for d in times.values() for v in d.values())
    print()
    print(title)
    print(f"Job {job}, {hosts.replace('+', ' + ')}, {when}."
          f" Open MPI 2.1.1 over InfiniBand verbs.")
    print(f"MPI_Alltoall, {NODES} nodes x {PPN} processes = {NPROCS} processes."
          f" Microseconds per call, median of {nrep} runs.")
    print()
    head = (f"{'Size':>7}  {'Default alg.':<15}{'us':>8}   {'Tuned alg.':<15}{'us':>8}"
            f"  {'Speedup':>7}")
    if compare:
        head += f"  {'Validation':>10}"
    print(head)
    print("-" * len(head))
    ratios = []
    for m in sizes:
        td = statistics.median(times["default"][m])
        tt = statistics.median(times["tuned"][m])
        r = td / tt
        ratios.append(r)
        da, ta = default_alg(m), tuned_alg(m)
        shown = "same: " + ta if da == ta else ta
        sp = color(f"{r:6.2f}x", r, on)
        line = f"{size_label(m):>7}  {da:<15}{td:8.2f}   {shown:<15}{tt:8.2f}  {sp:>7}"
        if compare:
            line += f"  {saved[m]:9.2f}x" if m in saved else f"  {'-':>10}"
        print(line)
    print("-" * len(head))
    mean = 100 * (statistics.mean(ratios) - 1)
    fast = [r for r in ratios if r > 1.02]
    slow = [r for r in ratios if r < 0.98]
    print(f"Mean speedup over these {len(sizes)} sizes: {mean:+.1f}%. Faster at {len(fast)} sizes"
          + (f" ({min(fast):.2f}x to {max(fast):.2f}x)" if fast else "") + ",")
    print(f"within 2% at {len(ratios) - len(fast) - len(slow)}, slower by more than 2% at {len(slow)}"
          + (f" (down to {min(slow):.2f}x)." if slow else "."))
    if losses:
        txt = ", ".join(f"{size_label(m)} ({a}, {r:.2f}x)" for m, a, r in losses)
        print(f"Not shown: above 8 KiB the table lost in validation at {txt}.")
    pm = paper_means()
    if pm:
        print("This is ONE configuration. The paper reports means over all measured layouts")
        print(f"(1x2 to 4x8): IB Alltoall {pm.get(('ib', 'alltoall'), '?')}%, IPoIB Alltoall "
              f"{pm.get(('ipoib', 'alltoall'), '?')}% (data/p6_validation_report.txt).")
    print()
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--log", help="demo job log (live run); without it, the saved validation data")
    a = ap.parse_args()
    if a.log:
        times, hosts, job, when = times_from_log(a.log)
        title = "LIVE RUN: Open MPI default vs our tuned rules file"
        gate = [ln.split()[2][5:] for ln in open(a.log, errors="replace")
                if ln.startswith("### GATE host=") and "pmi_proxy=0 busy_procs=0 " in ln]
        if gate:
            title += f"\nClean check passed on {', '.join(gate)}: no stray processes."
        return print_table(times, hosts, job, when.split("T")[0], title)
    times, hosts, job, when = times_from_saved()
    title = "SAVED RESULT (validation run): Open MPI default vs our tuned rules file"
    return print_table(times, hosts, job, when, title, compare=False)


if __name__ == "__main__":
    sys.exit(main())
