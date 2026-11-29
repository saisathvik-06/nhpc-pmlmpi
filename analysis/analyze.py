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

Phase 4b (--part-b): Part B and Q3, on both sweeps together
  B0. Hardware features: PML-MPI's 11 features per host as read under each
      transport (data/features.json) are compared value by value.
  B1. Best-algorithm change: for every multi-node config measured on both
      transports (same hosts, same grid), is the IB oracle also the IPoIB oracle?
      A change is "beyond noise" when every IPoIB repeat of IPoIB's best beats
      every IPoIB repeat of IB's best. Cost of a change = slowdown on IPoIB of
      IB's best algorithm (what an exhaustive IB tuning table would ship).
      IPoIB oracles are also recomputed from 3 of its 5 repeats (IB has 3).
  B2. Transport split: RF trained on one transport, tested on the other
      (same feature vectors: the hardware features are identical, so only the
      labels differ), against an RF trained on the target transport (random
      70/30 split of the target, 10 seeds) and the non-ML baselines. Also a
      pooled RF with two measured network features (osu_latency 1 B and
      osu_bw 4 MiB from data/p2_pt2pt.csv).
  B3. Learning curve: RF trained on 5/10/20/40/70% of the IPoIB configs vs the
      transferred IB model, and the pooled RF with the same IPoIB samples.
  B4. Q3: decidable fraction per transport (IPoIB also on 3 repeats), trivial
      rules vs RF, accuracy on decidable vs undecidable configs (local RF from
      the Phase 4a out-of-fold run, transferred RF from B2).
  Outputs: data/p4b_report.txt, data/p4b_pairs.csv, data/p4b_runs.csv,
  data/p4b_lc.csv, data/p4b_features_check.csv, paper/figs/fig2c.pdf,
  paper/figs/fig2d.pdf, paper/tables/table1.tex (Table I with the Part B rows).
  Needs data/p4a_{runs,predictions}_{ib,ipoib}.csv, i.e. run the two Phase 4a
  commands first.

Usage
  py analysis/analyze.py                 # full run, 10 seeds (about 10 min on 18 threads)
  py analysis/analyze.py --seeds 2       # quick check
  py analysis/analyze.py --transport ipoib --out-tag ipoib   # same pipeline on IPoIB
  py analysis/analyze.py --part-b        # Phase 4b (after the two runs above)
  py analysis/analyze.py --part-b --replot   # rebuild Fig. 2c/2d and Table I only

