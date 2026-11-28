#!/usr/bin/env python3
"""Phase 4a: PML-MPI reproduction analysis on one transport (default: IB).

Implements CLAUDE.md Section 7.6 (metrics) and 7.7 (ML) on the Phase 3 sweep CSV
(data/sweep_<transport>.csv, schema of CLAUDE.md 7.5).

What it computes, in order
  1. Config table. A config = (transport, collective, nodes, PPN, message size).
     Time of (config, algorithm) = median over repeats of OMB avg_us.
     Oracle = fastest *forced* algorithm (the library default is not a label; it
     is a selection policy that runs one of the forced algorithms).
  2. Noise. Relative spread of the repeats, (max - min) / median. A config is
     "decidable" when the repeat ranges of the best and second-best algorithm do
     not overlap (every repeat of the best beats every repeat of the second).
     Also: leave-one-repeat-out oracle (pick the best on the other repeats,
     score it on the held-out repeat), i.e. how much exhaustive tuning itself
     loses when re-measured.
  3. Which algorithm the default runs. Open MPI 2.1.1's fixed decision rules
     (coll_tuned_decision_fixed.c, see default_rule()) are checked against the
     measured times: the default's time is compared with the time of the
     algorithm the rule names.
  4. Models (PML-MPI Table II): RF, GradientBoosting, KNN, SVM on the MPI
     features log2(message size), nodes, PPN, nprocs. Hyper-parameters by
     grid search with one-vs-rest ROC AUC cross-validation (as PML-MPI did).
  5. Splits (PML-MPI Table III): random 70/30 (10 seeds) and node split
     (train 1-2 nodes, test 4 nodes). There is no cluster split: one cluster.
  6. Runtime metrics on held-out configs: accuracy, regret = t(choice)/t(oracle)-1
     (mean = PML-MPI's "gap to exhaustive"), speedup over default
     = t(default)/t(choice)-1, factor over random = t(random)/t(choice), where
     t(random) is the expected time of a uniformly random valid algorithm.
  7. Baselines on the same splits: default, random, single best algorithm,
     one message-size threshold rule (two algorithms), oracle.
  8. RF 10-fold out-of-fold predictions (nested grid search) for per-config
     regret, decidable vs undecidable accuracy, and Fig. 2b.
  9. RF Gini feature importance (MPI features only; hardware features are
     constant within one cluster).

Outputs (default transport ib)
  data/p4a_configs_ib.csv      per-config table (times, oracle, noise, default rule)
  data/p4a_predictions_ib.csv  per-config choice and regret of every selector
  data/p4a_runs_ib.csv         per-seed metrics of every split x selector
  data/p4a_report_ib.txt       every number quoted in STATUS / the paper
  paper/figs/fig2a_ib.pdf      time relative to the fastest algorithm, 4 nodes x 16 PPN
  paper/figs/fig2b_ib.pdf      runtime of RF / random / oracle normalised to the default
  paper/tables/table1_ib.tex   Table I (selectors x accuracy / regret)
  paper/tables/table2_ib.tex   our Table II (model comparison)
  paper/tables/table3_ib.tex   our Table III (splits)

Usage
  py analysis/analyze.py                 # full run, 10 seeds (about 10 min on 18 threads)
  py analysis/analyze.py --seeds 2       # quick check
  py analysis/analyze.py --transport ipoib --out-tag ipoib   # same pipeline on IPoIB

Prompts that produced this file are logged in PROMPTS.md (P9).
"""
import argparse
import os
import time
import warnings
from pathlib import Path

# Silence sklearn's small-class warnings here and in joblib worker processes.
os.environ.setdefault("PYTHONWARNINGS", "ignore")
warnings.filterwarnings("ignore")

import numpy as np
import pandas as pd
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import FixedLocator, FuncFormatter, LogLocator, NullLocator
from sklearn.ensemble import GradientBoostingClassifier, RandomForestClassifier
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import GridSearchCV, StratifiedKFold, train_test_split
from sklearn.neighbors import KNeighborsClassifier
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.svm import SVC

ROOT = Path(__file__).resolve().parents[1]
KEY = ["transport", "collective", "nodes", "ppn", "nprocs", "msg_bytes"]
FEATURES = ["log2_msg", "nodes", "ppn", "nprocs"]
COLLS = ["allgather", "alltoall"]
MODELS = ["RF", "GB", "KNN", "SVM"]

# PML-MPI's published numbers (CLAUDE.md Section 5, checked against the paper).
PML = {
    "table2_acc": {"allgather": {"RF": 88.8, "GB": 80.5, "KNN": 64.1, "SVM": 67.3},
                   "alltoall": {"RF": 89.9, "GB": 78.4, "KNN": 61.9, "SVM": 60.4}},
    "random_split": {"allgather": 88.8, "alltoall": 89.9},
    "cluster_split": {"allgather": 84.4, "alltoall": 82.7},
    "node_split": {"allgather": 79.8, "alltoall": 86.7},
    "gap_frontera": {"allgather": 0.6, "alltoall": 5.6},
    "gap_mri": {"allgather": 5.1, "alltoall": 5.8},
    "speedup_default_mri": {"allgather": 6.3, "alltoall": 2.5},
    "x_random_mri": {"allgather": 2.96, "alltoall": 2.76},
}

# Open MPI 2.1.1 coll_tuned fixed decision thresholds, verified against the source the
# cluster's library was built from (ompi/mca/coll/tuned/coll_tuned_decision_fixed.c,
# official 2.1.1 release; quoted with line numbers in data/ompi_default_rules.txt):
#   allgather: line 549, total size (msg * nprocs, MPI_CHAR) < 50000 B
#   alltoall:  lines 125-131, block size < 200 B (with > 12 ranks) and < 3000 B; the
#              200/3000 defaults are set in coll_tuned_component.c lines 57-58 and are
#              what `ompi_info --param coll tuned --level 9` prints on the cluster.
A2A_SMALL, A2A_INTER, AG_TOTAL = 200, 3000, 50000


