# paper/: the 2-page IEEE paper (Phase 5, revised on the final day as task C)

`main.tex` (IEEEtran, conference) → `main.pdf`, 2 pages including figures, table and references.

## Build

```
py analysis/paper_assets.py      # Fig. 2 (paper/figs/fig2.pdf) + data/p5_paper_numbers.txt + data/p7_paper_numbers.txt
cd paper
pdflatex main.tex                # run twice; references are inline (thebibliography), so no bibtex
pdflatex main.tex
py check_numbers.py              # every number in main.tex traced to data/ (must print RESULT: OK)
```

Built with MiKTeX 25.12 (pdfTeX 4.23) on the laptop. Fig. 1 is TikZ inside `main.tex`. Its natural width is 251.9 pt, under the 252 pt column, so `\resizebox` doesn't shrink it and its `\scriptsize` text prints at 7 pt. Fig. 2 is a `figure*` drawn exactly 516 pt (the text width) wide with all text at 7 pt, so it isn't scaled either (`fig2.png` is a 200 dpi preview).

## Where the numbers come from

- `NUMBERS.tsv`: one row per claim in the paper: the exact text in `main.tex`, the source file(s) with the exact line(s) it comes from, and a note on rounding or arithmetic.
  - Sweep sources: `data/p4a_report_ib.txt`, `data/p4b_report.txt`, `data/p3_check_all.txt`, `data/p5_paper_numbers.txt`.
  - Measured validation (task A): `data/p6_validation_report.txt`, `data/p7_paper_numbers.txt`, `data/p6v_check_35613.txt`, `data/p6_proof_report.txt`.
  - Diagnostics: `data/p6_diag3_report.txt` (the node-pair result) and `data/p6_node_features_report.txt` (scale features).
  - Hardware: `CLUSTER_FACTS.md` and `STATUS.md`.
  - PML-MPI's own numbers: `CLAUDE.md` Section 5, re-checked against the text of `refs/pml-mpi.pdf`.
- `check_numbers.py` checks three things: every row's text is in `main.tex`, every quoted source line exists, and no number in the body (abstract to acknowledgment) lacks a row. Grid values, versions and labels (nodes 1/2/4/8, PPN, 21 sizes, repeats, Q1–Q3, list items, "Opus 5.5") are listed in the script as non-data.
- `data/p7_paper_numbers.txt` (written by `analysis/paper_assets.py` from `data/p6_validation_configs.csv`) holds the measured numbers that no earlier report printed:
  - the measured gap of the RF table to the exhaustive table (1.23/0.48% IB, 1.60/11.17% IPoIB);
  - the two large IPoIB Alltoall losses, measured and as predicted by the sweep;
  - how often 1-node tables run the default's own algorithm;
  - the Fig. 2a data: mean speedup per table, and the per-layout means with the layouts that are slower than the default.

## The "× slower" numbers

Regrets above 100% are written as "N× the fastest time". For example, the IB-trained RF's 1700% Alltoall regret on IPoIB is written as 18.0×.

| In the paper | Compares | Where |
|---|---|---|
| 825× | IB's best (linear-sync) vs the fastest IPoIB algorithm (modified Bruck) | sweep, IPoIB Alltoall 4×16, 128 B |
| 12.2× / 18.0× | mean time over the fastest's, library default / IB-trained RF (regret 1118% / 1700%) | sweep, IPoIB Alltoall, all multi-node configs |
| 8.4× / 7.7× | RF / exhaustive table vs default (both pick a linear algorithm) | measured, IPoIB Alltoall 2×16, 64 KiB, compute04+05 |
| 7.6× (sweep 8.6×) | RF table (misprediction: linear) vs default | measured, IPoIB Alltoall 4×8, 256 KiB |
| 13.6× / 6.9× | forced linear / linear-sync vs default on compute04+05; in the sweep on compute01+02 they were the two fastest | diag3 (job 35624), IPoIB Alltoall 2×16, 64 KiB |
| 3.65× | largest measured gain of the RF table over the default | measured, IPoIB Alltoall 2×16, 256 B |

## What was cut to fit 2 pages (task C), and why