Prompts that produced this file are logged in PROMPTS.md (P9, P12).
"""
import argparse
import json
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
from matplotlib.patches import Patch, Rectangle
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
                regret_max=100 * reg.max(), slow10=100 * np.mean(reg > 0.10),
                spd_default=100 * np.mean(df["t_default"].to_numpy() / t - 1),
                x_random=float(np.mean(df["t_random"].to_numpy() / t)),
                n_invalid=int(invalid.sum()), n=len(df)), t


def score_b(df, labels=None, times=None, acc=None):
    """score() plus the mean regret without the 4-node x 16 PPN configs (where IPoIB
    Alltoall has TCP incast stalls)."""
    r, t = score(df, labels, times=times, acc=acc)
    reg = t / df["t_oracle"].to_numpy() - 1
    keep = ~((df.nodes == 4) & (df.ppn == 16)).to_numpy()
    r["regret_mean_x416"] = 100 * reg[keep].mean() if keep.any() else np.nan
    return r, t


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
    res["Default"], _ = score_b(test, test["default_rule"].to_numpy(), times=test["t_default"],
                                acc=np.mean(test["default_rule"] == test["oracle"]))
    res["Random"], _ = score_b(test, None, times=test["t_random"],
                               acc=np.mean(1.0 / test["n_valid"]))
    sb = fit_single_best(train, algs)
    res["Single best"], _ = score_b(test, np.full(len(test), sb, dtype=object))
    res["Single best"]["rule"] = sb
    th = fit_threshold(train, algs)
    res["Threshold"], _ = score_b(test, apply_threshold(test, th))
    res["Threshold"]["rule"] = "%s < %d B <= %s" % (th[1], th[0], th[2])
    res["Oracle"], _ = score_b(test, test["oracle"].to_numpy())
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


def save_fig(fig, path):
    """Save without a creation timestamp, so re-running gives byte-identical PDFs."""
    meta = {"CreationDate": None} if str(path).endswith(".pdf") else {}
    fig.savefig(path, metadata=meta)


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
    save_fig(fig, path)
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
                label="RF, node split (trained on %s nodes)"
                      % ("2" if transport == "ipoib" else "1-2"))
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
    save_fig(fig, path)
    plt.close(fig)


# --------------------------------------------------------------------------
# Tables
# --------------------------------------------------------------------------
def f1(v):
    return "--" if v is None or (isinstance(v, float) and np.isnan(v)) else "%.1f" % v


def table1_tex(S, transport, seeds, S_b=None):
    """Table I. With S_b (Phase 4b summaries) a transport-split block is appended."""
    def row(label, split, sel, pml_acc=None, pml_reg=None, D=None, mark=""):
        cells = []
        for coll in COLLS:
            r = (D or S)[(split, coll, sel)]
            a = f1(r["acc"]) + (" (%s)" % f1(pml_acc[coll]) if pml_acc else "")
            g = f1(r["regret_mean"]) + (" (%s$^a$)" % f1(pml_reg[coll]) if pml_reg else "")
            if mark and coll == "alltoall":
                g += mark
            cells += [a, g]
        return label + " & " + " & ".join(cells) + r" \\"

    scope = ("IB unless stated; Part B block tested on IPoIB" if S_b is not None
             else transport.upper())
    L = [r"% Generated by analysis/analyze.py -- do not edit by hand.",
         r"\begin{table}[t]", r"\centering",
         r"\caption{Algorithm selection on our cluster (%s, Open MPI 2.1.1, 1--4 nodes, "
         r"PPN 2--16, 1\,B--1\,MiB). Acc.: the selector picks the measured fastest "
         r"algorithm. Regret: mean slowdown versus that fastest algorithm (PML-MPI's "
         r"``gap to exhaustive tuning''). Mean of %d seeds. PML-MPI's numbers in "
         r"parentheses.}" % (scope, seeds),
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
    notes = [r"{\scriptsize $^a$PML-MPI's gap to exhaustive tuning on MRI, from its "
             r"runtime evaluation (not a data split).}"]
    if S_b is not None:
        sp = "ib->ipoib"
        L.append(r"\midrule")
        L.append(r"\multicolumn{5}{@{}l}{\emph{Part B, transport split: tested on IPoIB, "
                 r"2--4 nodes (30\% test sets)}} \\")
        L.append(row("Library default", sp, "Default", D=S_b, mark="$^b$"))
        L.append(row("One size threshold (IPoIB)", sp, "Threshold", D=S_b))
        L.append(row("RF trained on IPoIB", sp, "RF local", D=S_b))
        L.append(row(r"RF trained on IB ($\rightarrow$ IPoIB)", sp, "RF transfer", D=S_b,
                     mark="$^b$"))
        L.append(row(r"IB exhaustive table ($\rightarrow$ IPoIB)", sp,
                     "Source exhaustive table", D=S_b, mark="$^b$"))
        L.append(row("RF, IB + IPoIB, network feature", sp, "RF pooled + net", D=S_b))
        x = {s: S_b[(sp, "alltoall", s)]["regret_mean_x416"]
             for s in ["Default", "RF transfer", "Source exhaustive table"]}
        notes.append(r"{\scriptsize $^b$Dominated by TCP incast stalls of the linear "
                     r"algorithms at 4 nodes $\times$ 16 PPN; without those configurations: "
                     r"%.1f, %.1f, %.1f.}" % (x["Default"], x["RF transfer"],
                                              x["Source exhaustive table"]))
    L += [r"\bottomrule", r"\end{tabular}", r"\\[2pt]" + r"\\".join(notes), r"\end{table}"]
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
    trained = "2 nodes (no 1-node IPoIB runs)" if transport == "ipoib" else "1--2 nodes"
    L += [r"\bottomrule", r"\end{tabular}",
          r"\\[2pt]{\scriptsize Node split: ours trains on %s and tests on 4; " % trained +
          r"PML-MPI trained on 1/2/4/8 (Frontera) or 1/2/4 nodes (MRI) and tested on 16 or 8.}",
          r"\end{table}"]
    return "\n".join(L) + "\n"


# --------------------------------------------------------------------------
# Summaries and output files
# --------------------------------------------------------------------------
NUM = ["n", "acc", "regret_mean", "regret_median", "regret_max", "spd_default", "x_random",
       "cv_auc", "test_auc", "n_invalid", "slow10", "regret_mean_x416", "n_train"]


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


# ==========================================================================
# Phase 4b: Part B (native IB vs TCP over IPoIB on the same card) and Q3
# ==========================================================================
CFG = ["collective", "nodes", "ppn", "nprocs", "msg_bytes"]  # a config without its transport
LC_FRACS = [0.05, 0.10, 0.20, 0.40, 0.70]
NET = ["log10_lat_us", "log10_bw_mbs"]
DIRS = [("ib", "ipoib"), ("ipoib", "ib")]
TR_LABEL = {"ib": "IB", "ipoib": "IPoIB"}
CODE = {"linear": "L", "bruck": "B", "recursive_doubling": "D", "ring": "R", "neighbor": "N",
        "two_proc": "2", "modified_bruck": "M", "pairwise": "P", "linear_sync": "S"}
CODE_KEY = {"allgather": "L linear, B Bruck, D rec. doubling, R ring, N neighbor",
            "alltoall": "L linear, M mod. Bruck, P pairwise, S linear sync"}
# Fig. 2c: slowdown bins (t(IB's best on IPoIB) / t(IPoIB's best)) on the validated
# sequential blue ramp, steps 100..700 of references/palette.md (dataviz skill)
SEQ = ["#cde2fb", "#9ec5f4", "#6da7ec", "#3987e5", "#256abf", "#184f95", "#0d366b"]
RATIO_EDGES = [1.02, 1.10, 1.50, 2.0, 10.0, 100.0]
RATIO_LABELS = ["< 1.02x", "1.02-1.1x", "1.1-1.5x", "1.5-2x", "2-10x", "10-100x", "> 100x"]
SAME_FILL, SAME_INK = "#f0efec", "#8a8984"


def feature_check():
    """PML-MPI's 11 hardware features per host under each transport (data/features.json)."""
    fj = json.loads((ROOT / "data" / "features.json").read_text(encoding="utf-8"))
    rows = []
    for host in sorted(fj["per_node"]):
        d, tc = fj["per_node"][host], fj["transport_check"][host]
        for feat in fj["pml_mpi_features"]:
            base = dict(host=host, feature=feat, runs_ib=len(d["ib"]["runs"]),
                        runs_ipoib=len(d["ipoib"]["runs"]),
                        btl_ib=d["ib"]["extra"]["mca_btl"], btl_ipoib=d["ipoib"]["extra"]["mca_btl"])
            if feat == "memory_bandwidth":  # median triad over every run on this host
                vi, vp = tc["memory_bandwidth"]["ib_median"], tc["memory_bandwidth"]["ipoib_median"]
                rows.append(dict(base, ib=vi, ipoib=vp, identical=vi == vp,
                                 rel_diff=abs(vp - vi) / vi))
            else:
                vi, vp = d["ib"]["features"][feat], d["ipoib"]["features"][feat]
                rows.append(dict(base, ib=vi, ipoib=vp, identical=vi == vp,
                                 rel_diff=0.0 if vi == vp else np.nan))
    stable = {h: all(fj["per_node"][h][t]["static_features_same_in_every_run"]
                     for t in ("ib", "ipoib")) for h in fj["per_node"]}
    return pd.DataFrame(rows), stable