def default_rule(coll, nprocs, msg):
    """Algorithm Open MPI 2.1.1's fixed rules pick (no dynamic rules, no flags).

    Mirrors ompi_coll_tuned_{allgather,alltoall}_intra_dec_fixed branch for branch,
    including the 2-process special cases and the strict '<' comparisons.
    """
    if nprocs == 2:
        return "two_proc"
    if coll == "allgather":
        if msg * nprocs < AG_TOTAL:
            return "recursive_doubling" if nprocs & (nprocs - 1) == 0 else "bruck"
        return "ring" if nprocs % 2 else "neighbor"
    if msg < A2A_SMALL and nprocs > 12:
        return "modified_bruck"
    if msg < A2A_INTER:
        return "linear"
    return "pairwise"


# --------------------------------------------------------------------------
# 1-3. Config table, noise, default rule
# --------------------------------------------------------------------------
def load_sweep(transport):
    raw = pd.read_csv(ROOT / "data" / f"sweep_{transport}.csv")
    raw["algorithm_name"] = raw["algorithm_name"].astype(str)
    return raw


def config_table(raw):
    """One row per config: median / min / max time per algorithm, oracle, noise."""
    g = raw.groupby(KEY + ["algorithm_name"])["avg_us"]
    agg = g.agg(med="median", lo="min", hi="max", nrep="count").reset_index()
    med = agg.pivot_table(index=KEY, columns="algorithm_name", values="med")
    lo = agg.pivot_table(index=KEY, columns="algorithm_name", values="lo")
    hi = agg.pivot_table(index=KEY, columns="algorithm_name", values="hi")
    nrep = agg.pivot_table(index=KEY, columns="algorithm_name", values="nrep")
    algs = sorted(a for a in med.columns if a != "default")
    F = med[algs].to_numpy(float)
    Finf = np.where(np.isnan(F), np.inf, F)
    order = np.argsort(Finf, axis=1)
    r = np.arange(len(F))
    b, s = order[:, 0], order[:, 1]
    cfg = med.index.to_frame(index=False)
    for a in algs + ["default"]:
        cfg["t:" + a] = med[a].to_numpy()
    cfg["n_valid"] = np.isfinite(Finf).sum(axis=1)
    cfg["oracle"] = np.array(algs, dtype=object)[b]
    cfg["second"] = np.array(algs, dtype=object)[s]
    cfg["t_oracle"] = F[r, b]
    cfg["t_second"] = F[r, s]
    cfg["gap2"] = cfg["t_second"] / cfg["t_oracle"] - 1
    LO, HI = lo[algs].to_numpy(float), hi[algs].to_numpy(float)
    cfg["noise_oracle"] = (HI[r, b] - LO[r, b]) / F[r, b]
    spread = (HI - LO) / F
    cfg["noise_median_alg"] = np.nanmedian(spread, axis=1)
    cfg["decidable"] = HI[r, b] < LO[r, s]
    cfg["t_default"] = med["default"].to_numpy()
    cfg["noise_default"] = ((hi["default"] - lo["default"]) / med["default"]).to_numpy()
    cfg["t_random"] = np.nanmean(F, axis=1)  # expected time of a random valid pick
    cfg["min_repeats"] = nrep.min(axis=1).to_numpy()
    cfg["log2_msg"] = np.log2(cfg["msg_bytes"]).astype(float)
    cfg["default_rule"] = [default_rule(c, n, m) for c, n, m in
                           zip(cfg.collective, cfg.nprocs, cfg.msg_bytes)]
    cfg["t_rule_alg"] = [cfg.at[i, "t:" + a] for i, a in enumerate(cfg.default_rule)]
    cfg["default_over_rule"] = cfg["t_default"] / cfg["t_rule_alg"]
    # nearest forced algorithm to the default's time (empirical check of the rule)
    dist = np.abs(np.log(Finf / cfg["t_default"].to_numpy()[:, None]))
    cfg["default_nearest"] = np.array(algs, dtype=object)[np.argmin(dist, axis=1)]
    return cfg, algs


def loro_oracle(raw):
    """Leave-one-repeat-out oracle: choose on the other repeats, score on the held-out one."""
    forced = raw[raw.algorithm_name != "default"]
    P = forced.pivot_table(index=KEY + ["repeat_id"], columns="algorithm_name",
                           values="avg_us")
    out = []
    for keys, blk in P.groupby(level=list(range(len(KEY)))):
        A = blk.to_numpy(float)  # repeats x algorithms
        reps = len(A)
        for i in range(reps):
            others = np.nanmedian(np.delete(A, i, axis=0), axis=0)
            others = np.where(np.isnan(others), np.inf, others)
            held = A[i]
            c = int(np.argmin(others))
            out.append(dict(zip(KEY, keys), regret=held[c] / np.nanmin(held) - 1,
                            same=c == int(np.nanargmin(held))))
    return pd.DataFrame(out)


# --------------------------------------------------------------------------
# 4-8. Selectors and evaluation
# --------------------------------------------------------------------------
def auc_ovr(est, X, y):
    """Macro one-vs-rest ROC AUC that tolerates classes missing from a fold."""
    proba = est.predict_proba(X)
    classes = list(est.classes_)
    y = np.asarray(y)
    vals = []
    for c in np.unique(y):
        pos = y == c
        if pos.all() or not pos.any():
            continue
        score = proba[:, classes.index(c)] if c in classes else np.zeros(len(y))
        vals.append(roc_auc_score(pos, score))
    return float(np.mean(vals)) if vals else np.nan


def make_models(seed):
    return {
        "RF": (RandomForestClassifier(n_estimators=200, random_state=seed),
               {"max_depth": [None, 6], "min_samples_leaf": [1, 2, 4],
                "max_features": ["sqrt", None]}),
        "GB": (GradientBoostingClassifier(random_state=seed),
               {"n_estimators": [100, 300], "learning_rate": [0.05, 0.1],
                "max_depth": [2, 3]}),
        "KNN": (Pipeline([("sc", StandardScaler()), ("m", KNeighborsClassifier())]),
                {"m__n_neighbors": [3, 5, 9, 15], "m__weights": ["uniform", "distance"]}),
        "SVM": (Pipeline([("sc", StandardScaler()),
                          ("m", SVC(probability=True, random_state=seed))]),
                {"m__C": [0.1, 1, 10, 100], "m__gamma": ["scale", 0.1, 1.0]}),
    }


