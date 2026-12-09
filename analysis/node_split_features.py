"""Final-day task A, step 2: features that generalise across scale (node split).

Phase 4a: the RF trained on 1-2 nodes was no better than the library default on
4-node Alltoall (IB regret 9.47% vs 9.00%). Trees cannot extrapolate: a 4 x 16
config has nprocs = 64, beyond every training value, so it is treated like 32.
Here we try features that put 4-node configs inside the training range:
log2(nprocs), log2(msg_bytes * nprocs) (total data volume, the size Open MPI's
own Allgather rule and its dynamic-rule matching use, data/ompi_dynamic_rules.txt)
and log2(msg_bytes * PPN).

Protocol (fixed before any result was seen; the 4-node configs are not touched
until the last step):
  1. Candidate feature sets F0..F5 (FSETS below). F0 is the Phase 4a set.
  2. Selection: train on 1-node configs, validate on 2-node configs, RF with the
     Phase 4a grid search (analyze.grid), seeds 0..SEL_SEEDS-1. IPoIB has no
     1-node runs (1-node runs are shared memory only and were run once, under
     IB, by design), so for IPoIB the 1-node training configs are those shared
     intra-node runs and validation is on IPoIB 2-node configs.
  3. Choice, per collective: the set with the lowest RF mean validation regret,
     averaged over the two transports. Ties (within 0.05 points) go to the set
     listed first. GB is reported with the same choice.
  4. Test, once: train on 1-2 nodes, test on 4 nodes, base F0 and the chosen set
     only, RF and GB, 10 seeds (Phase 4a's seeds). For IPoIB "1-2 nodes" = the
     shared 1-node runs + IPoIB 2-node runs; the Phase 4a IPoIB number (train on
     2 nodes only, F0) is recomputed alongside for reference.
  5. Random 70/30 split (Phase 4a's splits, 10 seeds), F0 vs chosen set, RF and
     GB, to check the random-split results do not get worse.

Outputs: data/p6_node_features_report.txt (every number), data/p6_node_features_runs.csv
(per seed), data/p6_node_choices.csv (seed-0 RF choices for the 4-node configs,
F0 and chosen set; used by analysis/make_rules.py for table (b)).

Run: py analysis/node_split_features.py --rf-only   (RF only, quick: writes the table (b) choices)
     py analysis/node_split_features.py             (RF + GB + random-split check, slow)
"""
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.model_selection import train_test_split

sys.path.insert(0, str(Path(__file__).resolve().parent))
import analyze as A  # noqa: E402

ROOT = A.ROOT
SEL_SEEDS = 5
TEST_SEEDS = 10
MODELS_NOW = ["RF", "GB"]  # --rf-only: ["RF"] (quick run that writes the table (b) choices)
SKIP_RANDOM = False
SUFFIX = ""
FSETS = {
    "F0": ["log2_msg", "nodes", "ppn", "nprocs"],                       # Phase 4a
    "F1": ["log2_msg", "log2_nprocs", "log2_ppn"],
    "F2": ["log2_msg", "log2_nprocs", "log2_ppn", "log2_total"],
    "F3": ["log2_msg", "log2_nprocs", "log2_ppn", "log2_total", "log2_msgppn"],
    "F4": ["log2_total", "log2_msgppn", "log2_nprocs"],
    "F5": ["log2_msg", "nodes", "ppn", "nprocs", "log2_total", "log2_msgppn"],
}
FDESC = {
    "F0": "log2 msg, nodes, PPN, nprocs (Phase 4a)",
    "F1": "log2 msg, log2 nprocs, log2 PPN",
    "F2": "F1 + log2(msg*nprocs)",
    "F3": "F1 + log2(msg*nprocs) + log2(msg*PPN)",
    "F4": "log2(msg*nprocs), log2(msg*PPN), log2 nprocs",
    "F5": "F0 + log2(msg*nprocs) + log2(msg*PPN)",
}


