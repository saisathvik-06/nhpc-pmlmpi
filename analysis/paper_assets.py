#!/usr/bin/env python3
"""Phase 5: the paper's combined Fig. 2 and the few derived numbers the paper quotes
that no earlier report prints.

Reads only the saved analysis outputs (no model is retrained):
  data/p4a_configs_ib.csv, data/p4a_predictions_ib.csv   (Phase 4a, IB)
  data/p4a_configs_ipoib.csv                              (Phase 4a run on IPoIB)
  data/p4b_pairs.csv, data/p4b_lc.csv, data/p4b_runs.csv  (Phase 4b)
Writes:
  paper/figs/fig2.pdf            four panels, full text width (7.16 in)
  data/p5_paper_numbers.txt      derived numbers, each with how it was computed

Run:  py analysis/paper_assets.py      (a few seconds)
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import BoundaryNorm, ListedColormap
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
from matplotlib.ticker import FixedLocator, FuncFormatter, LogLocator, NullLocator

sys.path.insert(0, str(Path(__file__).resolve().parent))
import analyze as A  # noqa: E402  (styles, axis helpers, summarize)

ROOT = A.ROOT
DATA, FIGS = ROOT / "data", ROOT / "paper" / "figs"

# Fig. 2c bins: slowdown on IPoIB when IB's best algorithm is kept. Steps 100/300/500/700
# of the same sequential blue ramp analyze.py uses for its fig2c (dataviz palette).
C_EDGES = [1.10, 2.0, 10.0]
C_COLORS = [A.SAME_FILL, A.SEQ[0], A.SEQ[2], A.SEQ[4], A.SEQ[6]]
C_LABELS = ["same best", "< 1.1×", "1.1–2×", "2–10×", "> 10×"]


def compact_size_axis(ax):
    A.size_axis(ax)
    ax.set_xlabel("Message size (bytes)", labelpad=1)


def panel_a(ax, cfg):
    d = cfg[(cfg.collective == "allgather") & (cfg.nodes == 4) & (cfg.ppn == 16)]
    d = d.sort_values("msg_bytes")
    for k, (alg, label) in enumerate(A.ALG_STYLE["allgather"]):
        ax.plot(d.msg_bytes, d["t:" + alg] / d.t_oracle, color=A.SLOTS[k],
                marker=A.MARKERS[k], markersize=2.4, lw=1.0, markeredgewidth=0, label=label)
    ax.plot(d.msg_bytes, d.t_default / d.t_oracle, color=A.INK, ls="--", lw=0.9,
            label="Library default")
    compact_size_axis(ax)
    A.ratio_axis(ax)
    ax.set_ylabel("Time / fastest algorithm", labelpad=1)
    ax.set_title("(a) Allgather, IB, 4 nodes × 16 PPN", loc="left")
    ax.legend(ncol=2, frameon=False, loc="upper center", bbox_to_anchor=(0.45, -0.25),
              handlelength=1.8, columnspacing=0.8, handletextpad=0.4, labelspacing=0.25)


def panel_b(ax, cfg, pred):
    sel = (cfg.collective == "alltoall") & (cfg.nodes == 4) & (cfg.ppn == 16)
    d = cfg[sel].sort_values("msg_bytes")
    p = pred.loc[d.index]
    x = d.msg_bytes
    ax.axhline(1.0, color=A.INK2, lw=0.8)
    ax.plot(x, d.t_random / d.t_default, color=A.INK2, ls=":", marker="x", markersize=2.4,
            lw=0.9, label="Random choice")
    ax.plot(x, p["norm_rf_node"], color=A.SLOTS[0], marker="o", markersize=2.4, lw=1.0,
            markeredgewidth=0, label="RF, node split (1-2 nodes)")
    ax.plot(x, p["norm_rf_oof"], color=A.SLOTS[1], marker="s", markersize=2.4, lw=1.0,
            markeredgewidth=0, label="RF, 10-fold held out")
    ax.plot(x, d.t_oracle / d.t_default, color=A.INK, marker="^", markersize=2.4, lw=0.9,
            markeredgewidth=0, label="Exhaustive best")
    compact_size_axis(ax)
    A.ratio_axis(ax)
    ax.set_ylabel("Runtime / library default", labelpad=1)
    ax.set_title("(b) Alltoall, IB, 4 nodes × 16 PPN", loc="left")
    ax.legend(ncol=2, frameon=False, loc="upper center", bbox_to_anchor=(0.45, -0.25),
              handlelength=1.8, columnspacing=0.8, handletextpad=0.4, labelspacing=0.25)


def panel_c(ax, pairs):
    sizes = sorted(pairs.msg_bytes.unique())
    rows, labels, sig = [], [], []
    for coll in A.COLLS:
        d = pairs[pairs.collective == coll].set_index(["nodes", "ppn", "msg_bytes"])
        for n, p in sorted({(n, p) for n, p, _ in d.index}):
            r = d.loc[[(n, p, s) for s in sizes]]
            ratio = 1 + r.cost_on_ipoib.to_numpy()
            code = np.where(r.changed.to_numpy(), 1 + np.searchsorted(C_EDGES, ratio,
                                                                       side="right"), 0)
            rows.append(code)
            sig.append(r.changed.to_numpy() & r.sig_on_ipoib.to_numpy())
            labels.append("%d×%d" % (n, p))
    M = np.array(rows)
    cmap = ListedColormap(C_COLORS)
    norm = BoundaryNorm(np.arange(-0.5, len(C_COLORS) + 0.5), cmap.N)
    ax.pcolormesh(np.arange(len(sizes) + 1), np.arange(len(rows) + 1), M, cmap=cmap,
                  norm=norm, edgecolors="white", linewidth=0.5)
    yy, xx = np.nonzero(np.array(sig))
    dark = M[yy, xx] >= 3
    ax.scatter(xx[dark] + .5, yy[dark] + .5, s=1.6, color="white", lw=0)
    ax.scatter(xx[~dark] + .5, yy[~dark] + .5, s=1.6, color=A.INK, lw=0)
    ax.set_xlim(0, len(sizes))
    ax.set_ylim(len(rows), 0)
    # 16 rows are too dense to label one by one at this height: label each block of
    # four rows (PPN 2, 4, 8, 16 from top to bottom) with its node count.
    assert labels == ["%d×%d" % (n, p) for _ in A.COLLS for n in (2, 4) for p in (2, 4, 8, 16)]
    ax.set_yticks([2, 6, 10, 14])
    ax.set_yticklabels(["2 nodes", "4 nodes"] * 2, fontsize=5.6)
    tick_idx = [0, 4, 8, 12, 16, 20]
    ax.set_xticks(np.array(tick_idx) + .5)
    ax.set_xticklabels([A.size_labels(sizes)[i] for i in tick_idx])
    ax.tick_params(length=0, pad=1.5)
    for sp_ in ax.spines.values():
        sp_.set_visible(False)
    for yb in (4, 12):
        ax.axhline(yb, color=A.INK2, lw=0.35)
    ax.axhline(8, color=A.INK, lw=0.8)
    ax.text(len(sizes) + 0.3, 4, "Allgather", rotation=-90, va="center", ha="left",
            fontsize=6.3)
    ax.text(len(sizes) + 0.3, 12, "Alltoall", rotation=-90, va="center", ha="left",
            fontsize=6.3)
    ax.set_xlabel("Message size (bytes)", labelpad=1)
    ax.set_ylabel("PPN 2→16 per block", labelpad=1, fontsize=6)
    ax.set_title("(c) IB's best algorithm kept on IPoIB", loc="left")
    handles = [Patch(facecolor=c, edgecolor="none", label=l)
               for c, l in zip(C_COLORS, C_LABELS)]
    handles.append(Line2D([], [], ls="none", marker="o", markersize=1.8, color=A.INK,
                          label="beyond noise"))
    ax.legend(handles=handles, ncol=3, frameon=False, loc="upper center",
              bbox_to_anchor=(0.5, -0.25), handlelength=1.0, handleheight=0.8,
              columnspacing=0.7, handletextpad=0.35, labelspacing=0.25)


def panel_d(ax, lc, S_b):
    x = np.array(A.LC_FRACS) * 100
    g = lc[(lc.collective == "allgather") & (lc.selector == "RF local")]
    h = g.groupby("frac").regret_mean
    ax.fill_between(x, h.quantile(.25).to_numpy(), h.quantile(.75).to_numpy(),
                    color=A.SLOTS[0], alpha=.15, lw=0)
    ax.plot(x, h.mean().to_numpy(), color=A.SLOTS[0], marker="o", markersize=2.6, lw=1.0,
            markeredgewidth=0, label="RF trained on IPoIB samples")
    sp = "ib->ipoib"
    ax.axhline(S_b[(sp, "allgather", "RF transfer")]["regret_mean"], color=A.SLOTS[1],
               ls="--", lw=1.0, label="RF trained on IB (transferred)")
    ax.axhline(S_b[(sp, "allgather", "Default")]["regret_mean"], color=A.INK2, ls=":",
               lw=1.0, label="Library default")
    ax.set_xscale("log")
    ax.xaxis.set_major_locator(FixedLocator(x))
    ax.xaxis.set_minor_locator(NullLocator())
    n_by_f = g.groupby("frac").n_target.first()
    ax.xaxis.set_major_formatter(FuncFormatter(
        lambda v, _: "%d" % n_by_f.get(round(v / 100, 2), 0)))
    ax.set_yscale("log")
    ax.yaxis.set_major_locator(LogLocator(base=10, subs=(1.0, 2.0, 5.0)))
    ax.yaxis.set_minor_locator(NullLocator())
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: "%g" % v))
    ax.grid(True, which="major", color=A.GRID, linewidth=0.5)
    ax.set_axisbelow(True)
    ax.set_xlabel("IPoIB training configurations", labelpad=1)
    ax.set_ylabel("Mean regret on IPoIB (%)", labelpad=1)
    ax.set_title("(d) Allgather, tested on IPoIB", loc="left")
    ax.legend(ncol=1, frameon=False, loc="upper center", bbox_to_anchor=(0.45, -0.25),
              handlelength=1.8, handletextpad=0.4, labelspacing=0.25)


def fig2(cfg_ib, pred_ib, pairs, lc, S_b, path):
    A.setup_mpl()
    plt.rcParams.update({"axes.titlesize": 7, "font.size": 6.5, "axes.labelsize": 6.5,
                         "xtick.labelsize": 6, "ytick.labelsize": 6, "legend.fontsize": 5.9})
    fig = plt.figure(figsize=(7.16, 1.50))
    gs = fig.add_gridspec(1, 4, width_ratios=[1, 1, 1.22, 1], left=0.045, right=0.99,
                          top=0.89, bottom=0.375, wspace=0.42)
    axes = [fig.add_subplot(gs[0, i]) for i in range(4)]
    panel_a(axes[0], cfg_ib)
    panel_b(axes[1], cfg_ib, pred_ib)
    panel_c(axes[2], pairs)
    panel_d(axes[3], lc, S_b)
    A.save_fig(fig, path)
    plt.close(fig)


def derived_numbers(cfg_ipoib, pairs):
    """Numbers the paper quotes that the Phase 4 reports do not print directly."""
    out = []
    say = out.append
    say("Phase 5 derived numbers (analysis/paper_assets.py)")
    say("Inputs: data/p4a_configs_ipoib.csv (median of 5 repeats per algorithm), "
        "data/p4b_pairs.csv")
    say("")
    d = cfg_ipoib[(cfg_ipoib.collective == "alltoall") & (cfg_ipoib.nodes == 4)
                  & (cfg_ipoib.ppn == 16)].sort_values("msg_bytes")
    say("== IPoIB, Alltoall, 4 nodes x 16 PPN (S6b, iters = 10), time per call in ms ==")
    say("   bytes  linear  linear_sync  mod_bruck  pairwise  default  oracle  "
        "default/oracle")
    for _, r in d.iterrows():
        say("%8d %7.1f %12.1f %10.2f %9.2f %8.2f  %-14s %8.1fx"
            % (r.msg_bytes, r["t:linear"] / 1e3, r["t:linear_sync"] / 1e3,
               r["t:modified_bruck"] / 1e3, r["t:pairwise"] / 1e3, r.t_default / 1e3,
               r.oracle, r.t_default / r.t_oracle))
    lin = pd.concat([d["t:linear"], d["t:linear_sync"]]) / 1e3
    say("linear and linear_sync over all 21 sizes: %.0f to %.0f ms per call"
        % (lin.min(), lin.max()))
    say("linear_sync at 1 B: %.0f ms; linear at 1 B: %.0f ms"
        % (d["t:linear_sync"].iloc[0] / 1e3, d["t:linear"].iloc[0] / 1e3))
    w = d[(d.msg_bytes >= 256) & (d.msg_bytes <= 2048)]
    say("default at 256 B-2 KiB: %.0f to %.0f ms per call; modified Bruck there: "
        "%.2f to %.2f ms; default / fastest: %.0fx to %.0fx"
        % (w.t_default.min() / 1e3, w.t_default.max() / 1e3,
           w["t:modified_bruck"].min() / 1e3, w["t:modified_bruck"].max() / 1e3,
           (w.t_default / w.t_oracle).min(), (w.t_default / w.t_oracle).max()))
    say("fastest algorithm at 256 B-2 KiB: %s" % ", ".join(sorted(w.oracle.unique())))
    p = pairs[(pairs.collective == "alltoall") & (pairs.nodes == 4) & (pairs.ppn == 16)
              & (pairs.msg_bytes >= 128) & (pairs.msg_bytes <= 2048)]
    say("")
    say("== Keeping IB's best on IPoIB, Alltoall 4 nodes x 16 PPN, 128 B-2 KiB "
        "(data/p4b_pairs.csv) ==")
    for _, r in p.sort_values("msg_bytes").iterrows():
        say("%6d B  IB best %-12s IPoIB best %-15s IB's best is %.1fx slower"
            % (r.msg_bytes, r.oracle_ib, r.oracle_ipoib, 1 + r.cost_on_ipoib))
    say("range: %.0fx to %.0fx" % ((1 + p.cost_on_ipoib).min(), (1 + p.cost_on_ipoib).max()))
    say("")
    say("== Cost of the exhaustive sweep (data/sweep_<tr>_ledger.csv, mpirun wall time "
        "of every ok launch) ==")
    tot_h = tot_nh = 0.0
    for tr in ("ib", "ipoib"):
        led = pd.read_csv(DATA / f"sweep_{tr}_ledger.csv")
        led = led[led.status == "ok"]
        nodes = led.key.str.split(":").str[2].astype(int)
        h, nh = led.secs.sum() / 3600, (led.secs * nodes).sum() / 3600
        tot_h, tot_nh = tot_h + h, tot_nh + nh
        say("%-5s %3d launches, %.2f h wall time, %.2f node-hours" % (tr, len(led), h, nh))
    say("total %.2f h wall time, %.2f node-hours" % (tot_h, tot_nh))
    return "\n".join(out) + "\n"


def main():
    cfg_ib = pd.read_csv(DATA / "p4a_configs_ib.csv")
    pred_ib = pd.read_csv(DATA / "p4a_predictions_ib.csv")
    cfg_ipoib = pd.read_csv(DATA / "p4a_configs_ipoib.csv")
    pairs = pd.read_csv(DATA / "p4b_pairs.csv")
    lc = pd.read_csv(DATA / "p4b_lc.csv")
    S_b = A.summarize(pd.read_csv(DATA / "p4b_runs.csv"))
    assert (pred_ib[A.KEY].to_numpy() == cfg_ib[A.KEY].to_numpy()).all()
    fig2(cfg_ib, pred_ib, pairs, lc, S_b, FIGS / "fig2.pdf")
    txt = derived_numbers(cfg_ipoib, pairs)
    (DATA / "p5_paper_numbers.txt").write_text(txt, encoding="utf-8")
    print(txt)
    print("Wrote paper/figs/fig2.pdf, data/p5_paper_numbers.txt")


if __name__ == "__main__":
    main()