def net_features():
    """Measured point-to-point latency (1 B) and bandwidth (4 MiB) per transport, Phase 2."""
    pt = pd.read_csv(ROOT / "data" / "p2_pt2pt.csv")
    lat = pt[(pt.benchmark == "latency") & (pt.msg_bytes == 1)].groupby("transport").value.median()
    bwd = pt[pt.benchmark == "bw"]
    bw = bwd[bwd.msg_bytes == bwd.msg_bytes.max()].groupby("transport").value.median()
    net = {t: {"log10_lat_us": float(np.log10(lat[t])), "log10_bw_mbs": float(np.log10(bw[t]))}
           for t in ("ib", "ipoib")}
    return net, lat, bw


def with_net(df, tr, net):
    d = df.copy()
    for k, v in net[tr].items():
        d[k] = v
    return d


def Xn_of(df):
    return df[FEATURES + NET].to_numpy(float)


def fit_rf(X, y, seed, jobs):
    """Grid-searched RF (as everywhere else); training sets too small for 5-fold
    stratified CV (fewer than 25 configs, or no class with 5 members) get the
    first grid point instead (scikit-learn's default RF, 200 trees)."""
    y = np.asarray(y, dtype=object)
    if len(y) >= 25 and pd.Series(y).value_counts().max() >= 5:
        return grid("RF", seed, jobs).fit(X, y)
    return RandomForestClassifier(n_estimators=200, random_state=seed).fit(X, y)


def alg_ranges(raw):
    """Min and max over repeats per (config, algorithm), indexed by CFG."""
    a = raw.groupby(CFG + ["algorithm_name"])["avg_us"].agg(lo="min", hi="max").reset_index()
    return (a.pivot_table(index=CFG, columns="algorithm_name", values="lo"),
            a.pivot_table(index=CFG, columns="algorithm_name", values="hi"))


def pick(frame, keys, algs):
    """frame.loc[key, alg] for each (key, alg) pair."""
    return np.array([frame.at[k, a] for k, a in zip(keys, algs)], dtype=float)


def pair_table(cfgs, raws):
    """One row per multi-node config measured on both transports (same hosts, same grid)."""
    I, P = cfgs["ib"].set_index(CFG), cfgs["ipoib"].set_index(CFG)
    P3 = config_table(raws["ipoib"][raws["ipoib"].repeat_id <= 3])[0].set_index(CFG)
    idx = P.index.intersection(I.index)
    I, P, P3 = I.loc[idx], P.loc[idx], P3.loc[idx]
    loI, hiI = alg_ranges(raws["ib"])
    loP, hiP = alg_ranges(raws["ipoib"])
    k = list(idx)
    out = pd.DataFrame(index=idx)
    out["oracle_ib"], out["oracle_ipoib"], out["oracle_ipoib_r3"] = I.oracle, P.oracle, P3.oracle
    out["changed"] = out.oracle_ib != out.oracle_ipoib
    out["changed_r3"] = out.oracle_ib != out.oracle_ipoib_r3
    # cost of keeping one transport's best algorithm on the other transport
    out["cost_on_ipoib"] = pick(P, k, ["t:" + a for a in I.oracle]) / P.t_oracle - 1
    out["cost_on_ib"] = pick(I, k, ["t:" + a for a in P.oracle]) / I.t_oracle - 1
    # beyond noise: every repeat of the target's best beats every repeat of the source's best
    out["sig_on_ipoib"] = out.changed & (pick(hiP, k, P.oracle) < pick(loP, k, I.oracle))
    out["sig_on_ib"] = out.changed & (pick(hiI, k, I.oracle) < pick(loI, k, P.oracle))
    out["decidable_ib"], out["decidable_ipoib"] = I.decidable, P.decidable
    out["decidable_ipoib_r3"] = P3.decidable
    out["gap2_ib"], out["gap2_ipoib"] = I.gap2, P.gap2
    out["noise_oracle_ib"], out["noise_oracle_ipoib"] = I.noise_oracle, P.noise_oracle
    out["noise_oracle_ipoib_r3"] = P3.noise_oracle
    out["default_rule"] = P.default_rule
    out["default_over_rule_ipoib"] = P.default_over_rule
    out["regret_default_ib"] = I.t_default / I.t_oracle - 1
    out["regret_default_ipoib"] = P.t_default / P.t_oracle - 1
    out["t_oracle_ib"], out["t_oracle_ipoib"] = I.t_oracle, P.t_oracle
    return out.reset_index()


