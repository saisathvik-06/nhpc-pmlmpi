# paper/: the 2-page IEEE paper (Phase 5)

`main.tex` (IEEEtran, conference) → `main.pdf`, 2 pages including figures, table and references.

## Build

```
py analysis/paper_assets.py      # Fig. 2 (paper/figs/fig2.pdf) + data/p5_paper_numbers.txt, a few seconds
cd paper
pdflatex main.tex                # run twice; references are inline, so no bibtex
pdflatex main.tex
py check_numbers.py              # every number in main.tex traced to data/ (must print RESULT: OK)
```

Built with MiKTeX 25.12 (pdfTeX 4.23) on the laptop. Fig. 1 is TikZ inside `main.tex`.

## Where the numbers come from

- `NUMBERS.tsv`: one row per claim in the paper: the exact text in `main.tex`, the source file(s) and the exact line(s) it comes from, and a note on rounding or arithmetic. Sources are `data/p4a_report_ib.txt`, `data/p4b_report.txt`, `data/p4a_report_ipoib.txt`, `data/p2_report.txt`, `data/p3_check_all.txt`, `data/p5_paper_numbers.txt`, `CLUSTER_FACTS.md`, `STATUS.md`, and for PML-MPI's own numbers `CLAUDE.md` Section 5 (re-checked against the text of `refs/pml-mpi.pdf` in Phase 5).
- `check_numbers.py` checks that every row's text is in `main.tex`, that every quoted source line exists, and that no number in the body (abstract to acknowledgment) lacks a row. Grid values, versions and labels (nodes 1/2/4/8, PPN, 21 sizes, repeats, Q1–Q3, list items) are listed in the script as non-data.
- `data/p5_paper_numbers.txt` (written by `analysis/paper_assets.py`) holds the few derived numbers no earlier report printed: the IPoIB 4×16 Alltoall stall times (211–535 ms), the default-vs-fastest factor there (198–708×), IB's-best-vs-fastest factor (227–825×), and the sweep's wall time (4.21 h, 9.64 node-hours) from the ledgers.

## The "× slower" numbers, all IPoIB, Alltoall, 4 nodes × 16 PPN

| In the paper | Compares | Sizes |
|---|---|---|
| 227–825× | IB's best algorithm (linear-sync) vs the fastest on IPoIB (modified Bruck) | 128 B–2 KiB |
| 198–708× | Open MPI's default (runs basic linear there) vs the fastest (modified Bruck) | 256 B–2 KiB |
| 825× (conclusion) | the maximum of the first row | 128 B |

## What was cut to fit 2 pages, and why

- **Transport table** (latency/bandwidth for IB, IPoIB, no flags, 8 sizes): reduced to one sentence in II(b) with 1 B latency and 4 MiB bandwidth, the two numbers that show the transports differ.
- **Table I rows**: random choice and single best moved to the text (1.62×/1.60× over random; single best 12.3% on Alltoall); GB/KNN/SVM moved to one sentence in Q1 (our version of PML-MPI's Table II); oracle rows (always 100/0) dropped; node-split threshold and the IB exhaustive-table row dropped (the latter is "within 1 point" of the transferred RF, said in Q2); PML-MPI's gap-to-exhaustive in parentheses replaced by the 0.6–5.8% range in Q1. The full generated tables stay in `paper/tables/`.
- **Figures**: one 4-panel Fig. 2 instead of four 2-panel figures. Kept: Allgather crossovers on IB (a), Alltoall selector comparison on IB (b), both at 4×16; where the best algorithm changes, both collectives (c); the Allgather learning curve (d). Dropped: the other collective of each old panel, the IPoIB versions of 2a/2b, the per-cell algorithm letters in 2c, the pooled-network curve and the Alltoall learning curve in 2d (log scale to 1700%; its key number, 8 configurations, is in the text).
- **Text dropped entirely**: the reverse transport split (IPoIB → IB), RF feature importance, decidability by node count, per-size tables, the Open MPI 2.1.1 `openib` start-up bug workaround (documented in `cluster/README.md` and STATUS Phase 2), and PML-MPI's sample count.
- **References**: Hunold et al. (CLUSTER 2020) and the Open MPI `coll/tuned` documentation entry were dropped with the sentences that cited them; the four kept are all from CLAUDE.md Section 9.

## Deviations stated in the paper

Open MPI 2.1.1 instead of MVAPICH2 (Approach, Limitations); IB 3 repeats vs IPoIB 5 (II(a)); 8 nodes never free, so the node split tests on 4; compute00 has hyperthreading on (ranks on physical cores); memory bandwidth differs 29% between hosts; IPoIB Alltoall 4×16 used 10 timed iterations (Testbed).

Not stated, for lack of space: the learning curve's 8- and 17-configuration points (Fig. 2d) use the RF's first grid point instead of a grid search (`data/p4b_report.txt`, B3).

## Before submitting

- The author block has no e-mail line. Add your institute address after the affiliation if the course wants one.
