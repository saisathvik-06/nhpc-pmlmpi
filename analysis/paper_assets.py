#!/usr/bin/env python3
"""Phases 5 and 7: the paper's combined Fig. 2 and the few derived numbers the paper
quotes that no earlier report prints.

Reads only the saved analysis outputs (no model is retrained):
  data/p4a_configs_ib.csv, data/p4a_predictions_ib.csv   (Phase 4a, IB)
  data/p4a_configs_ipoib.csv                              (Phase 4a run on IPoIB)
  data/p4b_pairs.csv                                      (Phase 4b)
  data/p6_validation_configs.csv                          (task A: measured validation)
Writes:
  paper/figs/fig2.pdf            two panels, one column wide (3.5 in), all text 7 pt:
                                 (a) measured mean speedup over the default per table,
                                 one dot per layout; (b) where IB's best fails on IPoIB
  data/p5_paper_numbers.txt      derived numbers (sweep), each with how it was computed
  data/p7_paper_numbers.txt      derived numbers (measured validation)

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

# Fig. 2b bins: slowdown on IPoIB when IB's best algorithm is kept. Steps of the same
# sequential blue ramp analyze.py uses for its fig2c (dataviz palette). Four bins and no
# per-cell markers, so the panel stays readable in print.
C_EDGES = [1.10, 2.0]
C_COLORS = [A.SAME_FILL, A.SEQ[1], A.SEQ[3], A.SEQ[6]]
C_LABELS = ["same best", "< 1.1×", "1.1–2×", "> 2×"]   # max 825×: in the caption
FS = 7          # every text element of Fig. 2, in pt at final size (figure = text width)
LEG = dict(frameon=False, loc="upper center", handlelength=1.6, columnspacing=0.9,
           handletextpad=0.4, labelspacing=0.2, borderaxespad=0.0)


def compact_size_axis(ax):
    A.size_axis(ax)
    ax.set_xlabel("Message size (bytes)", labelpad=1)


# Fig. 2a: measured mean speedup over the default, one bar per table, one dot per layout.
BAR_GROUPS = [("ib", "allgather", "IB\nAllgather"), ("ib", "alltoall", "IB\nAlltoall"),
              ("ipoib", "allgather", "IPoIB\nAllgather"), ("ipoib", "alltoall", "IPoIB\nAlltoall")]
BAR_SERIES = [("oof", "RF held out", A.SLOTS[0], "white"),
              ("exh", "Exhaustive", A.SAME_INK, A.INK)]
LOSE = "#d1352b"     # dot fill for a layout where the table is slower than the default
BAR_W, BAR_YLIM = 0.38, (-7.0, 62.0)


def measured_speedups(val):
    """Per (transport, collective, table): mean speedup over the default in % (mean over
    configs of t(default)/t(table) - 1, as in data/p6_validation_report.txt section 1)
    and the per-layout means (section 2). Measured layouts: IB 1-2 nodes x PPN 2-16 and
    4 x 2-8, IPoIB 2 x 2-16 and 4 x 2-8 (4 x 16 was not measured)."""
    out = {}
    for tr, co, _ in BAR_GROUPS:
        g = val[(val.transport == tr) & (val.collective == co)]
        for tb, *_ in BAR_SERIES:
            s = 100 * (g.m_default / g["m_" + tb] - 1)
            out[tr, co, tb] = (s.mean(), s.groupby([g.nodes, g.ppn]).mean())
    return out


def panel_bars(ax, val, fig):
    """(a) Measured mean speedup of Open MPI with each rules table over its default."""
    spd = measured_speedups(val)
    ax.set_xlim(-0.55, len(BAR_GROUPS) - 0.45)
    ax.set_ylim(*BAR_YLIM)
    ax.axhline(0, color=A.INK2, lw=0.6, zorder=1)
    ax.yaxis.set_major_locator(FixedLocator([0, 20, 40, 60]))
    ax.grid(True, axis="y", color=A.GRID, linewidth=0.5)
    ax.set_axisbelow(True)
    # data units per point, for placing the rotated value labels clear of the dots
    renderer = fig.canvas.get_renderer()
    u_pt = (BAR_YLIM[1] - BAR_YLIM[0]) / (ax.get_position().height * fig.get_figheight() * 72)
    pad = 1.5 * u_pt
    for gi, (tr, co, _) in enumerate(BAR_GROUPS):
        for si, (tb, lab, col, incol) in enumerate(BAR_SERIES):
            m, lay = spd[tr, co, tb]
            x = gi + (si - 0.5) * BAR_W * 1.06
            ax.bar(x, m, width=BAR_W, color=col, zorder=2)
            off = np.linspace(-0.27, 0.27, len(lay)) * BAR_W
            y = lay.to_numpy()
            win = y >= 0
            ax.scatter(x + off[win], y[win], s=5, facecolor="white", edgecolor=A.INK,
                       linewidth=0.5, zorder=3)
            ax.scatter(x + off[~win], y[~win], s=5, facecolor=LOSE, edgecolor=A.INK,
                       linewidth=0.5, zorder=3)
            txt = "%.1f" % m
            probe = ax.text(0, 0, txt, fontsize=FS, rotation=90)
            L = probe.get_window_extent(renderer).height * 72 / fig.dpi * u_pt
            probe.remove()
            if y.min() > L + 2 * pad and m > L + 2 * pad:      # fits inside, below every dot
                ax.text(x, pad, txt, rotation=90, ha="center", va="bottom", fontsize=FS,
                        color=incol, zorder=4)
            else:                                              # above the bar and its dots
                ax.text(x, max(m, y.max()) + pad, txt, rotation=90, ha="center",
                        va="bottom", fontsize=FS, color=A.INK, zorder=4)
    ax.set_xticks(range(len(BAR_GROUPS)))
    ax.set_xticklabels([g[2] for g in BAR_GROUPS], linespacing=1.0)
    ax.tick_params(axis="x", length=0, pad=2)
    ax.set_ylabel("Speedup over\ndefault (%)", labelpad=1, linespacing=1.0)
    ax.set_title("(a) Tuned Open MPI, measured", loc="left")
    handles = [Patch(facecolor=c, edgecolor="none", label=l) for _, l, c, _ in BAR_SERIES]
    handles += [Line2D([], [], ls="none", marker="o", markersize=2.6, markerfacecolor=f,
                       markeredgecolor=A.INK, markeredgewidth=0.5, label=l)
                for f, l in (("white", "per layout"), (LOSE, "layout slower"))]
    ax.legend(handles=handles, ncol=4, **{**LEG, "handlelength": 1.0, "handleheight": 0.9,
                                          "loc": "upper left", "columnspacing": 0.8})


def panel_c(ax, pairs):
    sizes = sorted(pairs.msg_bytes.unique())
    rows, labels = [], []
    for coll in A.COLLS:
        d = pairs[pairs.collective == coll].set_index(["nodes", "ppn", "msg_bytes"])
        for n, p in sorted({(n, p) for n, p, _ in d.index}):
            r = d.loc[[(n, p, s) for s in sizes]]
            ratio = 1 + r.cost_on_ipoib.to_numpy()
            code = np.where(r.changed.to_numpy(), 1 + np.searchsorted(C_EDGES, ratio,
                                                                       side="right"), 0)
            rows.append(code)
            labels.append("%d×%d" % (n, p))
    M = np.array(rows)
    cmap = ListedColormap(C_COLORS)
    norm = BoundaryNorm(np.arange(-0.5, len(C_COLORS) + 0.5), cmap.N)
    ax.pcolormesh(np.arange(len(sizes) + 1), np.arange(len(rows) + 1), M, cmap=cmap,
                  norm=norm, edgecolors="white", linewidth=0.5)
    ax.set_xlim(0, len(sizes))
    ax.set_ylim(len(rows), 0)
    # 16 rows are too dense to label one by one at this height: the collective is the
    # tick label on the left (horizontal; rotated, the two names would not fit in the
    # height), and each block of four rows (PPN 2, 4, 8, 16 from top to bottom) gets its
    # node count on the right.
    assert labels == ["%d×%d" % (n, p) for _ in A.COLLS for n in (2, 4) for p in (2, 4, 8, 16)]
    ax.set_yticks([4, 12])
    ax.set_yticklabels(["Allgather", "Alltoall"])
    for y, lab in zip([2, 6, 10, 14], ["2n", "4n"] * 2):
        ax.text(len(sizes) + 0.3, y, lab, va="center", ha="left", fontsize=FS, color=A.INK2)
    tick_idx = [0, 4, 8, 12, 16, 20]
    ax.set_xticks(np.array(tick_idx) + .5)
    ax.set_xticklabels([A.size_labels(sizes)[i] for i in tick_idx])
    ax.tick_params(length=0, pad=1.5)
    for sp_ in ax.spines.values():
        sp_.set_visible(False)
    for yb in (4, 12):
        ax.axhline(yb, color=A.INK2, lw=0.35)
    ax.axhline(8, color=A.INK, lw=0.8)
    # rows within each block: PPN 2, 4, 8, 16 from top to bottom (said in the caption)
    ax.set_xlabel("Message size (bytes)", labelpad=1)
    ax.set_title("(b) IB's best kept on IPoIB", loc="left")
    handles = [Patch(facecolor=c, edgecolor="none", label=l)
               for c, l in zip(C_COLORS, C_LABELS)]
    ax.legend(handles=handles, ncol=4, **{**LEG, "handlelength": 1.0, "handleheight": 0.9,
                                          "columnspacing": 0.7})


# Fig. 2b: IB Alltoall at 4 x 8 (the largest measured layout), time of each forced
# algorithm and of the default over the fastest forced one, per message size (sweep).
ALG_B = [("linear", "Linear"), ("modified_bruck", "Mod. Bruck"), ("pairwise", "Pairwise"),
         ("linear_sync", "Linear sync")]


def panel_algs(ax, cfg_ib, nodes=4, ppn=8):
    """(b) Why the choice matters: sweep, IB Alltoall, nodes x ppn."""
    d = cfg_ib[(cfg_ib.collective == "alltoall") & (cfg_ib.nodes == nodes)
               & (cfg_ib.ppn == ppn)].sort_values("msg_bytes")
    assert len(d) == 21
    for k, (a, lab) in enumerate(ALG_B):
        ax.plot(d.msg_bytes, d["t:" + a] / d.t_oracle, color=A.SLOTS[k], marker=A.MARKERS[k],
                markersize=2.2, markeredgewidth=0, lw=0.9, label=lab)
    ax.plot(d.msg_bytes, d.t_default / d.t_oracle, color=A.INK, ls="--", lw=0.9,
            label="_default")   # named in the caption ("dashed: default")
    A.size_axis(ax)
    ax.set_xlabel("Message size (bytes)", labelpad=1)
    ax.set_yscale("log")
    ax.set_ylim(0.9, 14)
    ax.yaxis.set_major_locator(FixedLocator([1, 2, 3]))
    ax.yaxis.set_minor_locator(NullLocator())
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: "%g" % v))
    ax.set_ylabel("Time / fastest", labelpad=1)
    ax.set_title("(b) IB Alltoall, 4×8, sweep", loc="left")
    # inside, in the empty band above the curves (all below 3.8)
    ax.legend(ncol=2, **{**LEG, "handlelength": 1.1, "columnspacing": 0.5,
                         "loc": "upper left", "bbox_to_anchor": (-0.02, 1.02)})


def panel_lc(ax, lc, S_b, coll="allgather"):
    """(d) Learning curve on IPoIB (sweep, 2-4 nodes): RF trained on n IPoIB configs vs
    the IB-trained RF (no IPoIB samples) and the default. Mean over the 10 seeds."""
    g = lc[(lc.collective == coll) & (lc.selector == "RF local")]
    h = g.groupby("n_target").regret_mean
    n = h.mean().index.to_numpy()
    ax.fill_between(n, h.quantile(.25).to_numpy(), h.quantile(.75).to_numpy(),
                    color=A.SLOTS[0], alpha=.15, lw=0)
    ax.plot(n, h.mean().to_numpy(), color=A.SLOTS[0], marker="o", markersize=2.6,
            markeredgewidth=0, lw=1.1, label="IPoIB-trained RF")
    sp = "ib->ipoib"
    ax.axhline(S_b[(sp, coll, "RF transfer")]["regret_mean"], color=A.SLOTS[1], ls="--",
               lw=1.1, label="IB-trained RF")
    ax.axhline(S_b[(sp, coll, "Default")]["regret_mean"], color=A.INK, ls=":", lw=1.1,
               label="Default")
    ax.set_xscale("log")
    ax.xaxis.set_major_locator(FixedLocator(n))
    ax.xaxis.set_minor_locator(NullLocator())
    ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _: "%d" % round(v)))
    ax.set_ylim(0, 31)
    ax.yaxis.set_major_locator(FixedLocator([0, 10, 20, 30]))
    ax.grid(True, which="major", color=A.GRID, linewidth=0.5)
    ax.set_axisbelow(True)
    ax.set_xlabel("IPoIB training configurations", labelpad=1)
    ax.set_ylabel("Mean regret (%)", labelpad=1)
    ax.set_title("(d) IPoIB Allgather, sweep", loc="left")
    ax.legend(ncol=1, **{**LEG, "handlelength": 1.8, "loc": "upper right",
                         "bbox_to_anchor": (1.0, 1.0)})


def fig2(val, pairs, cfg_ib, lc, S_b, path):
    """Full text width (516 pt = 7.14 in, figure* in the paper), four panels in a row, all text
    7 pt: (a) measured mean speedup of the RF held-out and exhaustive tables over the
    default; (b) IB Alltoall at 4 x 8, each algorithm over the fastest per size;
    (c) where IB's best fails on IPoIB; (d) the IPoIB Allgather learning curve."""
    A.setup_mpl()
    plt.rcParams.update({"axes.titlesize": FS, "font.size": FS, "axes.labelsize": FS,
                         "xtick.labelsize": FS, "ytick.labelsize": FS, "legend.fontsize": FS})
    w, h = 516 / 72.27, 1.25        # exactly \textwidth (516 pt), so LaTeX does not scale it
    fig = plt.figure(figsize=(w, h))
    gs = fig.add_gridspec(1, 4, width_ratios=[1.42, 1, 0.92, 1], left=0.052, right=0.995,
                          top=1 - 0.145 / h, bottom=0.465 / h, wspace=0.38)
    axes = [fig.add_subplot(gs[0, i]) for i in range(4)]
    panel_bars(axes[0], val, fig)
    axes[0].set_title("(a) Tuned Open MPI, measured", loc="left")
    panel_algs(axes[1], cfg_ib)
    panel_c(axes[2], pairs)
    axes[2].set_title("(c) IB's best kept on IPoIB, sweep", loc="left")
    panel_lc(axes[3], lc, S_b)
    # Legends of (b) and (d) sit inside their axes, in empty space. Those of (a) and (c)
    # are one row each, 0.31 in below the axes (under the tick and x labels): (a)'s starts
    # at its axes' left edge and runs on under (b), which has no legend below; (c)'s is
    # centred under (c).
    pos = axes[0].get_position()
    axes[0].get_legend().set_bbox_to_anchor((pos.x0 - 0.01, pos.y0 - 0.31 / h),
                                            transform=fig.transFigure)
    pos = axes[2].get_position()
    axes[2].get_legend().set_bbox_to_anchor((pos.x0 + pos.width / 2, pos.y0 - 0.31 / h),
                                            transform=fig.transFigure)
    A.save_fig(fig, path)
    fig.savefig(str(path).replace(".pdf", ".png"), dpi=200)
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