def grid(model, seed, jobs):
    est, params = make_models(seed)[model]
    return GridSearchCV(est, params, scoring=auc_ovr, n_jobs=jobs, refit=True,
                        cv=StratifiedKFold(5, shuffle=True, random_state=seed),
                        error_score=np.nan)


def strat_labels(y):
    """Labels for stratified splitting; classes with one member are pooled."""
    y = pd.Series(np.asarray(y, dtype=object))
    vc = y.value_counts()
    s = y.where(y.map(vc) >= 2, "_rare")
    if (s == "_rare").sum() == 1:
        s = s.replace("_rare", vc.index[0])
    return s.to_numpy()


def X_of(df):
    return df[FEATURES].to_numpy(float)


def times_of(df, labels):
    """Measured time of each chosen algorithm; NaN where it is not valid."""
    out = np.full(len(df), np.nan)
    for k, (i, a) in enumerate(zip(df.index, labels)):
        col = "t:" + str(a)
        if col in df.columns:
            out[k] = df.at[i, col]
    return out


def score(df, labels, times=None, acc=None):
    """Accuracy, regret, speedup over default, factor over random for one selector."""
    t = times_of(df, labels) if times is None else np.asarray(times, float)
    invalid = np.isnan(t)
    t = np.where(invalid, df["t_default"].to_numpy(), t)  # invalid pick -> library default
    reg = t / df["t_oracle"].to_numpy() - 1
    if acc is None:
        acc = float(np.mean(np.asarray(labels, dtype=object) == df["oracle"].to_numpy()))
    return dict(acc=100 * acc, regret_mean=100 * reg.mean(), regret_median=100 * np.median(reg),
                regret_max=100 * reg.max(),
                spd_default=100 * np.mean(df["t_default"].to_numpy() / t - 1),
                x_random=float(np.mean(df["t_random"].to_numpy() / t)),
                n_invalid=int(invalid.sum()), n=len(df)), t


def common_algs(df, algs):
    """Algorithms valid in every config of df (two_proc is not)."""
    return [a for a in algs if df["t:" + a].notna().all()]


def fit_single_best(train, algs):
    cand = common_algs(train, algs)
    reg = {a: np.mean(train["t:" + a] / train["t_oracle"] - 1) for a in cand}
    return min(reg, key=reg.get)


def fit_threshold(train, algs):
    """Best (T, A, B): algorithm A below message size T, B at or above."""
    cand = common_algs(train, algs)
    R = np.column_stack([train["t:" + a] / train["t_oracle"] - 1 for a in cand])
    m = train["msg_bytes"].to_numpy()
    best = None
    for T in sorted(train["msg_bytes"].unique())[1:]:
        small = m < T
        sa, sb = R[small].sum(axis=0), R[~small].sum(axis=0)
        ia, ib = int(np.argmin(sa)), int(np.argmin(sb))
        tot = sa[ia] + sb[ib]
        if best is None or tot < best[0]:
            best = (tot, int(T), cand[ia], cand[ib])
    return best[1:]


def apply_threshold(df, rule):
    T, A, B = rule
    return np.where(df["msg_bytes"].to_numpy() < T, A, B)


def baselines(train, test, algs):
    """Scores of the non-ML selectors on test (rules fitted on train)."""
    res = {}
    res["Default"], _ = score(test, test["default_rule"].to_numpy(), times=test["t_default"],
                              acc=np.mean(test["default_rule"] == test["oracle"]))
    res["Random"], _ = score(test, None, times=test["t_random"],
                             acc=np.mean(1.0 / test["n_valid"]))
    sb = fit_single_best(train, algs)
    res["Single best"], _ = score(test, np.full(len(test), sb, dtype=object))
    res["Single best"]["rule"] = sb
    th = fit_threshold(train, algs)
    res["Threshold"], _ = score(test, apply_threshold(test, th))
    res["Threshold"]["rule"] = "%s < %d B <= %s" % (th[1], th[0], th[2])
    res["Oracle"], _ = score(test, test["oracle"].to_numpy())
    return res


def run_split(name, coll, train, test, algs, seed, jobs, models, rows):
    for sel, r in baselines(train, test, algs).items():
        rows.append(dict(split=name, collective=coll, seed=seed, selector=sel, **r))
    ytr = train["oracle"].to_numpy(dtype=object)
    for mname in models:
        gs = grid(mname, seed, jobs)
        gs.fit(X_of(train), ytr)
        p = gs.predict(X_of(test))
        r, t = score(test, p)
        r["cv_auc"] = gs.best_score_
        r["test_auc"] = auc_ovr(gs.best_estimator_, X_of(test), test["oracle"].to_numpy())
        r["params"] = str(gs.best_params_)
        rows.append(dict(split=name, collective=coll, seed=seed, selector=mname, **r))


def oof_rf(sub, seed, jobs):
    """10-fold out-of-fold RF predictions, grid search nested inside each fold."""
    X, y = X_of(sub), sub["oracle"].to_numpy(dtype=object)
    pred = np.empty(len(y), dtype=object)
    outer = StratifiedKFold(10, shuffle=True, random_state=seed)
    for tr, te in outer.split(X, strat_labels(y)):
        gs = grid("RF", seed, jobs)
        gs.fit(X[tr], y[tr])
        pred[te] = gs.predict(X[te])
    return pred


# --------------------------------------------------------------------------
# Figures (palette: dataviz reference light slots 1-5, validated; markers are
# the secondary encoding, so identity never rests on colour alone)
# --------------------------------------------------------------------------
SLOTS = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4"]
INK, INK2, GRID = "#0b0b0b", "#52514e", "#e4e3df"
ALG_STYLE = {
    "allgather": [("linear", "Linear"), ("bruck", "Bruck"),
                  ("recursive_doubling", "Rec. doubling"), ("ring", "Ring"),
                  ("neighbor", "Neighbor exch.")],
    "alltoall": [("linear", "Linear"), ("modified_bruck", "Mod. Bruck"),
                 ("pairwise", "Pairwise"), ("linear_sync", "Linear sync")],
}
MARKERS = ["o", "s", "^", "D", "v"]


