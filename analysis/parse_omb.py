"""Turn benchmark job logs into CSV files.

Input: logs written by cluster/bench_lib.sh (results/<jobnum>_<name>.log on
the cluster, or the wrapper's ~/.pbs_route/output/<tag>.out, which holds a
copy). Each OMB launch in a log looks like

    ### BEGIN ts=... job=... tag=... hosts=a+b transport=ib bench=allgather
              alg_id=3 alg_name=recursive_doubling nodes=2 ppn=4 nprocs=8
              repeat=1 args=-f -m 1:1048576                    (one line)
    # OSU MPI Allgather Latency Test v7.5
    # Size       Avg Latency(us)   Min Latency(us)   Max Latency(us)  Iterations
    1                       3.21              2.98              3.40        1000
    ...
    ### END rc=0 secs=4.12

Outputs (each optional):
  --coll-csv    one row per message size per collective launch, exactly the
                schema of CLAUDE.md 7.5:
                timestamp,job_id,hosts,transport,collective,algorithm_id,
                algorithm_name,nodes,ppn,nprocs,msg_bytes,avg_us,min_us,max_us,
                iters,repeat_id
  --pt2pt-csv   one row per message size per osu_latency / osu_bw launch:
                timestamp,job_id,hosts,transport,benchmark,nodes,ppn,msg_bytes,
                value,unit,repeat_id          (unit = us for latency, MB/s for bw)
  --launch-csv  one row per launch (wall time, exit code, status), used for
                the sweep-time estimate and to spot failures.

Launches that failed (exit code != 0), timed out, or printed no data rows
are left out of the coll/pt2pt CSVs (use --keep-failed to keep their partial
rows); they always appear in the launch CSV with their status. Launches that
ran with OMB validation (-c) are also left out of the coll CSV, because the
extra checking changes the timing; --keep-validation keeps them.

Usage (laptop, from the repo root):
  py analysis/parse_omb.py data/raw/32801_p2_smoke.log \
     --coll-csv data/p2_smoke_coll.csv --pt2pt-csv data/p2_pt2pt.csv \
     --launch-csv data/p2_smoke_launches.csv
  Add --tag pilot to keep only the launches of one section of a job.

Works with Python 3.6+ (so it also runs on the cluster master).
"""
import argparse
import csv
import re
import sys

COLL_HEADER = ["timestamp", "job_id", "hosts", "transport", "collective",
               "algorithm_id", "algorithm_name", "nodes", "ppn", "nprocs",
               "msg_bytes", "avg_us", "min_us", "max_us", "iters", "repeat_id"]
PT2PT_HEADER = ["timestamp", "job_id", "hosts", "transport", "benchmark",
                "nodes", "ppn", "msg_bytes", "value", "unit", "repeat_id"]
LAUNCH_HEADER = ["timestamp", "job_id", "tag", "hosts", "transport", "bench",
                 "algorithm_id", "algorithm_name", "nodes", "ppn", "nprocs",
                 "repeat_id", "attempt", "initfix", "args", "rc", "secs", "rows",
                 "validation", "status", "note"]

COLLECTIVES = {"allgather", "alltoall"}
PT2PT_UNITS = {"latency": "us", "bw": "MB/s"}
NUM = re.compile(r"^-?\d+(\.\d+)?$")


def parse_begin(line):
    """'### BEGIN k=v k=v ... args=rest of line' -> dict."""
    body = line[len("### BEGIN"):].strip()
    args = ""
    if " args=" in " " + body:
        idx = (" " + body).index(" args=")
        args = (" " + body)[idx + len(" args="):].strip()
        body = (" " + body)[:idx].strip()
    meta = dict(tok.split("=", 1) for tok in body.split() if "=" in tok)
    meta["args"] = args
    return meta


def parse_data_row(line):
    """An OMB result line -> (numbers, trailing words) or None.

    Result lines start with an integer message size followed by numbers
    (avg [min max iters] for collectives with -f; one number for
    osu_latency / osu_bw). With -c OMB adds a Pass/Fail word.
    """
    toks = line.split()
    if len(toks) < 2 or not toks[0].isdigit():
        return None
    nums, words = [], []
    for t in toks:
        if not words and NUM.match(t):
            nums.append(t)
        else:
            words.append(t)
    if len(nums) < 2:
        return None
    return nums, words


def blocks(path):
    """Yield (meta, data_rows, other_lines, end_info) for each launch in a log."""
    meta, rows, other = None, [], []
    with open(path, encoding="utf-8", errors="replace") as f:
        for raw in f:
            line = raw.rstrip("\n")
            if line.startswith("### BEGIN"):
                if meta is not None:   # BEGIN without END: job was killed mid-launch
                    yield meta, rows, other, {"rc": "", "secs": ""}
                meta, rows, other = parse_begin(line), [], []
            elif line.startswith("### END") and meta is not None:
                end = dict(tok.split("=", 1) for tok in line[7:].split() if "=" in tok)
                yield meta, rows, other, end
                meta, rows, other = None, [], []
            elif meta is not None:
                r = parse_data_row(line)
                if r is not None:
                    rows.append(r)
                else:
                    other.append(line)
    if meta is not None:
        yield meta, rows, other, {"rc": "", "secs": ""}


