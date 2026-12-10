"""Final-day task A, step 6: measured speedup of the tuned rules tables over the default.

Input: the validation sweep (cluster/make_validation.py; copied to
data/p6v_{ib,ipoib}.csv and _ledger.csv) and the table choices with their
Phase 3 predictions (data/p6_tables.csv, analysis/make_rules.py).

Per configuration (transport, collective, nodes, PPN, size) the time of each
variant is the median over its repeats of OMB's avg_us (IB 3, IPoIB 5). Every
variant of a configuration was measured in the same job, in shuffled order.

Reported per collective and transport, for each table
  (a) oof, (b) node, (b') nodefx [4-node layouts only], (c) exh:
  * mean speedup over the default = mean over configs of t(default)/t(table) - 1
    (each layout's 21 sizes weigh equally, i.e. averaged per message size as
    PML-MPI did, then over layouts), and per layout;
  * geometric mean of t(default)/t(table), minus 1;
  * the maximum speedup;
  * configs where the table was SLOWER than the default: how many, by how
    much (max, mean), how many by more than 5%, and how many beyond noise
    (every repeat of the table slower than every repeat of the default);
  * configs where the table picks the same algorithm as the default's fixed
    rule (there any difference is noise);
  * measured vs predicted (from the Phase 3 sweep medians) speedup.
Also: the default measured now vs in Phase 3 (run-to-run and host drift).

Outputs: data/p6_validation_report.txt, data/p6_validation_configs.csv,
paper/figs/fig_p6_validation.pdf (+ .png), paper/tables/table_p6_validation.tex.

Run: py analysis/p6_validate.py [--src DIR] [--out DIR] [--fig-layout 4x16] [--exclude-jobs ID ...]
                                [--why-missing TEXT]
  --src: where p6v_{ib,ipoib}.csv are (default data/); --out: write all outputs
  into DIR instead of data/, paper/figs/, paper/tables/ (for checks on partial
  data). The figure uses --fig-layout if it was measured for all four panels,
  otherwise the 4-node layout with the most PPN that was, and says so.
  Layouts present in data/p6_tables.csv but absent from the validation data are
  listed as not measured (report header and LaTeX note); --why-missing adds the reason.
"""
import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import analyze as A  # noqa: E402
from make_rules import valid  # noqa: E402

ROOT = A.ROOT
KEY = ["transport", "collective", "nodes", "ppn", "nprocs", "msg_bytes"]
TABLES = ["oof", "node", "nodefx", "exh"]
LABEL = {"oof": "(a) RF out-of-fold", "node": "(b) RF node split, F0",
         "nodefx": "(b') RF node split, new features", "exh": "(c) exhaustive best"}
SHORT = {"oof": "(a)", "node": "(b)", "nodefx": "(b')", "exh": "(c)"}


SRC = ROOT / "data"
OUT = None  # None = the normal output locations
EXCLUDE_JOBS = []  # job ids whose rows are ignored (--exclude-jobs)
WHY_MISSING = ""   # reason for layouts with no validation data (--why-missing)


def out_path(kind, name):
    """kind: data | figs | tables."""
    if OUT is not None:
        return OUT / name
    return {"data": ROOT / "data", "figs": ROOT / "paper" / "figs",
            "tables": ROOT / "paper" / "tables"}[kind] / name


def load():
    raws = []
    for tr in ["ib", "ipoib"]:
        p = SRC / f"p6v_{tr}.csv"
        if p.exists():
            raws.append(pd.read_csv(p, dtype={"algorithm_id": str}))
    raw = pd.concat(raws, ignore_index=True)
    if EXCLUDE_JOBS:
        # e.g. a job still running at report time: its layouts are left out entirely
        raw = raw[~raw.job_id.astype(str).isin(EXCLUDE_JOBS)]
    raw["variant"] = raw["algorithm_id"].replace({"0": "default"})
    g = raw.groupby(KEY + ["variant"])["avg_us"]
    agg = g.agg(med="median", lo="min", hi="max", n="count").reset_index()
    return raw, agg


