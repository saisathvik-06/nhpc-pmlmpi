"""show_saved.py: fallback for the video demo when the cluster nodes are busy.

Prints instantly the same side-by-side comparison as demo/run_demo.ps1
(IB Alltoall, 2 nodes x 8 processes per node, 1 B..8 KiB, Open MPI default
vs our tuned rules file), computed from the saved validation measurements in
data/p6v_ib.csv (validation job 35597, compute04+compute05, 3 repeats).

    py demo/show_saved.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from demo_table import main  # noqa: E402

if __name__ == "__main__":
    sys.argv = sys.argv[:1]  # no --log: saved data
    sys.exit(main())