def validation_numbers(val):
    """Derived numbers from the measured validation (task A) that the step-6 report does
    not print. m_<table> = median over repeats of the measured time with that table."""
    out = []
    say = out.append
    say("Phase 7 derived numbers from the measured validation (analysis/paper_assets.py)")
    say("Input: data/p6_validation_configs.csv (jobs 35597 + 35613; layouts IB 1n/2n x "
        "PPN 2-16 and 4n x PPN 2-8, IPoIB 2n x PPN 2-16 and 4n x PPN 2-8; 4n x 16 not measured)")
    say("")
    say("== Measured gap of the RF table (a) to the exhaustive table (c) ==")
    say("   mean over configs of t(a)/t(c) - 1 (PML-MPI's 'slowdown vs exhaustive tuning')")
    for (tr, co), g in val.groupby(["transport", "collective"], sort=True):
        r = g.m_oof / g.m_exh - 1
        say("  %-5s %-9s n=%3d  mean %+.2f%%  median %+.2f%%  max %.2fx at %s"
            % (tr, co, len(r), 100 * r.mean(), 100 * r.median(), 1 + r.max(),
               "%dn x %d, %d B" % tuple(g.loc[r.idxmax(), ["nodes", "ppn", "msg_bytes"]])))
        if r.max() > 2:
            k = r.drop(r.idxmax())
            say("        without that one config: mean %+.2f%% (n=%d)" % (100 * k.mean(), len(k)))
    say("")
    say("== The two large losses (IPoIB Alltoall) ==")
    for n, p, b in [(4, 8, 262144), (2, 16, 65536)]:
        r = val[(val.transport == "ipoib") & (val.collective == "alltoall") & (val.nodes == n)
                & (val.ppn == p) & (val.msg_bytes == b)].iloc[0]
        say("  %dn x %d, %d B: RF (a) picks %s, exhaustive (c) %s; measured t(a)/t(default) "
            "%.2fx, t(c)/t(default) %.2fx; Phase 3 sweep (other hosts) t(a)/t(default) %.2fx"
            % (n, p, b, r.oof, r.exh, r.m_oof / r.m_default, r.m_exh / r.m_default,
               r.tpred_oof / r.t_default))
    say("")
    say("== Fig. 2a data: measured mean speedup over the default, %, and per-layout means ==")
    for (tr, co, tb), (m, lay) in measured_speedups(val).items():
        slow = ", ".join("%dn x %d %+.2f" % (n, p, v) for (n, p), v in lay.items() if v < 0)
        say("  %-5s %-9s %s  mean %+6.2f  layouts %2d  min %+6.2f  max %+6.2f  slower: %s"
            % (tr, co, tb, m, len(lay), lay.min(), lay.max(), slow or "none"))
    say("")
    say("== 1-node IB configs: how often the table runs the default's own algorithm ==")
    for co in A.COLLS:
        g = val[(val.transport == "ib") & (val.collective == co) & (val.nodes == 1)]
        for tb in ("oof", "exh"):
            same = (g[tb] == g.default_rule).sum()
            say("  %-9s %s: same algorithm as the default's fixed rule in %d of %d"
                % (co, tb, same, len(g)))
    return "\n".join(out) + "\n"