def main(fig_layout=(4, 16)):
    rep = []

    def say(s=""):
        print(s)
        rep.append(s)

    raw, agg = load()
    T = pd.read_csv(ROOT / "data" / "p6_tables.csv")
    tables = [t for t in TABLES if t in T.columns and t in set(agg.variant)]
    med = agg.pivot_table(index=KEY, columns="variant", values="med")
    lo = agg.pivot_table(index=KEY, columns="variant", values="lo")
    hi = agg.pivot_table(index=KEY, columns="variant", values="hi")
    nrep = agg.pivot_table(index=KEY, columns="variant", values="n")
    C = med.reset_index()[KEY].merge(T, on=KEY, how="left", validate="one_to_one")
    for v in ["default"] + tables:
        C["m_" + v] = med[v].to_numpy()
        C["lo_" + v] = lo[v].to_numpy()
        C["hi_" + v] = hi[v].to_numpy()
    say("Task A step 6: measured validation of the tuned rules tables (analysis/p6_validate.py)")
    say("Source: data/p6v_{ib,ipoib}.csv, %d rows, %d launches; jobs %s"
        % (len(raw), raw.groupby(["job_id", "transport", "collective", "algorithm_id", "nodes",
                                  "ppn", "repeat_id"]).ngroups,
           ", ".join(str(j) for j in sorted(raw.job_id.unique()))))
    if EXCLUDE_JOBS:
        say("Left out (job not finished at report time): jobs " + ", ".join(EXCLUDE_JOBS))
    missing = unmeasured_layouts(C, T)
    if missing:
        say("Not measured (in the tables, no validation data): " + "; ".join(
            "%s %dn x %d" % m for m in missing) + (" -- " + WHY_MISSING if WHY_MISSING else ""))
    say("Hosts: " + "; ".join("%s %d node(s): %s" % (tr, n, ", ".join(sorted(g.hosts.unique())))
                              for (tr, n), g in raw.groupby(["transport", "nodes"])))
    say("Repeats per (config, variant): min %d, max %d; iters values %s"
        % (np.nanmin(nrep.to_numpy()), np.nanmax(nrep.to_numpy()),
           sorted(raw.iters.unique().tolist())))
    say("Tables: " + "; ".join("%s %s" % (t, LABEL[t]) for t in tables))
    say()

    # ---- default now vs Phase 3 ------------------------------------------------
    say("== 0. The default measured now vs in the Phase 3 sweep (same layouts) ==")
    for tr in ["ib", "ipoib"]:
        for coll in A.COLLS:
            g = C[(C.transport == tr) & (C.collective == coll)]
            r = g.m_default / g.t_default
            say("  %-5s %-9s t(default now)/t(default Phase 3): median %.3f, IQR %.3f-%.3f, "
                "min %.3f, max %.3f (n=%d)"
                % (tr, coll, r.median(), r.quantile(.25), r.quantile(.75), r.min(), r.max(), len(g)))
            for n, gn in g.groupby("nodes"):
                rn = gn.m_default / gn.t_default
                say("        %d node(s): median %.3f" % (n, rn.median()))
    say()

    # ---- main metrics -------------------------------------------------------------
    say("== 1. Measured speedup of each table over the library default ==")
    say("   spd = mean over configs of t(default)/t(table) - 1; geo = geometric mean - 1;")
    say("   slower = t(table) > t(default); 'beyond noise' = every repeat of the table slower than")
    say("   every repeat of the default; same-alg = table picks the default's fixed-rule algorithm;")
    say("   pred = the same mean computed from the Phase 3 sweep medians for the same configs.")
    summ = {}
    for tr in ["ib", "ipoib"]:
        for coll in A.COLLS:
            g0 = C[(C.transport == tr) & (C.collective == coll)]
            for tb in tables:
                g = g0[g0["m_" + tb].notna()]
                if g.empty:
                    continue
                r = g.m_default / g["m_" + tb]
                pr = g.t_default / g["tpred_" + tb]
                slow = r < 1
                slow_noise = g["lo_" + tb] > g["hi_default"]
                same = np.array([a == d for a, d in zip(g[tb], g.default_rule)])
                inval = np.array([not valid(c, a, n) for c, a, n in zip(g.collective, g[tb],
                                                                        g.nprocs)])
                s = dict(n=len(g), spd=100 * (r.mean() - 1), geo=100 * (np.exp(np.log(r).mean()) - 1),
                         maxf=r.max(), max_at=g.loc[r.idxmax(), ["nodes", "ppn", "msg_bytes"]].tolist(),
                         nslow=int(slow.sum()), slow5=int((r < 1 / 1.05).sum()),
                         slow_noise=int(slow_noise.sum()),
                         worst=100 * (1 / r.min() - 1),
                         worst_at=g.loc[r.idxmin(), ["nodes", "ppn", "msg_bytes"]].tolist(),
                         mean_slow=100 * (1 / r[slow]).sub(1).mean() if slow.any() else 0.0,
                         same=int(same.sum()), inval=int(inval.sum()),
                         pred=100 * (pr.mean() - 1), pred_geo=100 * (np.exp(np.log(pr).mean()) - 1))
                # only the configs where the table runs a different algorithm than the
                # default's fixed rule (elsewhere the two runs are the same algorithm)
                diff = ~same
                rd = r[diff]
                s.update(ndiff=int(diff.sum()),
                         spd_diff=100 * (rd.mean() - 1) if diff.any() else np.nan,
                         geo_diff=100 * (np.exp(np.log(rd).mean()) - 1) if diff.any() else np.nan,
                         nslow_diff=int((slow & diff).sum()),
                         slow5_diff=int(((r < 1 / 1.05) & diff).sum()),
                         slow_noise_diff=int((slow_noise & diff).sum()),
                         slow_noise_same=int((slow_noise & same).sum()),
                         fast_noise_diff=int(((g["hi_" + tb] < g["lo_default"]) & diff).sum()))
                g416 = g[(g.nodes == 4) & (g.ppn == 16)]
                if len(g416):
                    r4 = g416.m_default / g416["m_" + tb]
                    p4 = g416.t_default / g416["tpred_" + tb]
                    s.update(spd416=100 * (r4.mean() - 1), geo416=100 * (np.exp(np.log(r4).mean()) - 1),
                             pred416=100 * (p4.mean() - 1))
                # rank agreement of measured vs predicted per-config ratio
                s["corr"] = np.corrcoef(np.log(r), np.log(pr))[0, 1] if len(g) > 2 else np.nan
                summ[(tr, coll, tb)] = s
            say("[%s %s]" % (A.TR_LABEL[tr], coll))
            for tb in tables:
                if (tr, coll, tb) not in summ:
                    continue
                s = summ[(tr, coll, tb)]
                say("  %-4s n=%3d  spd %+8.2f%% (pred %+8.2f%%)  geo %+7.2f%% (pred %+7.2f%%)  "
                    "max x%.2f at %dn x %d, %d B"
                    % (SHORT[tb], s["n"], s["spd"], s["pred"], s["geo"], s["pred_geo"], s["maxf"],
                       *s["max_at"]))
                say("        slower than default in %d of %d (by >5%%: %d; beyond noise: %d); worst "
                    "%+.1f%% at %dn x %d, %d B; mean slowdown where slower %.2f%%"
                    % (s["nslow"], s["n"], s["slow5"], s["slow_noise"], s["worst"], *s["worst_at"],
                       s["mean_slow"]))
                say("        where the table runs a DIFFERENT algorithm than the default (%d configs): "
                    "spd %+.2f%%, geo %+.2f%%; slower in %d (by >5%%: %d; beyond noise: %d); "
                    "faster beyond noise: %d"
                    % (s["ndiff"], s["spd_diff"], s["geo_diff"], s["nslow_diff"], s["slow5_diff"],
                       s["slow_noise_diff"], s["fast_noise_diff"]))
                say("        where it runs the SAME algorithm: 'slower beyond noise' in %d of %d "
                    "(a measure of run-to-run noise between launches)"
                    % (s["slow_noise_same"], s["n"] - s["ndiff"]))
                say("        same algorithm as the default's rule in %d configs; invalid choices "
                    "(run as default) %d; corr(log measured ratio, log predicted ratio) %.3f"
                    % (s["same"], s["inval"], s["corr"]))
                if "spd416" in s:
                    say("        at 4n x 16: spd %+.2f%% (pred %+.2f%%), geo %+.2f%%"
                        % (s["spd416"], s["pred416"], s["geo416"]))
    say()

    # ---- per layout -----------------------------------------------------------------
    say("== 2. Per layout: measured mean speedup over the default (pred in brackets), % ==")
    for tr in ["ib", "ipoib"]:
        for coll in A.COLLS:
            g0 = C[(C.transport == tr) & (C.collective == coll)]
            say("[%s %s]" % (A.TR_LABEL[tr], coll))
            for (n, p), g in g0.groupby(["nodes", "ppn"]):
                parts = []
                for tb in tables:
                    if g["m_" + tb].notna().all():
                        r = g.m_default / g["m_" + tb]
                        pr = g.t_default / g["tpred_" + tb]
                        parts.append("%s %+7.2f (%+7.2f)" % (SHORT[tb], 100 * (r.mean() - 1),
                                                             100 * (pr.mean() - 1)))
                say("  %dn x %2d: %s" % (n, p, "  ".join(parts)))
    say()

    # ---- the per-size view of the figure layout (figure data) ------------------------
    lay = pick_layout(C, tables, fig_layout)
    if lay is None:
        say("== 3. Per-size view: no 4-node layout measured for all four panels ==")
    else:
        say("== 3. %d nodes x %d PPN, per size: t(table)/t(default) measured (figure data%s) =="
            % (lay[0], lay[1], "" if lay == tuple(fig_layout) else
               "; the requested %dx%d was not measured" % tuple(fig_layout)))
    for tr in ["ib", "ipoib"]:
        for coll in A.COLLS:
            if lay is None:
                break
            g = C[(C.transport == tr) & (C.collective == coll) & (C.nodes == lay[0]) &
                  (C.ppn == lay[1])].sort_values("msg_bytes")
            if g.empty:
                continue
            say("[%s %s]  %8s %10s  %s" % (A.TR_LABEL[tr], coll, "bytes", "default us",
                                           "  ".join("%-22s" % SHORT[t] for t in tables)))
            for _, c in g.iterrows():
                say("  %8d %10.2f  %s" % (c.msg_bytes, c.m_default, "  ".join(
                    "%-14s %7.3f" % (str(c[t])[:14], c["m_" + t] / c.m_default)
                    if pd.notna(c["m_" + t]) else "%-22s" % "-" for t in tables)))
    say()

    # ---- cost of the dynamic-rules path itself --------------------------------------
    say("== 4. Cost of the dynamic-rules path: configs where the table picks the SAME algorithm ==")
    say("   as the default's fixed rule, so only the decision path differs (t = t(table) - t(default),")
    say("   medians over repeats; OMB prints 0.01 us resolution)")
    for tb in [t for t in ("oof", "exh") if t in tables]:
        g = C[(C[tb] == C.default_rule) & C["m_" + tb].notna()]
        d = g["m_" + tb] - g.m_default
        rr = g["m_" + tb] / g.m_default
        for lab, sel in [("t(default) < 2 us", g.m_default < 2),
                         ("2-20 us", (g.m_default >= 2) & (g.m_default < 20)),
                         (">= 20 us", g.m_default >= 20)]:
            if sel.any():
                say("  %-4s %-18s n=%3d  median diff %+.3f us  median ratio %.4f  table slower in %.0f%%"
                    % (SHORT[tb], lab, sel.sum(), d[sel].median(), rr[sel].median(),
                       100 * (d[sel] > 0).mean()))
    say()

    # ---- compact summary --------------------------------------------------------------
    say("== 5. Summary (all measured configs; slower* = table runs a different algorithm and every")
    say("   repeat was slower than every repeat of the default) ==")
    say("  %-6s %-9s %-4s %4s %9s %9s %8s %8s %9s %8s" % ("tr", "coll", "tab", "n", "mean%", "geo%",
                                                         "max x", "slower*", "worst%", "pred%"))
    for tr in ["ib", "ipoib"]:
        for coll in A.COLLS:
            for tb in tables:
                s = summ.get((tr, coll, tb))
                if s:
                    say("  %-6s %-9s %-4s %4d %+9.2f %+9.2f %8.2f %8d %+9.1f %+8.2f"
                        % (tr, coll, SHORT[tb], s["n"], s["spd"], s["geo"], s["maxf"],
                           s["slow_noise_diff"], s["worst"], s["pred"]))
    say()
    if lay is None:
        say("Figure: no 4-node layout measured for all four panels; no figure written.")
    else:
        say("Figure: %d nodes x %d PPN%s" % (lay[0], lay[1], "" if lay == tuple(fig_layout) else
            " (the requested %dx%d was not measured for all four panels)" % tuple(fig_layout)))
    C.to_csv(out_path("data", "p6_validation_configs.csv"), index=False)
    out_path("data", "p6_validation_report.txt").write_text("\n".join(rep) + "\n", encoding="utf-8")
    if lay is not None:
        figure(C, tables, lay)
    latex(summ, tables, missing)