def transport_runs(cfgs, algs_all, net, seeds, jobs, t0):
    """Transport split (both directions) and the IB -> IPoIB learning curve."""
    rows, lc_rows, per_cfg = [], [], {}
    for src, dst in DIRS:
        sp = "%s->%s" % (src, dst)
        for coll in COLLS:
            S_all = cfgs[src][cfgs[src].collective == coll]
            S = S_all[S_all.nodes > 1]
            D = cfgs[dst][(cfgs[dst].collective == coll) & (cfgs[dst].nodes > 1)]
            algs = [x for x in algs_all if "t:" + x in D and D["t:" + x].notna().any()]
            src_label = (S.set_index(CFG).oracle
                         .reindex(pd.MultiIndex.from_frame(D[CFG])).to_numpy(dtype=object))
            reg = pd.DataFrame(index=D.index, columns=seeds, dtype=float)
            hit = pd.DataFrame(index=D.index, columns=seeds, dtype=float)
            choice0 = None
            for seed in seeds:
                def add(sel, df, labels=None, times=None, acc=None, **extra):
                    r, t = score_b(df, labels, times=times, acc=acc)
                    rows.append(dict(split=sp, collective=coll, seed=seed, selector=sel,
                                     **r, **extra))
                    return r, t

                # source-only model: never sees a target label, so score it on every config
                m_src = fit_rf(X_of(S), S.oracle, seed, jobs)
                p_all = m_src.predict(X_of(D))
                _, t_all = score(D, p_all)
                reg.loc[D.index, seed] = t_all / D.t_oracle.to_numpy() - 1
                hit.loc[D.index, seed] = (p_all == D.oracle.to_numpy()).astype(float)
                if seed == seeds[0]:
                    choice0 = p_all
                tr, te = train_test_split(D, test_size=0.3, random_state=seed,
                                          stratify=strat_labels(D.oracle))
                pos = D.index.get_indexer(te.index)
                for sel, r in baselines(tr, te, algs).items():
                    rows.append(dict(split=sp, collective=coll, seed=seed, selector=sel,
                                     n_train=len(tr), **r))
                add("RF transfer", te, p_all[pos], n_train=len(S))
                if len(S_all) > len(S):
                    m_all = fit_rf(X_of(S_all), S_all.oracle, seed, jobs)
                    add("RF transfer, all source data", te, m_all.predict(X_of(te)),
                        n_train=len(S_all))
                add("Source exhaustive table", te, src_label[pos], n_train=len(S))
                m_loc = fit_rf(X_of(tr), tr.oracle, seed, jobs)
                r_loc, _ = add("RF local", te, m_loc.predict(X_of(te)), n_train=len(tr))
                pool = pd.concat([with_net(S, src, net), with_net(tr, dst, net)])
                m_pool = fit_rf(Xn_of(pool), pool.oracle, seed, jobs)
                r_pool, _ = add("RF pooled + net", te, m_pool.predict(Xn_of(with_net(te, dst, net))),
                                n_train=len(pool))
                if src != "ib":
                    continue
                # learning curve: nested random subsets of the 70 % training part
                perm = np.random.RandomState(1000 + seed).permutation(len(tr))
                for f in LC_FRACS:
                    n = min(len(tr), int(round(f * len(D))))
                    sub = tr.iloc[perm[:n]]
                    if n == len(tr):
                        rl, rp = r_loc, r_pool
                    else:
                        rl, _ = score_b(te, fit_rf(X_of(sub), sub.oracle, seed, jobs)
                                        .predict(X_of(te)))
                        pool = pd.concat([with_net(S, src, net), with_net(sub, dst, net)])
                        rp, _ = score_b(te, fit_rf(Xn_of(pool), pool.oracle, seed, jobs)
                                        .predict(Xn_of(with_net(te, dst, net))))
                    for sel, r in [("RF local", rl), ("RF pooled + net", rp)]:
                        lc_rows.append(dict(collective=coll, seed=seed, frac=f, n_target=n,
                                            n_classes=sub.oracle.nunique(), selector=sel,
                                            **{k: r[k] for k in r if k in NUM}))
                print("  %s %s seed %d done (%.0f s)" % (sp, coll, seed, time.time() - t0),
                      flush=True)
            per_cfg[(sp, coll)] = pd.DataFrame({"regret": reg.mean(axis=1),
                                                "acc": hit.mean(axis=1), "choice_seed0": choice0},
                                               index=D.index)
    return pd.DataFrame(rows), pd.DataFrame(lc_rows), per_cfg


def size_labels(sizes):
    def one(s):
        s = int(s)
        return "%dM" % (s >> 20) if s >= 1 << 20 else "%dK" % (s >> 10) if s >= 1024 else str(s)
    return [one(s) for s in sizes]


def fig2c(pairs, path):
    """Best algorithm per config on IB and on IPoIB; fill = cost of keeping IB's best."""
    setup_mpl()
    sizes = sorted(pairs.msg_bytes.unique())
    fig, axes = plt.subplots(2, 1, figsize=(7.0, 4.3), constrained_layout=True)
    for ax, coll in zip(axes, COLLS):
        d = pairs[pairs.collective == coll].set_index(["nodes", "ppn", "msg_bytes"])
        rows = sorted({(n, p) for n, p, _ in d.index})
        for yi, (n, p) in enumerate(rows):
            for xi, s in enumerate(sizes):
                r = d.loc[(n, p, s)]
                if r.changed:
                    b = int(np.searchsorted(RATIO_EDGES, 1 + r.cost_on_ipoib, side="right"))
                    fc, tc = SEQ[b], ("white" if b >= 3 else INK)
                    txt = CODE[r.oracle_ib] + "→" + CODE[r.oracle_ipoib]
                    fw = "bold" if r.sig_on_ipoib else "normal"
                else:
                    fc, tc, txt, fw = SAME_FILL, SAME_INK, CODE[r.oracle_ib], "normal"
                ax.add_patch(Rectangle((xi, yi), 1, 1, facecolor=fc, edgecolor="white", lw=1.2))
                ax.text(xi + .5, yi + .52, txt, ha="center", va="center", fontsize=5.2,
                        color=tc, fontweight=fw)
        ax.set_xlim(0, len(sizes))
        ax.set_ylim(len(rows), 0)
        ax.set_yticks(np.arange(len(rows)) + .5)
        ax.set_yticklabels(["%d nodes x %d" % (n, p) for n, p in rows])
        ax.set_xticks(np.arange(len(sizes)) + .5)
        ax.set_xticklabels(size_labels(sizes))
        ax.tick_params(length=0)
        for sp_ in ax.spines.values():
            sp_.set_visible(False)
        nch = int(d.changed.sum())
        nsig = int(d.sig_on_ipoib.sum())
        ax.set_title("%s: IB best → IPoIB best (%d of %d change, %d beyond noise)"
                     % (coll.capitalize(), nch, len(d), nsig), loc="left")
        ax.set_title(CODE_KEY[coll], loc="right", color=INK2)
        ax.set_ylabel("Nodes x PPN")
    axes[-1].set_xlabel("Message size (bytes)")
    handles = [Patch(facecolor=SAME_FILL, edgecolor="none", label="same best algorithm")]
    handles += [Patch(facecolor=c, edgecolor="none", label=l) for c, l in zip(SEQ, RATIO_LABELS)]
    fig.legend(handles=handles, ncol=8, frameon=False, loc="outside lower center",
               title="Slowdown on IPoIB when IB's best algorithm is kept (bold: change beyond "
                     "repeat noise)", title_fontsize=6.5, handlelength=1.4, columnspacing=1.0)
    save_fig(fig, path)
    plt.close(fig)