- **Fig. 2, final (fig4 revision, 2026-12-10 evening):** one full-width `figure*` at the top of page 2 with four panels in a row, shaped like the HiPC model paper's figure.
  - (a) the measured speedup bars (same data, red per-layout dots kept);
  - (b) IB Alltoall at 4×8 from the sweep (`data/p4a_configs_ib.csv`): each forced algorithm's time over the fastest per size, with the default dashed (named in the caption);
  - (c) the IB-best-kept-on-IPoIB map; the collective is now the left tick label and 2n/4n is on the right, since the two rotated names no longer fit the shorter panel;
  - (d) the IPoIB Allgather learning curve (`data/p4b_lc.csv`, RF trained on IPoIB, mean over 10 seeds with a quartile band) against the IB-trained RF and the default (`data/p4b_runs.csv`).
  - The legends of (b) and (d) sit inside the axes; those of (a) and (c) are one row each below.
  - Making room took about 15 column lines. Q1 and the node-split paragraph were merged, and four duplicate mentions were dropped: the conclusion's exhaustive 13.7/2.1% and PML-MPI 2.5/6.3%, Q1's "PML-MPI: within 6%", and the Limitations line "Measured runs reach 4×8" (the Testbed and conclusion still say it). Every other cut is wording only. Every number of the earlier text is still in the paper.
  - NUMBERS.tsv: 19 rows got the new paper text, with unchanged sources. Table I now floats to page 1, under Fig. 1.
  - The task C notes below describe the earlier 2-panel, one-column version.
- **Fig. 2**: the old 4-panel, two-column figure became a 2-panel, one-column figure.
  - New (a), revised after task C: a bar chart of the *measured* mean speedup over Open MPI's default for the RF held-out table and the exhaustive table, in four groups (IB/IPoIB × Allgather/Alltoall).
    - The value is printed on each bar: rotated, above the bar and its dots; inside the bar for IPoIB Alltoall, where it fits below every dot.
    - One dot per layout shows the spread. Layouts slower than the default are red (7 of 36 for the RF table, 4 of 36 for the exhaustive one, at most 3.4%), so the losing layouts stay visible.
    - Panel (a) is 1.45× as wide as (b), so the four two-line group labels don't touch.
    - This replaced a per-size line plot of IB Alltoall at 4×8 (time over the default for three tables). The text that cited that plot (node-split misses of 26–68% at 4×8) now gives the number without the figure reference; the five sizes are in `data/p6_validation_report.txt` section 3.
  - Kept (b): where IB's best algorithm loses on IPoIB, simplified (no noise dots, row labels 2n/4n). Its legend says "> 2×"; the 825× maximum is in the caption.
  - Dropped: the old sweep panels (Allgather crossovers at 4×16 and sweep RF-vs-default at 4×16), now replaced by the measured panel; and the Allgather learning curve (old 2d). Its key numbers, 17 and 8 IPoIB configurations, are in Q2, and the panel is still produced by `analysis/analyze.py` as `paper/figs/fig2d.pdf`.
- **Tables**: the separate Table I (sweep selectors) and Table II (transport split) were merged into one Table I with a "Measured" column.
  - Dropped rows: one size threshold (its numbers are in Q3) and RF trained on both + network features ("within about 1 point" in Q2).
  - The PML-MPI numbers moved into the text, in parentheses next to ours.
  - GB is given in Q1. KNN/SVM are summarised as "lower, as in PML-MPI"; their numbers are in `data/p4a_report_ib.txt`.
- **Text dropped**:
  - the 227–825× and 198–708× ranges (only the 825× maximum is kept);
  - the decidability detail (oracle spread, IPoIB 67.9/57.1%);
  - random choice's factor as a table row (1.62×/1.60× is in Q1);
  - the pooled RF's per-collective numbers.
- **Kept on purpose**: the questions, the "What we did" sentence (reproduced / changed / added), the limitations paragraph, the deviations list and the AI-use acknowledgment.

## Deviations and losses stated in the paper

- **Library and repeats:** Open MPI 2.1.1 instead of MVAPICH2 (Intro, Limitations). IB 3 repeats vs IPoIB 5 (II(a)).
- **Hosts:** 8 nodes were never free, so the node split tests on 4. compute00 (4-node sweep) and compute05 (2-node validation) have hyperthreading on. Validation hosts differ from the sweep's (default time ratio 0.97–0.99). Memory bandwidth differs 29% between hosts.
- **Iterations:** IPoIB Alltoall at 4×16 used 10 timed iterations.
- **4×16 not validated:** four clean nodes never became free (job 35619 cancelled).
- **Where the tables lose to the default:**
  - the two IPoIB Alltoall losses (8.4×/7.7× at 2×16, 64 KiB, a host effect; 7.6× at 4×8, 256 KiB, a misprediction);
  - one node, where the rules lookup and a few misses make the RF's IB Allgather table 0.2–3.4% slower per layout.
- **Node split:** no better than the default in sweep regret (that comes from 4×16), but 7.8% faster where measured (4×2–8, which the sweep predicted too).

Not stated, for lack of space: the learning curve's 8- and 17-configuration points use the RF's first grid point instead of a grid search (`data/p4b_report.txt`, B3).

## Before submitting

- The author block has no e-mail line. Add your institute address after the affiliation if the course wants one.