def unmeasured_layouts(C, T):
    """(transport, nodes, ppn) layouts that the tables cover but the validation data lacks."""
    have = set(zip(C.transport, C.nodes, C.ppn))
    want = sorted(set(zip(T.transport, T.nodes, T.ppn)))
    return [(tr, int(n), int(p)) for tr, n, p in want if (tr, n, p) not in have]


PANELS =[("ib", "allgather"), ("ib", "alltoall"), ("ipoib", "allgather"), ("ipoib", "alltoall")]


def pick_layout(C, tables, want):
    """The requested layout if every panel has the default and at least one table
    measured at all its sizes, else the 4-node layout with the most PPN that has."""
    def ok(n, p):
        for tr, coll in PANELS:
            g = C[(C.transport == tr) & (C.collective == coll) & (C.nodes == n) & (C.ppn == p)]
            if g.empty or g.m_default.isna().any() or \
                    not any(g["m_" + t].notna().all() for t in tables):
                return False
        return True
    if ok(*want):
        return tuple(want)
    for p in sorted(C[C.nodes == 4].ppn.unique(), reverse=True):
        if ok(4, p):
            return (4, int(p))
    return None


def figure(C, tables, lay):
    import matplotlib.pyplot as plt
    A.setup_mpl()
    fig, axes = plt.subplots(1, 4, figsize=(7.16, 2.1), sharex=True)
    style = {t: (A.SLOTS[i], A.MARKERS[i]) for i, t in enumerate(TABLES)}
    for ax, (tr, coll) in zip(axes, PANELS):
        g = C[(C.transport == tr) & (C.collective == coll) & (C.nodes == lay[0]) &
              (C.ppn == lay[1])].sort_values("msg_bytes")
        ax.axhline(1.0, color="#777777", lw=0.8, zorder=1)
        for tb in tables:
            if g["m_" + tb].isna().all():
                continue
            col, mk = style[tb]
            ax.plot(g.msg_bytes, g["m_" + tb] / g.m_default, color=col, lw=1.2, marker=mk, ms=3,
                    label=SHORT[tb] + " " + LABEL[tb].split(") ", 1)[1], zorder=3)
        ax.set_xscale("log", base=2)
        ax.set_yscale("log")
        ax.set_title("%s %s, %dn x %d" % (A.TR_LABEL[tr], coll.capitalize(), *lay), fontsize=8)
        A.size_axis(ax)
        ax.grid(True, which="major", color="#e6e6e6", lw=0.5)
        # plain ratio labels on the log axis (no 9x10^-1 style ticks)
        from matplotlib.ticker import FixedLocator, FuncFormatter, NullLocator
        lo_, hi_ = ax.get_ylim()
        if hi_ / lo_ > 4:   # wide range: coarse, well-spaced ticks
            cand = [0.1, 0.2, 0.3, 0.5, 1.0, 2, 3, 5, 10, 20]
        else:
            cand = [0.5, 0.6, 0.7, 0.8, 0.9, 1.0, 1.2, 1.5, 2]
        tk = [t for t in cand if lo_ <= t <= hi_]
        ax.yaxis.set_major_locator(FixedLocator(tk))
        ax.yaxis.set_minor_locator(NullLocator())
        ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: "%g" % v))
    axes[0].set_ylabel("measured time / default")
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="lower center", ncol=len(labels), fontsize=6.5, frameon=False,
               bbox_to_anchor=(0.5, -0.04))
    fig.tight_layout(rect=(0, 0.08, 1, 1))
    out = out_path("figs", "fig_p6_validation")
    A.save_fig(fig, out.with_suffix(".pdf"))
    fig.savefig(out.with_suffix(".png"), dpi=200)
    plt.close(fig)