def setup_mpl():
    plt.rcParams.update({
        "font.family": "serif", "font.serif": ["Times New Roman", "DejaVu Serif"],
        "font.size": 7, "axes.titlesize": 7.5, "axes.labelsize": 7,
        "xtick.labelsize": 6.5, "ytick.labelsize": 6.5, "legend.fontsize": 6.3,
        "axes.edgecolor": INK2, "axes.labelcolor": INK, "xtick.color": INK2,
        "ytick.color": INK2, "axes.linewidth": 0.6, "lines.linewidth": 1.2,
        "lines.markersize": 3.2, "pdf.fonttype": 42, "ps.fonttype": 42,
        "axes.spines.top": False, "axes.spines.right": False,
    })


def size_axis(ax):
    ax.set_xscale("log", base=2)
    ticks = [1, 16, 256, 4096, 65536, 1048576]
    ax.xaxis.set_major_locator(FixedLocator(ticks))
    ax.xaxis.set_minor_locator(NullLocator())
    lab = {1: "1", 16: "16", 256: "256", 4096: "4K", 65536: "64K", 1048576: "1M"}
    ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _: lab.get(int(round(v)), "")))
    ax.set_xlabel("Message size (bytes)")
    ax.grid(True, which="major", color=GRID, linewidth=0.5)
    ax.set_axisbelow(True)


def ratio_axis(ax):
    ax.set_yscale("log")
    ax.yaxis.set_major_locator(LogLocator(base=10, subs=(1.0, 1.5, 2.0, 3.0, 5.0, 7.0)))
    ax.yaxis.set_minor_locator(NullLocator())
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: ("%g" % v)))


def fig2a(cfg, path, transport, nodes=4, ppn=16):
    setup_mpl()
    fig, axes = plt.subplots(1, 2, figsize=(7.0, 2.7), constrained_layout=True)
    for ax, coll in zip(axes, COLLS):
        d = cfg[(cfg.collective == coll) & (cfg.nodes == nodes) & (cfg.ppn == ppn)]
        d = d.sort_values("msg_bytes")
        for k, (a, label) in enumerate(ALG_STYLE[coll]):
            ax.plot(d.msg_bytes, d["t:" + a] / d.t_oracle, color=SLOTS[k],
                    marker=MARKERS[k], label=label, markeredgewidth=0)
        ax.plot(d.msg_bytes, d.t_default / d.t_oracle, color=INK, ls="--",
                lw=0.9, label="Library default")
        size_axis(ax)
        ratio_axis(ax)
        ax.set_ylabel("Time / fastest algorithm")
        ax.set_title("%s, %s, %d nodes x %d PPN (%d ranks)"
                     % (coll.capitalize(), transport.upper(), nodes, ppn, nodes * ppn))
        ax.legend(ncol=3, frameon=False, loc="upper center", bbox_to_anchor=(0.5, -0.22),
                  handlelength=2.2, columnspacing=1.2)
    fig.savefig(path)
    plt.close(fig)


def fig2b(cfg, pred, path, transport, nodes=4, ppn=16):
    setup_mpl()
    fig, axes = plt.subplots(1, 2, figsize=(7.0, 2.6), constrained_layout=True)
    for ax, coll in zip(axes, COLLS):
        sel = (cfg.collective == coll) & (cfg.nodes == nodes) & (cfg.ppn == ppn)
        d = cfg[sel].sort_values("msg_bytes")
        p = pred.loc[d.index]
        x = d.msg_bytes
        ax.axhline(1.0, color=INK2, lw=0.8, label="Library default (= 1)")
        ax.plot(x, d.t_random / d.t_default, color=INK2, ls=":", marker="x",
                markersize=3, lw=0.9, label="Random choice (expected)")
        ax.plot(x, p["norm_rf_node"], color=SLOTS[0], marker="o", markeredgewidth=0,
                label="RF, node split (trained on 1-2 nodes)")
        ax.plot(x, p["norm_rf_oof"], color=SLOTS[1], marker="s", markeredgewidth=0,
                label="RF, 10-fold held out")
        ax.plot(x, d.t_oracle / d.t_default, color=INK, marker="^", lw=0.9,
                markeredgewidth=0, label="Exhaustive best (oracle)")
        ax.axvline(32768, color="#b9b8b2", lw=0.8, ls="--",
                   label="32 KiB: end of PML-MPI's plotted range")
        size_axis(ax)
        ratio_axis(ax)
        ax.set_ylabel("Runtime / library default")
        ax.set_title("%s, %s, %d nodes x %d PPN" % (coll.capitalize(), transport.upper(),
                                                     nodes, ppn))
    h, l = axes[0].get_legend_handles_labels()
    fig.legend(h, l, ncol=3, frameon=False, loc="outside lower center", columnspacing=1.5)
    fig.savefig(path)
    plt.close(fig)


# --------------------------------------------------------------------------
# Tables
# --------------------------------------------------------------------------
def f1(v):
    return "--" if v is None or (isinstance(v, float) and np.isnan(v)) else "%.1f" % v