def first_error(lines):
    for ln in lines:
        low = ln.lower()
        if any(k in low for k in ("error", "abort", "unsupported", "killed", "not found",
                                  "invalid comp_mask")):
            return ln.strip()[:160]
    return ""


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("logs", nargs="+")
    ap.add_argument("--coll-csv")
    ap.add_argument("--pt2pt-csv")
    ap.add_argument("--launch-csv")
    ap.add_argument("--tag", action="append",
                    help="only launches with this section tag (may repeat)")
    ap.add_argument("--keep-failed", action="store_true")
    ap.add_argument("--keep-validation", action="store_true")
    a = ap.parse_args()

    coll_rows, pt2pt_rows, launch_rows = [], [], []
    for path in a.logs:
        for meta, rows, other, end in blocks(path):
            if a.tag and meta.get("tag") not in a.tag:
                continue
            bench = meta.get("bench", "")
            rc = end.get("rc", "")
            validated = " -c" in " " + meta["args"]
            words = [w for _, ws in rows for w in ws]
            if validated:
                fails = sum(1 for w in words if w.lower().startswith("fail"))
                passes = sum(1 for w in words if w.lower().startswith("pass"))
                validation = "fail" if fails else ("pass" if passes else "none_reported")
            else:
                validation = ""
            if rc == "":
                status = "incomplete"
            elif rc in ("124", "137"):
                status = "timeout"
            elif rc != "0":
                status = "failed"
            elif not rows:
                status = "no_rows"
            elif validation == "fail":
                status = "validation_failed"
            else:
                status = "ok"
            launch_rows.append([
                meta.get("ts", ""), meta.get("job", ""), meta.get("tag", ""),
                meta.get("hosts", ""), meta.get("transport", ""), bench,
                meta.get("alg_id", ""), meta.get("alg_name", ""),
                meta.get("nodes", ""), meta.get("ppn", ""), meta.get("nprocs", ""),
                meta.get("repeat", ""), meta.get("attempt", "1"),
                meta.get("initfix", ""), meta["args"], rc, end.get("secs", ""),
                len(rows), validation, status,
                "" if status == "ok" else first_error(other)])

            if status != "ok" and not a.keep_failed:
                continue
            if bench in COLLECTIVES:
                if validated and not a.keep_validation:
                    continue
                for nums, _ in rows:
                    avg = nums[1]
                    mn, mx, it = (nums[2], nums[3], nums[4]) if len(nums) >= 5 else ("", "", "")
                    coll_rows.append([
                        meta.get("ts", ""), meta.get("job", ""), meta.get("hosts", ""),
                        meta.get("transport", ""), bench, meta.get("alg_id", ""),
                        meta.get("alg_name", ""), meta.get("nodes", ""),
                        meta.get("ppn", ""), meta.get("nprocs", ""), nums[0],
                        avg, mn, mx, it, meta.get("repeat", "")])
            elif bench in PT2PT_UNITS:
                for nums, _ in rows:
                    pt2pt_rows.append([
                        meta.get("ts", ""), meta.get("job", ""), meta.get("hosts", ""),
                        meta.get("transport", ""), bench, meta.get("nodes", ""),
                        meta.get("ppn", ""), nums[0], nums[1], PT2PT_UNITS[bench],
                        meta.get("repeat", "")])

    def write(path, header, rows):
        if not path:
            return
        with open(path, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(header)
            w.writerows(rows)
        print("%s: %d rows" % (path, len(rows)))

    write(a.coll_csv, COLL_HEADER, coll_rows)
    write(a.pt2pt_csv, PT2PT_HEADER, pt2pt_rows)
    write(a.launch_csv, LAUNCH_HEADER, launch_rows)

    ST = LAUNCH_HEADER.index("status")
    bad = [r for r in launch_rows if r[ST] != "ok"]
    print("launches: %d, not ok: %d" % (len(launch_rows), len(bad)), file=sys.stderr)
    for r in bad:
        d = dict(zip(LAUNCH_HEADER, r))
        print("  %(tag)s %(transport)s %(bench)s alg=%(algorithm_id)s(%(algorithm_name)s) "
              "%(nodes)sx%(ppn)s rep=%(repeat_id)s att=%(attempt)s -> %(status)s rc=%(rc)s %(note)s" % d,
              file=sys.stderr)


if __name__ == "__main__":
    main()