def latex(summ, tables, missing=()):
    cols = [("ib", "allgather"), ("ib", "alltoall"), ("ipoib", "allgather"), ("ipoib", "alltoall")]
    L = [r"\begin{tabular}{l" + "r" * 4 + "}", r"\hline",
         r"Table & IB AG & IB A2A & IPoIB AG & IPoIB A2A \\", r"\hline"]
    for tb in tables:
        cells = []
        for k in cols:
            s = summ.get((k[0], k[1], tb))
            cells.append("--" if s is None else r"%+.1f / %+.1f [%d]"
                         % (s["spd"], s["geo"], s["slow_noise_diff"]))
        L.append(SHORT[tb] + " & " + " & ".join(cells) + r" \\")
    L += [r"\hline", r"\end{tabular}"]
    note = ("% Measured speedup over the Open MPI 2.1.1 default, %: mean / geometric mean over all "
            "measured configs [configs where the table's algorithm differs from the default's and was "
            "slower in every repeat]. (a) and (c) cover every measured layout, (b) and (b') the 4-node layouts "
            "only." + ("" if not missing else " Not measured: " + ", ".join(
                "%s %dn x %d" % m for m in missing) + ".") +
            " Source: data/p6_validation_report.txt")
    out_path("tables", "table_p6_validation.tex").write_text(
        note + "\n" + "\n".join(L) + "\n", encoding="utf-8")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default=None)
    ap.add_argument("--out", default=None)
    ap.add_argument("--fig-layout", default="4x16")
    ap.add_argument("--exclude-jobs", nargs="*", default=[],
                    help="ignore rows from these job ids (e.g. a job not finished yet)")
    ap.add_argument("--why-missing", default="",
                    help="reason printed after the list of layouts with no validation data")
    a = ap.parse_args()
    EXCLUDE_JOBS = [str(j) for j in a.exclude_jobs]
    WHY_MISSING = a.why_missing
    if a.src:
        SRC = Path(a.src)
    if a.out:
        OUT = Path(a.out)
        OUT.mkdir(parents=True, exist_ok=True)
    main(tuple(int(x) for x in a.fig_layout.split("x")))