def table1_tex(S, transport, seeds):
    def row(label, split, sel, pml_acc=None, pml_reg=None):
        cells = []
        for coll in COLLS:
            r = S[(split, coll, sel)]
            a = f1(r["acc"]) + (" (%s)" % f1(pml_acc[coll]) if pml_acc else "")
            g = f1(r["regret_mean"]) + (" (%s$^a$)" % f1(pml_reg[coll]) if pml_reg else "")
            cells += [a, g]
        return label + " & " + " & ".join(cells) + r" \\"

    L = [r"% Generated by analysis/analyze.py -- do not edit by hand.",
         r"\begin{table}[t]", r"\centering",
         r"\caption{Algorithm selection on our cluster (%s, Open MPI 2.1.1, 1--4 nodes, "
         r"PPN 2--16, 1\,B--1\,MiB). Acc.: the selector picks the measured fastest "
         r"algorithm. Regret: mean slowdown versus that fastest algorithm (PML-MPI's "
         r"``gap to exhaustive tuning''). Mean of %d seeds. PML-MPI's numbers in "
         r"parentheses.}" % (transport.upper(), seeds),
         r"\label{tab:main}", r"\footnotesize", r"\setlength{\tabcolsep}{3pt}",
         r"\begin{tabular}{@{}lrrrr@{}}", r"\toprule",
         r" & \multicolumn{2}{c}{Allgather} & \multicolumn{2}{c}{Alltoall} \\",
         r"\cmidrule(lr){2-3}\cmidrule(l){4-5}",
         r"Selector & Acc.\,\% & Regret\,\% & Acc.\,\% & Regret\,\% \\", r"\midrule",
         r"\multicolumn{5}{@{}l}{\emph{Random 70/30 split, all configurations (test set)}} \\"]
    L.append(row("Library default", "random", "Default"))
    L.append(row("Random choice", "random", "Random"))
    L.append(row("Single best algorithm", "random", "Single best"))
    L.append(row("One size threshold", "random", "Threshold"))
    L.append(row("Random forest", "random", "RF", PML["random_split"], PML["gap_mri"]))
    L.append(row("Exhaustive (oracle)", "random", "Oracle"))
    L.append(r"\midrule")
    L.append(r"\multicolumn{5}{@{}l}{\emph{Node split: train on 1--2 nodes, test on 4 nodes}} \\")
    L.append(row("Library default", "node", "Default"))
    L.append(row("Random choice", "node", "Random"))
    L.append(row("Single best algorithm", "node", "Single best"))
    L.append(row("One size threshold", "node", "Threshold"))
    L.append(row("Random forest", "node", "RF", PML["node_split"]))
    L += [r"\bottomrule", r"\end{tabular}",
          r"\\[2pt]{\scriptsize $^a$PML-MPI's gap to exhaustive tuning on MRI, from its "
          r"runtime evaluation (not a data split).}",
          r"\end{table}"]
    return "\n".join(L) + "\n"


def table2_tex(S, transport, seeds):
    L = [r"% Generated by analysis/analyze.py -- do not edit by hand.",
         r"\begin{table}[t]", r"\centering",
         r"\caption{Model comparison (%s, random 70/30 split, mean $\pm$ s.d. over %d "
         r"seeds; hyper-parameters by ROC AUC cross-validation). PML-MPI's test accuracy "
         r"in parentheses.}" % (transport.upper(), seeds),
         r"\label{tab:models}", r"\footnotesize", r"\setlength{\tabcolsep}{3pt}",
         r"\begin{tabular}{@{}lrrrr@{}}", r"\toprule",
         r" & \multicolumn{2}{c}{Allgather} & \multicolumn{2}{c}{Alltoall} \\",
         r"\cmidrule(lr){2-3}\cmidrule(l){4-5}",
         r"Model & Acc.\,\% & CV AUC & Acc.\,\% & CV AUC \\", r"\midrule"]
    for m in MODELS:
        cells = []
        for coll in COLLS:
            r = S[("random", coll, m)]
            cells.append(r"%.1f$\pm$%.1f (%.1f)" % (r["acc"], r["acc_sd"],
                                                     PML["table2_acc"][coll][m]))
            cells.append("%.3f" % r["cv_auc"])
        L.append(m + " & " + " & ".join(cells) + r" \\")
    L += [r"\bottomrule", r"\end{tabular}", r"\end{table}"]
    return "\n".join(L) + "\n"


def table3_tex(S, transport, seeds):
    L = [r"% Generated by analysis/analyze.py -- do not edit by hand.",
         r"\begin{table}[t]", r"\centering",
         r"\caption{RF accuracy per data split (%s, mean $\pm$ s.d. over %d seeds) "
         r"next to PML-MPI's Table III.}" % (transport.upper(), seeds),
         r"\label{tab:splits}", r"\footnotesize", r"\setlength{\tabcolsep}{3pt}",
         r"\begin{tabular}{@{}lrrrr@{}}", r"\toprule",
         r" & \multicolumn{2}{c}{Ours} & \multicolumn{2}{c}{PML-MPI} \\",
         r"\cmidrule(lr){2-3}\cmidrule(l){4-5}",
         r"Split & Allgather & Alltoall & Allgather & Alltoall \\", r"\midrule"]
    for label, split, pkey in [("Random 70/30", "random", "random_split"),
                               ("Cluster split", None, "cluster_split"),
                               ("Node split", "node", "node_split")]:
        if split is None:
            ours = [r"\multicolumn{2}{c}{n/a (one cluster)}"]
        else:
            ours = [r"%.1f$\pm$%.1f" % (S[(split, c, "RF")]["acc"], S[(split, c, "RF")]["acc_sd"])
                    for c in COLLS]
        L.append(label + " & " + " & ".join(ours) + " & " +
                 " & ".join(f1(PML[pkey][c]) for c in COLLS) + r" \\")
    L += [r"\bottomrule", r"\end{tabular}",
          r"\\[2pt]{\scriptsize Node split: ours trains on 1--2 nodes and tests on 4; "
          r"PML-MPI trained on 1/2/4/8 (Frontera) or 1/2/4 nodes (MRI) and tested on 16 or 8.}",
          r"\end{table}"]
    return "\n".join(L) + "\n"


# --------------------------------------------------------------------------
# Summaries and output files
# --------------------------------------------------------------------------
NUM = ["n", "acc", "regret_mean", "regret_median", "regret_max", "spd_default", "x_random",
       "cv_auc", "test_auc", "n_invalid"]