def fig2d(lc, S_b, path):
    """Learning curve on IPoIB: RF trained on a fraction of the IPoIB configs vs references."""
    setup_mpl()
    fig, axes = plt.subplots(1, 2, figsize=(7.0, 2.7), constrained_layout=True)
    x = np.array(LC_FRACS) * 100
    for ax, coll in zip(axes, COLLS):
        g = lc[lc.collective == coll]
        for sel, label, color, mk in [
                ("RF local", "RF trained on IPoIB samples only", SLOTS[0], "o"),
                ("RF pooled + net", "RF on all IB data + the IPoIB samples, with measured "
                                    "latency/bandwidth features", SLOTS[2], "s")]:
            h = g[g.selector == sel].groupby("frac").regret_mean
            ax.fill_between(x, h.quantile(.25).to_numpy(), h.quantile(.75).to_numpy(),
                            color=color, alpha=.15, lw=0)
            ax.plot(x, h.mean().to_numpy(), color=color, marker=mk, markeredgewidth=0,
                    label=label)
        sp = "ib->ipoib"
        ax.axhline(S_b[(sp, coll, "RF transfer")]["regret_mean"], color=SLOTS[1], ls="--",
                   label="RF trained on IB only (transferred, no IPoIB samples)")
        ax.axhline(S_b[(sp, coll, "Default")]["regret_mean"], color=INK2, ls=":", lw=1.0,
                   label="Library default")
        ax.set_xscale("log")
        ax.xaxis.set_major_locator(FixedLocator(x))
        ax.xaxis.set_minor_locator(NullLocator())
        n_by_f = g.groupby("frac").n_target.first()
        ax.xaxis.set_major_formatter(FuncFormatter(
            lambda v, _: "%g%%\n(%d)" % (v, n_by_f.get(round(v / 100, 2), 0))))
        ax.set_yscale("log")
        ax.yaxis.set_major_locator(LogLocator(base=10, subs=(1.0, 2.0, 5.0)))
        ax.yaxis.set_minor_locator(NullLocator())
        ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: "%g" % v))
        ax.grid(True, which="major", color=GRID, linewidth=0.5)
        ax.set_axisbelow(True)
        ax.set_xlabel("IPoIB configs used for training (% of all; count)")
        ax.set_ylabel("Mean regret on IPoIB test set (%)")
        ax.set_title("%s, tested on IPoIB (2-4 nodes)" % coll.capitalize())
    h, l = axes[0].get_legend_handles_labels()
    fig.legend(h, l, ncol=2, frameon=False, loc="outside lower center", columnspacing=1.5)
    save_fig(fig, path)
    plt.close(fig)


def summarize_lc(lc):
    return {(c, s, f): {k: g[k].mean() for k in ["acc", "regret_mean", "regret_median", "slow10",
                                                  "regret_mean_x416"]}
            | {"regret_mean_sd": g.regret_mean.std(), "n_target": g.n_target.iloc[0]}
            for (c, s, f), g in lc.groupby(["collective", "selector", "frac"])}


