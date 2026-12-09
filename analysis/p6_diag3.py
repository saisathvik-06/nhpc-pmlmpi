"""Task A diag3 (job 35624): is the slow linear / linear_sync IPoIB 2x16 Alltoall at
64-128 KiB in the validation run (V21, compute04+05) caused by the rules-file path
or by the hosts? Forced algorithms vs the rules tables, same hosts, same job.

Input: data/raw/35624_p6_diag3.log (OMB run with -m 16384:131072, so run_sweep marked
every launch 'short'; the numbers are parsed from the log here) and the Phase 3 sweep
(data/sweep_ipoib.csv, 2-node runs on compute01+02) for comparison.
Output: data/p6diag3_parsed.csv, data/p6_diag3_report.txt.  Run: py analysis/p6_diag3.py
"""
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from parse_omb import blocks  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
NAMES = {"0": "default", "1": "linear", "2": "pairwise", "4": "linear_sync",
         "oof": "rules oof", "exh": "rules exh"}

rows = []
for meta, data, other, end in blocks(ROOT / "data" / "raw" / "35624_p6_diag3.log"):
    for nums, words in data:
        rows.append(dict(alg=meta["alg_id"], rep=int(meta["repeat"]), msg_bytes=int(float(nums[0])),
                         avg_us=float(nums[1]), min_us=float(nums[2]), max_us=float(nums[3]),
                         iters=int(float(nums[4])), hosts=meta["hosts"]))
d = pd.DataFrame(rows)
d.to_csv(ROOT / "data" / "p6diag3_parsed.csv", index=False)
med = d.groupby(["msg_bytes", "alg"]).avg_us.median().unstack()
lo = d.groupby(["msg_bytes", "alg"]).avg_us.min().unstack()
hi = d.groupby(["msg_bytes", "alg"]).avg_us.max().unstack()
s = pd.read_csv(ROOT / "data" / "sweep_ipoib.csv", dtype={"algorithm_id": str})
s = s[(s.collective == "alltoall") & (s.nodes == 2) & (s.ppn == 16) & s.msg_bytes.isin(med.index)]
p3 = s.groupby(["msg_bytes", "algorithm_name"]).avg_us.median().unstack()
p3h = ", ".join(sorted(s.hosts.unique()))

out = ["Task A diag3 (job 35624, %s): IPoIB 2 nodes x 16 PPN Alltoall, median of 3 launches, us"
       % ", ".join(sorted(d.hosts.unique())),
       "(min-max over the 3 launches in brackets). Phase 3 column: same layout, forced, %s." % p3h, ""]
for m in med.index:
    out.append("%7d B:" % m)
    for a in ["0", "2", "1", "4", "oof", "exh"]:
        ph = {"0": "default", "1": "linear", "2": "pairwise", "4": "linear_sync"}.get(a)
        p = ("   Phase 3: %9.0f" % p3.loc[m, ph]) if ph in p3.columns else ""
        out.append("   %-12s %9.0f (%9.0f-%9.0f)  x%6.2f of default%s"
                   % (NAMES[a], med.loc[m, a], lo.loc[m, a], hi.loc[m, a], med.loc[m, a] / med.loc[m, "0"], p))
out += ["", "Reading: on these hosts the forced linear and linear_sync are as slow as the rules-file",
        "runs that select them (64 and 128 KiB), so the loss is a host effect, not a rules-path",
        "effect; on Phase 3's hosts the same forced algorithms were the fastest at 64 KiB."]
(ROOT / "data" / "p6_diag3_report.txt").write_text("\n".join(out) + "\n", encoding="utf-8")
print("\n".join(out))