def summarize(runs):
    """Mean and s.d. over seeds per (split, collective, selector)."""
    S = {}
    for (split, coll, sel), g in runs.groupby(["split", "collective", "selector"]):
        d = {k: g[k].mean() for k in NUM if k in g}
        d.update({k + "_sd": g[k].std() for k in NUM if k in g})
        if "rule" in g and g["rule"].notna().any():
            d["rules"] = g["rule"].value_counts().to_dict()
        if "params" in g and g["params"].notna().any():
            d["params"] = g["params"].value_counts().index[0]
        S[(split, coll, sel)] = d
    return S


def write_text(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def write_figs_tables(cfg, pred, S, transport, tag, nseeds):
    fig2a(cfg, ROOT / "paper" / "figs" / f"fig2a_{tag}.pdf", transport)
    fig2b(cfg, pred, ROOT / "paper" / "figs" / f"fig2b_{tag}.pdf", transport)
    for k, fn in [(1, table1_tex), (2, table2_tex), (3, table3_tex)]:
        write_text(ROOT / "paper" / "tables" / f"table{k}_{tag}.tex", fn(S, transport, nseeds))


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--transport", default="ib", choices=["ib", "ipoib"])
    ap.add_argument("--seeds", type=int, default=10)
    ap.add_argument("--jobs", type=int, default=-1, help="joblib workers for grid search")
    ap.add_argument("--out-tag", default=None, help="suffix of output files (default: transport)")
    ap.add_argument("--replot", action="store_true",
                    help="only rebuild figures and tables from the saved data/p4a_*_<tag>.csv")
    a = ap.parse_args()
    tag = a.out_tag or a.transport
    t0 = time.time()
    seeds = list(range(a.seeds))
    (ROOT / "paper" / "figs").mkdir(parents=True, exist_ok=True)
    (ROOT / "paper" / "tables").mkdir(parents=True, exist_ok=True)
    if a.replot:
        cfg = pd.read_csv(ROOT / "data" / f"p4a_configs_{tag}.csv")
        pred = pd.read_csv(ROOT / "data" / f"p4a_predictions_{tag}.csv")
        runs = pd.read_csv(ROOT / "data" / f"p4a_runs_{tag}.csv")
        assert (pred[KEY].to_numpy() == cfg[KEY].to_numpy()).all(), "row order changed"
        write_figs_tables(cfg, pred, summarize(runs), a.transport, tag, runs.seed.nunique())
        print("Rebuilt paper/figs/fig2{a,b}_%s.pdf and paper/tables/table{1,2,3}_%s.tex"
              % (tag, tag))
        return
    rep = []

    def say(s=""):
        print(s, flush=True)
        rep.append(s)

    raw = load_sweep(a.transport)
    cfg, algs_all = config_table(raw)
    say("Phase 4a analysis, transport %s (analysis/analyze.py, %s)"
        % (a.transport, time.strftime("%Y-%m-%d %H:%M")))
    say("Source: data/sweep_%s.csv, %d rows, %d launches, %d configs"
        % (a.transport, len(raw), raw.groupby(["job_id", "collective", "algorithm_id", "nodes",
                                               "ppn", "repeat_id"]).ngroups, len(cfg)))
    say("Repeats per (config, algorithm): min %d, max %d. iters values: %s"
        % (cfg.min_repeats.min(), cfg.min_repeats.max(),
           sorted(raw.iters.unique().tolist())))
    say("Hosts: " + "; ".join("%d node(s): %s" % (n, ", ".join(sorted(g.hosts.unique())))
                              for n, g in raw.groupby("nodes")))
    say()

    # ---- 2. oracle and noise ----------------------------------------------
    say("== 1. Oracle and noise (CLAUDE.md 7.6) ==")
    lo_df = loro_oracle(raw)
    for coll in COLLS:
        c = cfg[cfg.collective == coll]
        say("[%s] %d configs; forced algorithms: %s" % (coll, len(c), ", ".join(
            a for a in algs_all if c["t:" + a].notna().any())))
        vc = c.oracle.value_counts()
        say("  oracle counts: " + ", ".join("%s %d" % (k, v) for k, v in vc.items()))
        say("  repeat spread (max-min)/median: oracle alg median %.2f%%, p90 %.2f%%; "
            "all algs median %.2f%%"
            % (100 * c.noise_oracle.median(), 100 * c.noise_oracle.quantile(0.9),
               100 * c.noise_median_alg.median()))
        say("  best vs second-best gap: median %.2f%%, p25 %.2f%%, p75 %.2f%%; "
            "gap < 2%% in %d of %d configs"
            % (100 * c.gap2.median(), 100 * c.gap2.quantile(.25), 100 * c.gap2.quantile(.75),
               (c.gap2 < 0.02).sum(), len(c)))
        say("  decidable (repeat ranges of best and second do not overlap): %d of %d (%.1f%%)"
            % (c.decidable.sum(), len(c), 100 * c.decidable.mean()))
        l = lo_df[lo_df.collective == coll]
        say("  leave-one-repeat-out oracle: same pick as held-out repeat's best %.1f%%; "
            "regret on held-out repeat mean %.2f%%, median %.2f%%"
            % (100 * l.same.mean(), 100 * l.regret.mean(), 100 * l.regret.median()))
        for n in sorted(c.nodes.unique()):
            cn = c[c.nodes == n]
            say("    %d node(s): decidable %.1f%%, oracle spread median %.2f%%"
                % (n, 100 * cn.decidable.mean(), 100 * cn.noise_oracle.median()))
    say()

    # ---- 3. default rule check --------------------------------------------
    say("== 2. What the library default runs (Open MPI 2.1.1 fixed rules) ==")
    for coll in COLLS:
        c = cfg[cfg.collective == coll]
        r = c.default_over_rule
        say("[%s] t(default)/t(rule's algorithm): median %.3f, within +-5%% in %d of %d, "
            "within +-10%% in %d; nearest forced algorithm = rule's in %d of %d"
            % (coll, r.median(), (np.abs(r - 1) <= .05).sum(), len(c),
               (np.abs(r - 1) <= .10).sum(), (c.default_nearest == c.default_rule).sum(), len(c)))
        bad = c[np.abs(r - 1) > .10]
        for _, b in bad.iterrows():
            say("    off by >10%%: %dn x %d ppn, %d B: rule %s, ratio %.2f, nearest %s"
                % (b.nodes, b.ppn, b.msg_bytes, b.default_rule, b.default_over_rule,
                   b.default_nearest))
        say("  default picks the oracle in %d of %d configs (%.1f%%); default regret mean "
            "%.2f%%, median %.2f%%, max %.1f%%"
            % ((c.default_rule == c.oracle).sum(), len(c), 100 * (c.default_rule == c.oracle).mean(),
               100 * (c.t_default / c.t_oracle - 1).mean(),
               100 * (c.t_default / c.t_oracle - 1).median(),
               100 * (c.t_default / c.t_oracle - 1).max()))
        say("  oracle's speedup over default (upper bound for any selector): mean %.2f%%, "
            "1 B-32 KiB only %.2f%%"
            % (100 * (c.t_default / c.t_oracle - 1).mean(),
               100 * (c.t_default / c.t_oracle - 1)[c.msg_bytes <= 32768].mean()))
    say()

    # ---- 4-7. splits -------------------------------------------------------
    rows = []
    for coll in COLLS:
        sub = cfg[cfg.collective == coll]
        algs = [x for x in algs_all if sub["t:" + x].notna().any()]
        for seed in seeds:
            tr, te = train_test_split(sub, test_size=0.3, random_state=seed,
                                      stratify=strat_labels(sub.oracle))
            run_split("random", coll, tr, te, algs, seed, a.jobs, MODELS, rows)
            trn, ten = sub[sub.nodes <= 2], sub[sub.nodes == 4]
            run_split("node", coll, trn, ten, algs, seed, a.jobs, MODELS, rows)
            print("  %s seed %d done (%.0f s)" % (coll, seed, time.time() - t0), flush=True)
    runs = pd.DataFrame(rows)
    runs.to_csv(ROOT / "data" / f"p4a_runs_{tag}.csv", index=False)

    S = summarize(runs)

    order = ["Default", "Random", "Single best", "Threshold"] + MODELS + ["Oracle"]
    for split, title in [("random", "Random 70/30 split (test sets, mean +- s.d. over %d seeds)"
                          % len(seeds)),
                         ("node", "Node split: train 1-2 nodes, test 4 nodes (mean +- s.d. over "
                          "%d model seeds)" % len(seeds))]:
        say("== 3. %s ==" % title)
        for coll in COLLS:
            say("[%s] n_test = %d" % (coll, S[(split, coll, "Oracle")]["n"]))
            say("  %-12s %13s %14s %9s %9s %13s %9s %7s %7s"
                % ("selector", "acc %", "regret mean %", "median", "max", "spd vs def %",
                   "x random", "CV AUC", "invalid"))
            for sel in order:
                r = S[(split, coll, sel)]
                say("  %-12s %6.1f +-%4.1f %7.2f +-%5.2f %9.2f %9.1f %6.2f +-%4.2f %9.2f %7s %7.1f"
                    % (sel, r["acc"], r["acc_sd"], r["regret_mean"], r["regret_mean_sd"],
                       r["regret_median"], r["regret_max"], r["spd_default"], r["spd_default_sd"],
                       r["x_random"], ("%.3f" % r["cv_auc"]) if "cv_auc" in r and
                       not np.isnan(r.get("cv_auc", np.nan)) else "--", r["n_invalid"]))
            for sel in ["Single best", "Threshold"]:
                say("  %s rules chosen: %s" % (sel, S[(split, coll, sel)]["rules"]))
            say("  RF most common best params: %s" % S[(split, coll, "RF")]["params"])
        say()

    # ---- 8. out-of-fold RF ---------------------------------------------------
    say("== 4. RF 10-fold out-of-fold predictions (nested grid search), %d seeds ==" % len(seeds))
    oof_rows = []
    pred = pd.DataFrame(index=cfg.index)
    pred["rf_oof_choice_seed0"] = None
    norm_oof = pd.DataFrame(index=cfg.index, columns=seeds, dtype=float)
    reg_oof = pd.DataFrame(index=cfg.index, columns=seeds, dtype=float)
    hit_oof = pd.DataFrame(index=cfg.index, columns=seeds, dtype=float)
    for coll in COLLS:
        sub = cfg[cfg.collective == coll]
        for seed in seeds:
            p = oof_rf(sub, seed, a.jobs)
            r, t = score(sub, p)
            norm_oof.loc[sub.index, seed] = t / sub.t_default.to_numpy()
            reg_oof.loc[sub.index, seed] = t / sub.t_oracle.to_numpy() - 1
            hit_oof.loc[sub.index, seed] = (p == sub.oracle.to_numpy()).astype(float)
            if seed == 0:
                pred.loc[sub.index, "rf_oof_choice_seed0"] = p
            oof_rows.append(dict(collective=coll, seed=seed, **r))
            print("  OOF %s seed %d done (%.0f s)" % (coll, seed, time.time() - t0), flush=True)
    oof = pd.DataFrame(oof_rows)
    pred["norm_rf_oof"] = norm_oof.mean(axis=1)
    pred["regret_rf_oof"] = reg_oof.mean(axis=1)
    pred["acc_rf_oof"] = hit_oof.mean(axis=1)
    for coll in COLLS:
        o = oof[oof.collective == coll]
        c = cfg[cfg.collective == coll]
        say("[%s] acc %.1f +- %.1f%%, regret mean %.2f%% (median %.2f%%), speedup over default "
            "%.2f%%, x random %.2f"
            % (coll, o.acc.mean(), o.acc.std(), o.regret_mean.mean(), o.regret_median.mean(),
               o.spd_default.mean(), o.x_random.mean()))
        dec = c.decidable
        say("  decidable configs (%d): RF acc %.1f%%, regret mean %.2f%%; default acc %.1f%%, "
            "regret %.2f%%"
            % (dec.sum(), 100 * pred.loc[c.index[dec], "acc_rf_oof"].mean(),
               100 * pred.loc[c.index[dec], "regret_rf_oof"].mean(),
               100 * (c.default_rule == c.oracle)[dec].mean(),
               100 * (c.t_default / c.t_oracle - 1)[dec].mean()))
        say("  undecidable configs (%d): RF acc %.1f%%, regret mean %.2f%%; default acc %.1f%%, "
            "regret %.2f%%"
            % ((~dec).sum(), 100 * pred.loc[c.index[~dec], "acc_rf_oof"].mean(),
               100 * pred.loc[c.index[~dec], "regret_rf_oof"].mean(),
               100 * (c.default_rule == c.oracle)[~dec].mean(),
               100 * (c.t_default / c.t_oracle - 1)[~dec].mean()))
        say("  per (nodes x PPN), mean over 21 sizes: speedup over default of RF (OOF) / oracle; "
            "RF regret")
        for (n, pp), g in c.groupby(["nodes", "ppn"]):
            rf_spd = (1 / norm_oof.loc[g.index].astype(float) - 1).mean(axis=1).mean()
            say("    %dn x %2d: RF %+6.2f%%  oracle %+6.2f%%  RF regret %5.2f%%  default regret %6.2f%%"
                % (n, pp, 100 * rf_spd, 100 * (g.t_default / g.t_oracle - 1).mean(),
                   100 * pred.loc[g.index, "regret_rf_oof"].mean(),
                   100 * (g.t_default / g.t_oracle - 1).mean()))
    say()

    # ---- node-split RF predictions for the 4-node configs (per size, Fig. 2b)
    node_norm = pd.DataFrame(index=cfg.index, columns=seeds, dtype=float)
    node_reg = pd.DataFrame(index=cfg.index, columns=seeds, dtype=float)
    for coll in COLLS:
        sub = cfg[cfg.collective == coll]
        trn, ten = sub[sub.nodes <= 2], sub[sub.nodes == 4]
        for seed in seeds:
            gs = grid("RF", seed, a.jobs).fit(X_of(trn), trn.oracle.to_numpy(dtype=object))
            p = gs.predict(X_of(ten))
            _, t = score(ten, p)
            node_norm.loc[ten.index, seed] = t / ten.t_default.to_numpy()
            node_reg.loc[ten.index, seed] = t / ten.t_oracle.to_numpy() - 1
            if seed == 0:
                pred.loc[ten.index, "rf_node_choice_seed0"] = p
    pred["norm_rf_node"] = node_norm.mean(axis=1)
    pred["regret_rf_node"] = node_reg.mean(axis=1)

    say("== 5. Per message size at 4 nodes x 16 PPN (the largest scale we have) ==")
    for coll in COLLS:
        d = cfg[(cfg.collective == coll) & (cfg.nodes == 4) & (cfg.ppn == 16)].sort_values("msg_bytes")
        say("[%s]  %8s %-18s %-18s %8s %8s %8s %8s %7s"
            % (coll, "bytes", "oracle", "default runs", "def reg%", "RFnode%", "RFoof%",
               "rand x", "decid."))
        for i, r in d.iterrows():
            say("   %8d %-18s %-18s %8.1f %8.1f %8.1f %8.2f %7s"
                % (r.msg_bytes, r.oracle, r.default_rule, 100 * (r.t_default / r.t_oracle - 1),
                   100 * pred.at[i, "regret_rf_node"], 100 * pred.at[i, "regret_rf_oof"],
                   r.t_random / r.t_oracle, "yes" if r.decidable else "no"))
        rf_x_def = (1.0 / node_norm.loc[d.index].astype(float)).mean(axis=1).to_numpy()
        say("  RF node split vs default: mean speedup %.2f%%, best %.2fx, worst %.2fx; "
            "1 B-32 KiB mean %.2f%%"
            % (100 * np.mean(rf_x_def - 1), rf_x_def.max(), rf_x_def.min(),
               100 * np.mean((rf_x_def - 1)[d.msg_bytes.to_numpy() <= 32768])))
        x_rand = ((d.t_random / d.t_default).to_numpy()[:, None]
                  / node_norm.loc[d.index].astype(float).to_numpy()).mean(axis=1)
        say("  RF node split vs random: mean %.2fx, max %.2fx (1 B-32 KiB mean %.2fx)"
            % (x_rand.mean(), x_rand.max(), x_rand[d.msg_bytes.to_numpy() <= 32768].mean()))
    say()

    # ---- 9. feature importance ----------------------------------------------
    say("== 6. RF Gini feature importance (all configs, best grid params, mean over seeds) ==")
    for coll in COLLS:
        sub = cfg[cfg.collective == coll]
        imps = []
        for seed in seeds:
            gs = grid("RF", seed, a.jobs).fit(X_of(sub), sub.oracle.to_numpy(dtype=object))
            imps.append(gs.best_estimator_.feature_importances_)
        imp = np.mean(imps, axis=0)
        sd = np.std(imps, axis=0)
        say("[%s] " % coll + ", ".join("%s %.3f+-%.3f" % (f, v, s)
                                      for f, v, s in sorted(zip(FEATURES, imp, sd),
                                                            key=lambda z: -z[1])))
    say("  (Hardware features are constant within one cluster, so they would get zero importance;")
    say("   'threads' differs only on compute00, which appears only in 4-node runs.)")
    say()

    # ---- outputs --------------------------------------------------------------
    cfg.to_csv(ROOT / "data" / f"p4a_configs_{tag}.csv", index=False)
    out = cfg[KEY + ["oracle", "default_rule", "decidable"]].join(pred)
    out["regret_default"] = cfg.t_default / cfg.t_oracle - 1
    out.to_csv(ROOT / "data" / f"p4a_predictions_{tag}.csv", index=False)
    write_figs_tables(cfg, pred, S, a.transport, tag, len(seeds))
    say("Wrote data/p4a_{configs,predictions,runs}_%s.csv, paper/figs/fig2{a,b}_%s.pdf, "
        "paper/tables/table{1,2,3}_%s.tex" % (tag, tag, tag))
    say("Run time %.0f s" % (time.time() - t0))
    write_text(ROOT / "data" / f"p4a_report_{tag}.txt", "\n".join(rep) + "\n")


if __name__ == "__main__":
    main()