def main():
    cfg_ib = pd.read_csv(DATA / "p4a_configs_ib.csv")
    pred_ib = pd.read_csv(DATA / "p4a_predictions_ib.csv")
    cfg_ipoib = pd.read_csv(DATA / "p4a_configs_ipoib.csv")
    pairs = pd.read_csv(DATA / "p4b_pairs.csv")
    val = pd.read_csv(DATA / "p6_validation_configs.csv")
    lc = pd.read_csv(DATA / "p4b_lc.csv")
    S_b = A.summarize(pd.read_csv(DATA / "p4b_runs.csv"))
    assert (pred_ib[A.KEY].to_numpy() == cfg_ib[A.KEY].to_numpy()).all()
    fig2(val, pairs, cfg_ib, lc, S_b, FIGS / "fig2.pdf")
    txt = derived_numbers(cfg_ipoib, pairs)
    (DATA / "p5_paper_numbers.txt").write_text(txt, encoding="utf-8")
    txt7 = validation_numbers(val)
    (DATA / "p7_paper_numbers.txt").write_text(txt7, encoding="utf-8")
    print(txt7)
    print("Wrote paper/figs/fig2.pdf, data/p5_paper_numbers.txt, data/p7_paper_numbers.txt")


if __name__ == "__main__":
    main()
