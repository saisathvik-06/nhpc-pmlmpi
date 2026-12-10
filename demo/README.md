# demo/: live demo for the video

One configuration, shown live: IB `MPI_Alltoall` on 2 nodes × 8 processes per
node, 1 B to 8 KiB, Open MPI 2.1.1's default vs our tuned rules file
(`cluster/rules/oof/ib_n2_p8.rules`, table (a), RF out-of-fold choices).
The paper's numbers are means over all measured layouts. This demo is one
configuration where the validation showed a clear, stable win.

| File | What it does |
|---|---|
| `run_demo.ps1` | Run from VS Code's PowerShell terminal: `.\demo\run_demo.ps1`. Picks two free nodes among compute04/05/06, submits a 2-node, 2-minute PBS job, waits, copies the log to `out/`, prints the table. About 15 s end to end. Gives up cleanly (and cancels its own job) if the nodes are busy, not clean, or kept in the queue for more than 20 s. |
| `show_saved.py` | Fallback: `py demo\show_saved.py`. The same table, instantly, from the saved validation data (`data/p6v_ib.csv`, job 35597). |
| `demo_table.py` | Builds the table from a demo log (`--log`) or from the saved data. Uses `analysis/parse_omb.py` to read logs and `analysis/make_rules.py` to read the rules file. |
| `out/` | Logs of the test runs: 35999 and 36001 (compute05+06, OK), 36000 (compute02+03, refused by the clean check). |

Cluster side (copied to `~/BT2024209/pmlmpi/cluster/` on the cluster):
`cluster/demo/demo_remote.sh` (node list, submit, status, cancel; runs on the
master only), `cluster/demo/demo.pbs.in` (job template: clean check, then
`run_plan`), `cluster/plans/demo_ib_n2_p8.txt` (default/tuned × 3, interleaved).

After a demo job ends, PBS keeps its two nodes for about 3 minutes (exit lag),
so wait 4 minutes before running it again.