def load(tr):
    cfg = pd.read_csv(ROOT / "data" / f"p4a_configs_{tr}.csv")
    return cfg


def add_feats(df):
    df = df.copy()
    df["log2_nprocs"] = np.log2(df.nprocs)
    df["log2_ppn"] = np.log2(df.ppn)
    df["log2_total"] = np.log2(df.msg_bytes * df.nprocs)
    df["log2_msgppn"] = np.log2(df.msg_bytes * df.ppn)
    return df.reset_index(drop=True)


def fit_predict(model, feats, train, test, seed):
    gs = A.grid(model, seed, -1)
    gs.fit(train[feats].to_numpy(float), train.oracle.to_numpy(dtype=object))
    return gs.predict(test[feats].to_numpy(float))


def evaluate(model, feats, train, test, seed):
    p = fit_predict(model, feats, train, test, seed)
    r, _ = A.score(test, p)
    return r, p


def main():
    t0 = time.time()
    rep = []

    def say(s=""):
        print(s, flush=True)
        rep.append(s)

    ib = add_feats(load("ib"))
    ipoib = add_feats(load("ipoib"))
    one = ib[ib.nodes == 1]  # shared-memory runs, used for both transports
    data = {"ib": ib, "ipoib": ipoib}
    say("Task A step 2: node-split features (analysis/node_split_features.py, %s)"
        % time.strftime("%Y-%m-%d %H:%M"))
    say("Data: data/p4a_configs_{ib,ipoib}.csv (Phase 3 sweep medians, oracle labels).")
    say("Feature sets:")
    for k, v in FDESC.items():
        say("  %s: %s" % (k, v))
    say()
    rows = []

    # ---- 2. selection: train 1 node, validate 2 nodes -------------------------
    say("== 1. Selection: train on 1-node configs, validate on 2-node configs "
        "(mean over seeds 0-%d) ==" % (SEL_SEEDS - 1))
    say("   IPoIB validation trains on the shared 1-node (intra-node) runs.")
    val = {}
    for coll in A.COLLS:
        for tr in ["ib", "ipoib"]:
            trn = one[one.collective == coll].copy()
            trn["transport"] = tr
            vset = data[tr][(data[tr].collective == coll) & (data[tr].nodes == 2)]
            dflt, _ = A.score(vset, vset.default_rule.to_numpy(), times=vset.t_default,
                              acc=np.mean(vset.default_rule == vset.oracle))
            val[(coll, tr, "Default", "-")] = dflt
            for fs, feats in FSETS.items():
                for model in MODELS_NOW:
                    rs = []
                    for seed in range(SEL_SEEDS):
                        r, _ = evaluate(model, feats, trn, vset, seed)
                        rs.append(r)
                        rows.append(dict(stage="select", collective=coll, transport=tr,
                                         fset=fs, model=model, seed=seed, **r))
                    val[(coll, tr, model, fs)] = {k: np.mean([r[k] for r in rs])
                                                  for k in ["acc", "regret_mean", "regret_median",
                                                            "slow10", "spd_default"]}
            print("  selection %s %s done (%.0f s)" % (coll, tr, time.time() - t0), flush=True)
    chosen = {}
    for coll in A.COLLS:
        say("[%s] n_train = %d (1 node), n_val = %d per transport (2 nodes)"
            % (coll, (one.collective == coll).sum(),
               ((ib.collective == coll) & (ib.nodes == 2)).sum()))
        say("  %-4s %-5s %22s %22s %10s" % ("set", "model", "IB acc% / regret%",
                                             "IPoIB acc% / regret%", "avg regret"))
        for tr in ["ib", "ipoib"]:
            pass
        d_ib, d_ip = val[(coll, "ib", "Default", "-")], val[(coll, "ipoib", "Default", "-")]
        say("  %-4s %-5s %10.1f / %8.2f %10.1f / %8.2f %10.2f"
            % ("-", "Dflt", d_ib["acc"], d_ib["regret_mean"], d_ip["acc"], d_ip["regret_mean"],
               (d_ib["regret_mean"] + d_ip["regret_mean"]) / 2))
        avg = {}
        for fs in FSETS:
            for model in MODELS_NOW:
                a, b = val[(coll, "ib", model, fs)], val[(coll, "ipoib", model, fs)]
                m = (a["regret_mean"] + b["regret_mean"]) / 2
                if model == "RF":
                    avg[fs] = m
                say("  %-4s %-5s %10.1f / %8.2f %10.1f / %8.2f %10.2f"
                    % (fs, model, a["acc"], a["regret_mean"], b["acc"], b["regret_mean"], m))
        best = min(avg.values())
        chosen[coll] = next(fs for fs in FSETS if avg[fs] <= best + 0.05)
        say("  CHOSEN for %s (lowest RF avg validation regret): %s = %s"
            % (coll, chosen[coll], FDESC[chosen[coll]]))
    say()

    # ---- 4. test once on 4 nodes ---------------------------------------------
    say("== 2. Test (once): train on 1-2 nodes, test on 4 nodes, seeds 0-%d ==" % (TEST_SEEDS - 1))
    say("   IPoIB '1-2 nodes' = shared 1-node runs + IPoIB 2-node runs. 'F0, 2n only' is the")
    say("   Phase 4a IPoIB protocol (train on IPoIB 2 nodes only), recomputed for reference.")
    choices = []
    test_sum = {}
    for coll in A.COLLS:
        for tr in ["ib", "ipoib"]:
            d = data[tr][data[tr].collective == coll]
            tst = d[d.nodes == 4]
            if tr == "ib":
                trn = d[d.nodes <= 2]
            else:
                o = one[one.collective == coll].copy()
                o["transport"] = "ipoib"
                trn = pd.concat([o, d[d.nodes == 2]], ignore_index=True)
            variants = [("F0", trn), (chosen[coll], trn)]
            if tr == "ipoib":
                variants.append(("F0, 2n only", d[d.nodes == 2]))
            seen = set()
            dflt, _ = A.score(tst, tst.default_rule.to_numpy(), times=tst.t_default,
                              acc=np.mean(tst.default_rule == tst.oracle))
            test_sum[(coll, tr, "Default", "-")] = dflt
            for fs_label, trset in variants:
                if fs_label in seen:
                    continue
                seen.add(fs_label)
                feats = FSETS[fs_label.split(",")[0]]
                for model in MODELS_NOW:
                    rs = []
                    for seed in range(TEST_SEEDS):
                        r, p = evaluate(model, feats, trset, tst, seed)
                        rs.append(r)
                        rows.append(dict(stage="test", collective=coll, transport=tr,
                                         fset=fs_label, model=model, seed=seed, **r))
                        if model == "RF" and seed == 0 and fs_label in ("F0", chosen[coll]):
                            for (_, c), a in zip(tst.iterrows(), p):
                                choices.append(dict(transport=tr, collective=coll, nodes=c.nodes,
                                                    ppn=c.ppn, nprocs=c.nprocs,
                                                    msg_bytes=c.msg_bytes, fset=fs_label,
                                                    choice=a))
                    test_sum[(coll, tr, model, fs_label)] = {
                        k: (np.mean([r[k] for r in rs]), np.std([r[k] for r in rs], ddof=1))
                        for k in ["acc", "regret_mean", "regret_median", "slow10", "spd_default"]}
            print("  test %s %s done (%.0f s)" % (coll, tr, time.time() - t0), flush=True)
    for coll in A.COLLS:
        say("[%s] chosen set %s; n_test = %d per transport (4 nodes)"
            % (coll, chosen[coll], ((ib.collective == coll) & (ib.nodes == 4)).sum()))
        for tr in ["ib", "ipoib"]:
            d = test_sum[(coll, tr, "Default", "-")]
            say("  %s  Default        acc %5.1f%%  regret mean %7.2f%%  median %5.2f%%  >10%% slow %5.1f%%"
                % (A.TR_LABEL[tr].ljust(5), d["acc"], d["regret_mean"], d["regret_median"],
                   d["slow10"]))
            for key in sorted(k for k in test_sum if k[0] == coll and k[1] == tr and k[2] != "Default"):
                s = test_sum[key]
                say("  %s  %-3s %-11s acc %5.1f%% +-%4.1f  regret mean %7.2f%% +-%5.2f  median %5.2f%%  "
                    ">10%% slow %5.1f%%  spd vs def %+6.2f%%"
                    % (A.TR_LABEL[tr].ljust(5), key[2], key[3], s["acc"][0], s["acc"][1],
                       s["regret_mean"][0], s["regret_mean"][1], s["regret_median"][0],
                       s["slow10"][0], s["spd_default"][0]))
    say()
    # the quick run writes the choices used by make_rules.py; the full run writes a copy to
    # compare (same seeds, so it must be identical)
    pd.DataFrame(choices).to_csv(ROOT / "data" / ("p6_node_choices.csv" if SKIP_RANDOM else
                                                  "p6_node_choices_fullrun.csv"), index=False)
    if SKIP_RANDOM:
        finish(rows, rep, t0, say)
        return

    # ---- 5. random split check -----------------------------------------------
    say("== 3. Random 70/30 split (Phase 4a splits), F0 vs chosen set, seeds 0-%d ==" % (TEST_SEEDS - 1))
    for coll in A.COLLS:
        if chosen[coll] == "F0":
            say("[%s] chosen set is F0: nothing to compare" % coll)
            continue
        for tr in ["ib", "ipoib"]:
            sub = data[tr][data[tr].collective == coll]
            out = {}
            for fs in ["F0", chosen[coll]]:
                for model in MODELS_NOW:
                    rs = []
                    for seed in range(TEST_SEEDS):
                        tr_, te_ = train_test_split(sub, test_size=0.3, random_state=seed,
                                                    stratify=A.strat_labels(sub.oracle))
                        r, _ = evaluate(model, FSETS[fs], tr_, te_, seed)
                        rs.append(r)
                        rows.append(dict(stage="random", collective=coll, transport=tr, fset=fs,
                                         model=model, seed=seed, **r))
                    out[(fs, model)] = rs
            for model in MODELS_NOW:
                a, b = out[("F0", model)], out[(chosen[coll], model)]
                say("[%s] %s %s: acc %.1f -> %.1f%%, regret mean %.2f -> %.2f%%, "
                    "median %.2f -> %.2f%%"
                    % (coll, A.TR_LABEL[tr].ljust(5), model,
                       np.mean([r["acc"] for r in a]), np.mean([r["acc"] for r in b]),
                       np.mean([r["regret_mean"] for r in a]), np.mean([r["regret_mean"] for r in b]),
                       np.mean([r["regret_median"] for r in a]),
                       np.mean([r["regret_median"] for r in b])))
            print("  random %s %s done (%.0f s)" % (coll, tr, time.time() - t0), flush=True)
    say()
    finish(rows, rep, t0, say)


def finish(rows, rep, t0, say):
    say("Run time %.0f s. Models: %s." % (time.time() - t0, ", ".join(MODELS_NOW)))
    pd.DataFrame(rows).to_csv(ROOT / "data" / f"p6_node_features_runs{SUFFIX}.csv", index=False)
    (ROOT / "data" / f"p6_node_features_report{SUFFIX}.txt").write_text("\n".join(rep) + "\n",
                                                                         encoding="utf-8")


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--rf-only", action="store_true",
                    help="RF only, no random-split check (quick; writes the table (b) choices "
                         "and data/p6_node_features_{report,runs}_rf.*)")
    a = ap.parse_args()
    if a.rf_only:
        MODELS_NOW, SKIP_RANDOM, SUFFIX = ["RF"], True, "_rf"
    main()