def part_b(a):
    tag_figs, tag_tab = ROOT / "paper" / "figs", ROOT / "paper" / "tables"
    if a.replot:
        pairs = pd.read_csv(ROOT / "data" / "p4b_pairs.csv")
        runs = pd.read_csv(ROOT / "data" / "p4b_runs.csv")
        lc = pd.read_csv(ROOT / "data" / "p4b_lc.csv")
        S_ib = summarize(pd.read_csv(ROOT / "data" / "p4a_runs_ib.csv"))
        S_b = summarize(runs)
        fig2c(pairs, tag_figs / "fig2c.pdf")
        fig2d(lc, S_b, tag_figs / "fig2d.pdf")
        write_text(tag_tab / "table1.tex", table1_tex(S_ib, "ib", runs.seed.nunique(), S_b))
        print("Rebuilt paper/figs/fig2c.pdf, fig2d.pdf, paper/tables/table1.tex")
        return
    t0 = time.time()
    seeds = list(range(a.seeds))
    rep = []

    def say(s=""):
        print(s, flush=True)
        rep.append(s)

    raws = {t: load_sweep(t) for t in ("ib", "ipoib")}
    built = {t: config_table(raws[t]) for t in raws}
    cfgs = {t: built[t][0] for t in built}
    algs_all = sorted(set(built["ib"][1]) | set(built["ipoib"][1]))
    say("Phase 4b analysis: Part B (IB vs IPoIB) and Q3 (analysis/analyze.py --part-b, %s)"
        % time.strftime("%Y-%m-%d %H:%M"))
    for t in raws:
        say("  %s: data/sweep_%s.csv, %d rows, %d configs, repeats %s, iters %s"
            % (t, t, len(raws[t]), len(cfgs[t]), sorted(raws[t].repeat_id.unique().tolist()),
               sorted(raws[t].iters.unique().tolist())))
    say("  IPoIB 4 nodes x 16 PPN Alltoall rows use iters = 10 (S6b rerun); all else 1000/100.")
    say("  Pairing: multi-node configs exist under both transports on the same hosts "
        "(2 nodes compute01+02, 4 nodes compute00/01/02/06); 1-node runs are intra-node "
        "(shared memory) and were run once, under IB.")
    say()

    # ---- B0. hardware features ---------------------------------------------------
    say("== B0. PML-MPI's hardware features under IB and under IPoIB (data/features.json) ==")
    fc, stable = feature_check()
    fc.to_csv(ROOT / "data" / "p4b_features_check.csv", index=False)
    static = fc[fc.feature != "memory_bandwidth"]
    mb = fc[fc.feature == "memory_bandwidth"]
    say("  Hosts: %s (every host used by the sweep). Runs per host: IB %s, IPoIB %s."
        % (", ".join(sorted(fc.host.unique())),
           "/".join(str(v) for v in fc.groupby("host").runs_ib.first()),
           "/".join(str(v) for v in fc.groupby("host").runs_ipoib.first())))
    say("  BTL the script ran under: IB '%s', IPoIB '%s'."
        % (fc.btl_ib.iloc[0], fc.btl_ipoib.iloc[0]))
    say("  Static features (10, of which 2 not measurable): identical under both transports in "
        "%d of %d host x feature pairs; same value in every run of a host: %s."
        % (static.identical.sum(), len(static), all(stable.values())))
    for feat, g in static.groupby("feature", sort=False):
        vals = sorted(set(g.ib) | set(g.ipoib))
        say("    %-15s %s" % (feat, ", ".join("%s" % v for v in vals)
                                + ("  (differs between hosts, never between transports)"
                                   if len(vals) > 1 else "")))
    say("  Memory bandwidth (triad, median of all runs): IB vs IPoIB on the same host differ by "
        "%.2f%% to %.2f%%; between hosts %.0f to %.0f MB/s (%.0f%% apart)."
        % (100 * mb.rel_diff.min(), 100 * mb.rel_diff.max(), mb.ib.min(), mb.ib.max(),
           100 * (mb.ib.max() / mb.ib.min() - 1)))
    net, lat, bw = net_features()
    say("  What does change (Phase 2, osu_latency/osu_bw, compute01-compute02, median of 3): "
        "1 B latency IB %.2f us vs IPoIB %.2f us (%.1fx); 4 MiB bandwidth %.0f vs %.0f MB/s "
        "(%.2fx)." % (lat["ib"], lat["ipoib"], lat["ipoib"] / lat["ib"], bw["ib"], bw["ipoib"],
                       bw["ipoib"] / bw["ib"]))
    say("  => A PML-MPI model gets the same 14 inputs for an IB config and its IPoIB twin "
        "(memory bandwidth within 0.3%, far below the node-to-node spread), so it must pick the "
        "same algorithm for both.")
    say()

    # ---- B1. best algorithm change ------------------------------------------------
    say("== B1. Does the best algorithm change between IB and IPoIB? (Q2) ==")
    pairs = pair_table(cfgs, raws)
    say("  IPoIB default rule check: t(default)/t(rule's algorithm) median %.3f, within +-5%% in "
        "%d of %d configs (the default is transport-blind too)."
        % (pairs.default_over_rule_ipoib.median(),
           (np.abs(pairs.default_over_rule_ipoib - 1) <= .05).sum(), len(pairs)))
    bands = [("1 B-1 KiB", 1, 1024), ("2-32 KiB", 2048, 32768), ("64 KiB-1 MiB", 65536, 1 << 20)]
    for coll in COLLS + ["both"]:
        d = pairs if coll == "both" else pairs[pairs.collective == coll]
        n = len(d)
        c = d.cost_on_ipoib
        say("[%s] %d config pairs (2 and 4 nodes x PPN 2/4/8/16 x 21 sizes)" % (coll, n))
        say("  best algorithm changes: %d (%.1f%%); beyond repeat noise: %d (%.1f%%); "
            "with IPoIB's oracle from 3 repeats: %d (%.1f%%)"
            % (d.changed.sum(), 100 * d.changed.mean(), d.sig_on_ipoib.sum(),
               100 * d.sig_on_ipoib.mean(), d.changed_r3.sum(), 100 * d.changed_r3.mean()))
        say("  IB's best algorithm used on IPoIB: slower than IPoIB's best by >5%% in %d (%.1f%%), "
            ">10%% in %d (%.1f%%), >2x in %d (%.1f%%), >10x in %d"
            % ((c > .05).sum(), 100 * (c > .05).mean(), (c > .10).sum(), 100 * (c > .10).mean(),
               (c > 1).sum(), 100 * (c > 1).mean(), (c > 9).sum()))
        x416 = ~((d.nodes == 4) & (d.ppn == 16))
        say("  that cost (= regret of an exhaustive IB table on IPoIB): mean %.1f%%, median %.2f%%, "
            "max %.1fx; mean without 4n x 16: %.1f%%"
            % (100 * c.mean(), 100 * c.median(), 1 + c.max(), 100 * c[x416].mean()))
        say("  reverse (IPoIB's best used on IB): changes beyond IB noise %d (%.1f%%), >10%% slower "
            "in %d (%.1f%%), mean %.1f%%, median %.2f%%, max %.2fx"
            % (d.sig_on_ib.sum(), 100 * d.sig_on_ib.mean(), (d.cost_on_ib > .1).sum(),
               100 * (d.cost_on_ib > .1).mean(), 100 * d.cost_on_ib.mean(),
               100 * d.cost_on_ib.median(), 1 + d.cost_on_ib.max()))
        both_dec = d.decidable_ib & d.decidable_ipoib_r3
        say("  among configs decidable on both (IPoIB judged on 3 repeats, %d): changed %d (%.1f%%)"
            % (both_dec.sum(), d.changed[both_dec].sum(), 100 * d.changed[both_dec].mean()))
        say("  library default regret on the same configs: IB mean %.2f%% (median %.2f%%), "
            "IPoIB mean %.1f%% (median %.2f%%, without 4n x 16 %.2f%%)"
            % (100 * d.regret_default_ib.mean(), 100 * d.regret_default_ib.median(),
               100 * d.regret_default_ipoib.mean(), 100 * d.regret_default_ipoib.median(),
               100 * d.regret_default_ipoib[x416].mean()))
        if coll == "both":
            continue
        for lab, lo_, hi_ in bands:
            b = d[(d.msg_bytes >= lo_) & (d.msg_bytes <= hi_)]
            say("    %-13s changed %3d of %3d, beyond noise %3d, cost >10%% %3d, mean cost %8.1f%%"
                % (lab, b.changed.sum(), len(b), b.sig_on_ipoib.sum(),
                   (b.cost_on_ipoib > .1).sum(), 100 * b.cost_on_ipoib.mean()))
        for (nn, pp), b in d.groupby(["nodes", "ppn"]):
            say("    %dn x %2d       changed %3d of %3d, beyond noise %3d, cost >10%% %3d, "
                "mean cost %8.1f%%" % (nn, pp, b.changed.sum(), len(b), b.sig_on_ipoib.sum(),
                                       (b.cost_on_ipoib > .1).sum(), 100 * b.cost_on_ipoib.mean()))
        ct = pd.crosstab(d.oracle_ib, d.oracle_ipoib)
        say("  oracle on IB (rows) vs on IPoIB (columns):")
        for line in ct.to_string().splitlines():
            say("    " + line)
        top = d[d.changed].nlargest(5, "cost_on_ipoib")
        say("  largest costs: " + "; ".join(
            "%dn x %d %d B %s->%s %.1fx" % (r.nodes, r.ppn, r.msg_bytes, r.oracle_ib,
                                            r.oracle_ipoib, 1 + r.cost_on_ipoib)
            for _, r in top.iterrows()))
    say()

    # ---- B2/B3. transport split and learning curve ---------------------------------
    say("== B2. Transport split: train on one transport, test on the other (Q2) ==")
    say("  Test sets: random 30%% of the target transport's multi-node configs (stratified), "
        "%d seeds. 'RF local' = RF trained on the other 70%% of the target. 'RF transfer' = RF "
        "trained on all multi-node configs of the source (the same feature vectors, labels from "
        "the other transport). 'Source exhaustive table' = the source's measured best algorithm. "
        "'RF pooled + net' = one RF on source + target training data with two extra features, "
        "log10 of measured 1 B latency and 4 MiB bandwidth (with two transports these act as a "
        "transport flag). Single best / threshold fitted on the target's 70%%." % len(seeds))
    runs, lc, per_cfg = transport_runs(cfgs, algs_all, net, seeds, a.jobs, t0)
    runs.to_csv(ROOT / "data" / "p4b_runs.csv", index=False)
    lc.to_csv(ROOT / "data" / "p4b_lc.csv", index=False)
    S_b = summarize(runs)
    order = ["Default", "Random", "Single best", "Threshold", "RF local", "RF transfer",
             "RF transfer, all source data", "Source exhaustive table", "RF pooled + net",
             "Oracle"]
    for src, dst in DIRS:
        sp = "%s->%s" % (src, dst)
        say("[%s -> %s]" % (TR_LABEL[src], TR_LABEL[dst]))
        for coll in COLLS:
            say("  %s, n_test = %d (mean over seeds; regret in %%)" %
                (coll, S_b[(sp, coll, "Oracle")]["n"]))
            say("    %-29s %13s %15s %8s %9s %10s %9s"
                % ("selector", "acc %", "regret mean", "median", ">10% slow", "no 4nx16",
                   "spd def"))
            for sel in order:
                if (sp, coll, sel) not in S_b:
                    continue
                r = S_b[(sp, coll, sel)]
                say("    %-29s %6.1f +-%4.1f %8.2f +-%5.1f %8.2f %8.1f%% %10.2f %8.1f%%"
                    % (sel, r["acc"], r["acc_sd"], r["regret_mean"], r["regret_mean_sd"],
                       r["regret_median"], r["slow10"], r.get("regret_mean_x416", np.nan),
                       r["spd_default"]))
            for sel in ["Single best", "Threshold"]:
                say("    %s rules: %s" % (sel, S_b[(sp, coll, sel)]["rules"]))
    say("  Transferred RF over ALL target configs (it never saw a target label; mean over seeds):")
    for (sp, coll), p in per_cfg.items():
        D = cfgs[sp.split("->")[1]].loc[p.index]
        say("    %-12s %-9s acc %.1f%%, regret mean %.2f%%, median %.2f%%, >10%% slow %.1f%%"
            % (sp, coll, 100 * p.acc.mean(), 100 * p.regret.mean(), 100 * p.regret.median(),
               100 * (p.regret > .1).mean()))
    say()

    say("== B3. Learning curve on IPoIB: how many IPoIB samples close the gap? (Q2) ==")
    L = summarize_lc(lc)
    for coll in COLLS:
        ref = S_b[("ib->ipoib", coll, "RF transfer")]
        dft = S_b[("ib->ipoib", coll, "Default")]
        say("[%s] transferred IB RF: acc %.1f%%, regret mean %.2f%% (median %.2f%%, >10%% slow "
            "%.1f%%); library default: acc %.1f%%, regret mean %.2f%%"
            % (coll, ref["acc"], ref["regret_mean"], ref["regret_median"], ref["slow10"],
               dft["acc"], dft["regret_mean"]))
        say("    %5s %4s | %-40s | %-40s" % ("frac", "n", "RF trained on IPoIB samples only",
                                            "RF on IB + IPoIB samples, network features"))
        for f in LC_FRACS:
            lo_, po_ = L[(coll, "RF local", f)], L[(coll, "RF pooled + net", f)]
            say("    %4.0f%% %4d | acc %5.1f regret %8.2f (sd %6.1f) med %5.2f | acc %5.1f regret "
                "%8.2f (sd %6.1f) med %5.2f"
                % (100 * f, lo_["n_target"], lo_["acc"], lo_["regret_mean"], lo_["regret_mean_sd"],
                   lo_["regret_median"], po_["acc"], po_["regret_mean"], po_["regret_mean_sd"],
                   po_["regret_median"]))
        for sel in ["RF local", "RF pooled + net"]:
            beat = [f for f in LC_FRACS if L[(coll, sel, f)]["regret_mean"] < ref["regret_mean"]
                    and L[(coll, sel, f)]["acc"] > ref["acc"]]
            say("  %s beats the transferred IB RF on both mean regret and accuracy from: %s"
                % (sel, ("%g%% (%d IPoIB configs)" % (100 * beat[0],
                                                       L[(coll, sel, beat[0])]["n_target"]))
                   if beat else "never in 5-70%"))
    say("  (Learning-curve points with fewer than 25 IPoIB configs use the RF's first grid "
        "point instead of a grid search; 5%% and 10%% of 168 configs per collective are %d and "
        "%d configs.)" % (round(0.05 * 168), round(0.10 * 168)))
    say()

    # ---- B4. Q3 ---------------------------------------------------------------------
    say("== B4. Q3: is ML needed? ==")
    for t in ("ib", "ipoib"):
        c = cfgs[t]
        say("[%s] decidable configs (repeat ranges of best and second-best do not overlap):" % t)
        for coll in COLLS:
            cc = c[c.collective == coll]
            line = "  %-9s all %d of %d (%.1f%%); multi-node %.1f%%" % (
                coll, cc.decidable.sum(), len(cc), 100 * cc.decidable.mean(),
                100 * cc[cc.nodes > 1].decidable.mean())
            if t == "ipoib":
                pc = pairs[pairs.collective == coll]
                line += "; on 3 of 5 repeats %.1f%% (IB on the same configs %.1f%%)" % (
                    100 * pc.decidable_ipoib_r3.mean(), 100 * pc.decidable_ib.mean())
            line += "; best-vs-second gap median %.2f%%, oracle repeat spread median %.2f%%" % (
                100 * cc.gap2.median(), 100 * cc.noise_oracle.median())
            say(line)
        if t == "ipoib":
            for coll in COLLS:
                pc = pairs[pairs.collective == coll]
                say("  %-9s oracle repeat spread on the same configs: IB %.2f%%, IPoIB 5 repeats "
                    "%.2f%%, IPoIB 3 repeats %.2f%% (medians)"
                    % (coll, 100 * pc.noise_oracle_ib.median(), 100 * pc.noise_oracle_ipoib.median(),
                       100 * pc.noise_oracle_ipoib_r3.median()))
        f_runs = ROOT / "data" / ("p4a_runs_%s.csv" % t)
        f_pred = ROOT / "data" / ("p4a_predictions_%s.csv" % t)
        if not (f_runs.exists() and f_pred.exists()):
            say("  (data/p4a_*_%s.csv missing: run the Phase 4a command for %s first)" % (t, t))
            continue
        S_t = summarize(pd.read_csv(f_runs))
        say("  random 70/30 split (Phase 4a run, test sets, mean of seeds): acc % / mean regret %")
        for sel in ["Default", "Single best", "Threshold", "RF", "GB"]:
            say("    %-12s " % sel + "   ".join(
                "%s %5.1f / %7.2f" % (coll, S_t[("random", coll, sel)]["acc"],
                                      S_t[("random", coll, sel)]["regret_mean"]) for coll in COLLS))
        for coll in COLLS:
            say("    threshold rules (%s): %s" % (coll, S_t[("random", coll, "Threshold")]["rules"]))
        pr = pd.read_csv(f_pred)
        for coll in COLLS:
            p = pr[pr.collective == coll]
            dec = p.decidable.astype(bool)
            dreg = p.regret_default
            say("  %-9s RF 10-fold OOF: decidable (%d) acc %.1f%%, regret %.2f%%; undecidable (%d) "
                "acc %.1f%%, regret %.2f%%. Default: decidable acc %.1f%%, regret %.2f%%; "
                "undecidable acc %.1f%%, regret %.2f%%. Share of the default's total regret in "
                "decidable configs: %.1f%%"
                % (coll, dec.sum(), 100 * p.acc_rf_oof[dec].mean(), 100 * p.regret_rf_oof[dec].mean(),
                   (~dec).sum(), 100 * p.acc_rf_oof[~dec].mean(), 100 * p.regret_rf_oof[~dec].mean(),
                   100 * (p.default_rule == p.oracle)[dec].mean(), 100 * dreg[dec].mean(),
                   100 * (p.default_rule == p.oracle)[~dec].mean(), 100 * dreg[~dec].mean(),
                   100 * dreg[dec].sum() / dreg.sum()))
    say("[transferred IB RF on IPoIB, all configs, by IPoIB decidability (5 repeats)]")
    for coll in COLLS:
        p = per_cfg[("ib->ipoib", coll)]
        dec = cfgs["ipoib"].loc[p.index, "decidable"].astype(bool)
        say("  %-9s decidable (%d): acc %.1f%%, regret mean %.2f%%; undecidable (%d): acc %.1f%%, "
            "regret mean %.2f%%" % (coll, dec.sum(), 100 * p.acc[dec].mean(),
                                    100 * p.regret[dec].mean(), (~dec).sum(),
                                    100 * p.acc[~dec].mean(), 100 * p.regret[~dec].mean()))
    say()

    # ---- outputs ----------------------------------------------------------------------
    out = pairs.copy()
    for src, dst in DIRS:
        name = "rf_transfer_%s2%s_" % (src, dst)
        p = pd.concat([cfgs[dst].loc[q.index, CFG].join(q) for (sp, _), q in per_cfg.items()
                       if sp == "%s->%s" % (src, dst)])
        out = out.merge(p.rename(columns={c: name + c for c in ["regret", "acc", "choice_seed0"]}),
                        on=CFG, how="left")
    f_pred = ROOT / "data" / "p4a_predictions_ipoib.csv"
    if f_pred.exists():
        pr = pd.read_csv(f_pred)[CFG + ["acc_rf_oof", "regret_rf_oof"]]
        out = out.merge(pr.rename(columns={"acc_rf_oof": "rf_ipoib_local_oof_acc",
                                           "regret_rf_oof": "rf_ipoib_local_oof_regret"}),
                        on=CFG, how="left")
    out.to_csv(ROOT / "data" / "p4b_pairs.csv", index=False)
    S_ib = summarize(pd.read_csv(ROOT / "data" / "p4a_runs_ib.csv"))
    fig2c(pairs, tag_figs / "fig2c.pdf")
    fig2d(lc, S_b, tag_figs / "fig2d.pdf")
    write_text(tag_tab / "table1.tex", table1_tex(S_ib, "ib", len(seeds), S_b))
    say("Wrote data/p4b_{pairs,runs,lc,features_check}.csv, paper/figs/fig2c.pdf, "
        "paper/figs/fig2d.pdf, paper/tables/table1.tex")
    say("Run time %.0f s" % (time.time() - t0))
    write_text(ROOT / "data" / "p4b_report.txt", "\n".join(rep) + "\n")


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
                    help="only rebuild figures and tables from the saved data/p4a_*_<tag>.csv "
                         "(with --part-b: from data/p4b_*.csv)")
    ap.add_argument("--part-b", action="store_true",
                    help="Phase 4b: IB vs IPoIB (Part B) and Q3, on both sweeps")
    a = ap.parse_args()
    tag = a.out_tag or a.transport
    t0 = time.time()
    seeds = list(range(a.seeds))
    (ROOT / "paper" / "figs").mkdir(parents=True, exist_ok=True)
    (ROOT / "paper" / "tables").mkdir(parents=True, exist_ok=True)
    if a.part_b:
        part_b(a)
        return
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
                         ("node", "Node split: train %s nodes, test 4 nodes (mean +- s.d. over "
                          "%d model seeds)" % ("-".join(str(n) for n in sorted(cfg.nodes.unique())
                                                        if n <= 2), len(seeds)))]:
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
