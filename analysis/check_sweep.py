"""Check a finished Phase 3 sweep job: failures, missing launches, missing rows.

Run on the laptop after copying the job's files back (see STATUS.md /
cluster/README.md for the scp lines). It reads

  --plan      the job's plan file(s) (cluster/plans/s*.txt): what should exist
  --csv       the transport CSV(s) written by run_sweep (data/sweep_<tr>.csv)
  --ledger    the matching ledger(s) (data/sweep_<tr>_ledger.csv)
  --log       the job log(s) (data/raw/<jobnum>_<stem>.log), optional
  --out/--err the qsub wrapper's .out/.err files, optional

and reports:

  1. plan coverage: every planned launch key is "ok" in the ledger, or it is
     listed as failed (with status and exit code) or missing (never finished,
     e.g. cut off by the walltime: submit the job again to resume);
  2. CSV integrity: every row has the 16 fields of CLAUDE.md 7.5; every ok
     launch has exactly the 21 sizes 1 B..1 MiB once; no duplicate rows; no
     rows without an ok ledger line and no ok ledger line without rows;
  3. log cross-check: re-parsing the raw OMB output in the log (parse_omb.py)
     gives the same rows, value for value, as the CSV for this job;
  4. job end: the log reached JOB_END (a job killed by PBS does not), the
     SWEEP_END / FEATURES_END lines, and anything in the .err file;
  5. hosts used (HT nodes flagged).

Exit code 0 if there is nothing to fix, 1 otherwise.

Usage:
  py analysis/check_sweep.py --plan cluster/plans/s2_ib_n2.txt \
     --csv data/sweep_ib.csv --ledger data/sweep_ib_ledger.csv \
     --log data/raw/32980_s2_ib_n2.log --out data/raw/32980.out --err data/raw/32980.err
"""
import argparse
import csv
import os
import re
import sys
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import parse_omb  # noqa: E402

SIZES = [2 ** i for i in range(21)]  # 1 B .. 1 MiB
HEADER = parse_omb.COLL_HEADER
HT_NODES = {"compute00", "compute05", "compute07"}
# .err lines that are known noise, not failures
ERR_NOISE = [re.compile(p) for p in (r"post-quantum", r"store now, decrypt later",
                                     r"openssh\.com/pq", r"^\s*$")]


def plan_keys(paths):
    keys = []
    for p in paths:
        with open(p) as f:
            for line in f:
                t = line.split()
                if not t or t[0].startswith("#"):
                    continue
                keys.append(":".join(t[:6]))
    return keys


def row_key(r):
    return "%s:%s:%s:%s:%s:%s" % (r["transport"], r["collective"], r["algorithm_id"],
                                  r["nodes"], r["ppn"], r["repeat_id"])


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--plan", nargs="+", required=True)
    ap.add_argument("--csv", nargs="+", required=True)
    ap.add_argument("--ledger", nargs="+", required=True)
    ap.add_argument("--log", nargs="*", default=[])
    ap.add_argument("--out")
    ap.add_argument("--err")
    a = ap.parse_args()
    problems = []

    planned = plan_keys(a.plan)
    plan_set = set(planned)
    print("plan: %d launches in %s" % (len(planned), ", ".join(a.plan)))
    if len(plan_set) != len(planned):
        problems.append("plan has duplicate keys")

    # ---- ledger -----------------------------------------------------------
    led = defaultdict(list)
    for p in a.ledger:
        with open(p, newline="") as f:
            for r in csv.DictReader(f):
                led[r["key"]].append(r)
    ok_keys = {k for k, rs in led.items() if any(r["status"] == "ok" for r in rs)}
    print("\n1. plan coverage")
    done = [k for k in planned if k in ok_keys]
    failed = [k for k in planned if k not in ok_keys and k in led]
    missing = [k for k in planned if k not in led]
    print("   ok %d, failed %d, missing %d (of %d)" % (len(done), len(failed), len(missing), len(planned)))
    for k in failed:
        for r in led[k]:
            print("   FAILED %s status=%s rc=%s rows=%s secs=%s job=%s" % (
                k, r["status"], r["rc"], r["rows"], r["secs"], r["job_id"]))
    for k in missing[:20]:
        print("   MISSING %s" % k)
    if len(missing) > 20:
        print("   ... and %d more missing" % (len(missing) - 20))
    if failed:
        problems.append("%d planned launches failed" % len(failed))
    if missing:
        problems.append("%d planned launches missing (resubmit the job to resume)" % len(missing))
    retried_ok = [k for k in done if len(led[k]) > 1]
    if retried_ok:
        print("   (%d launches needed more than one job-level try, now ok)" % len(retried_ok))

    # ---- CSV --------------------------------------------------------------
    print("\n2. CSV integrity")
    rows = []
    for p in a.csv:
        with open(p, newline="") as f:
            rd = csv.reader(f)
            head = next(rd)
            if head != HEADER:
                problems.append("%s: header differs from CLAUDE.md 7.5" % p)
            for i, t in enumerate(rd, start=2):
                if len(t) != len(HEADER):
                    problems.append("%s line %d has %d fields" % (p, i, len(t)))
                    continue
                rows.append(dict(zip(HEADER, t)))
    by_key = defaultdict(list)
    for r in rows:
        by_key[row_key(r)].append(r)
    mine = {k: v for k, v in by_key.items() if k in plan_set}
    bad_sizes = []
    for k, rs in mine.items():
        sizes = Counter(int(r["msg_bytes"]) for r in rs)
        if sorted(sizes) != SIZES or any(c != 1 for c in sizes.values()):
            bad_sizes.append((k, len(rs), sorted(c for c in sizes.values() if c != 1)))
    dup = sum(1 for k, rs in mine.items()
              for s, c in Counter(r["msg_bytes"] for r in rs).items() if c > 1)
    orphans = [k for k in mine if k not in ok_keys]
    no_rows = [k for k in done if k not in mine]
    print("   rows for this plan: %d (expected %d = %d ok launches x 21)" % (
        sum(len(v) for v in mine.values()), 21 * len(done), len(done)))
    print("   launches with wrong sizes/row count: %d, duplicated sizes: %d, "
          "rows without ok ledger line: %d, ok launches without rows: %d" % (
              len(bad_sizes), dup, len(orphans), len(no_rows)))
    for k, n, extra in bad_sizes[:10]:
        print("   BAD %s: %d rows" % (k, n))
    for k in no_rows[:10]:
        print("   NO_ROWS %s" % k)
    if bad_sizes or dup or orphans or no_rows:
        problems.append("CSV integrity problems")
    neg = [r for r in rows if r["transport"] and float(r["avg_us"]) <= 0]
    if neg:
        problems.append("%d rows with avg_us <= 0" % len(neg))

    # ---- log cross-check ---------------------------------------------------
    if a.log:
        print("\n3. log cross-check (raw OMB output vs CSV)")
        log_rows = {}
        jobs_in_log = set()
        for p in a.log:
            for meta, lrows, other, end in parse_omb.blocks(p):
                k = "%s:%s:%s:%s:%s:%s" % (meta.get("transport"), meta.get("bench"),
                                           meta.get("alg_id"), meta.get("nodes"),
                                           meta.get("ppn"), meta.get("repeat"))
                if k not in plan_set or end.get("rc") != "0":
                    continue
                jobs_in_log.add(meta.get("job"))
                log_rows[(k, meta.get("job"))] = {n[0]: n[1] for n, _ in lrows}
        mism = 0
        checked = 0
        for (k, job), vals in log_rows.items():
            csv_vals = {r["msg_bytes"]: r["avg_us"] for r in mine.get(k, []) if r["job_id"] == job}
            if not csv_vals:
                continue  # e.g. a launch with the wrong row count: in the log, not in the CSV
            checked += 1
            if csv_vals != vals:
                mism += 1
                print("   MISMATCH %s job %s" % (k, job))
        print("   %d launches compared, %d mismatches (jobs in log: %s)" % (
            checked, mism, ",".join(sorted(jobs_in_log))))
        if mism:
            problems.append("%d launches differ between log and CSV" % mism)

        print("\n4. job end")
        for p in a.log:
            with open(p, encoding="utf-8", errors="replace") as f:
                text = f.read()
            for ln in text.splitlines():
                if ln.startswith(("### JOB ", "### SWEEP_END", "### FEATURES_END", "### JOB_END",
                                  "### LOCK_BROKEN", "### BINDINGS_END", "### SKIP")):
                    print("   " + ln[:200])
            if "### JOB_END" not in text:
                if missing or failed or p == a.log[-1]:
                    problems.append("%s has no JOB_END: the job was killed before it finished" % p)
                else:  # an earlier, interrupted job whose plan a later job completed
                    print("   note: %s has no JOB_END (interrupted; a later job resumed it)" % p)
            nretry = text.count("### RETRY reason=openib_init_failure")
            print("   openib start-up retries: %d" % nretry)
    if a.err:
        with open(a.err, encoding="utf-8", errors="replace") as f:
            errs = [ln.rstrip() for ln in f if not any(p.search(ln) for p in ERR_NOISE)]
        print("   .err: %d line(s) after removing known ssh noise" % len(errs))
        for ln in errs[:15]:
            print("     " + ln[:200])
        if errs:
            problems.append(".err is not empty")
    if a.out:
        with open(a.out, encoding="utf-8", errors="replace") as f:
            out = f.read()
        for pat in ("PBS: job killed", "walltime", "Killed", "=>> PBS"):
            if pat in out:
                problems.append(".out mentions '%s'" % pat)
                print("   .out mentions '%s'" % pat)

    # ---- hosts -------------------------------------------------------------
    print("\n5. hosts")
    hosts = Counter(r["hosts"] for k, rs in mine.items() for r in rs[:1])
    for h, n in hosts.items():
        ht = sorted(set(h.split("+")) & HT_NODES)
        print("   %s: %d launches%s" % (h, n, ("  (HT node: %s)" % ",".join(ht)) if ht else ""))

    print("\nRESULT: %s" % ("OK" if not problems else "PROBLEMS"))
    for p in problems:
        print("  - " + p)
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
