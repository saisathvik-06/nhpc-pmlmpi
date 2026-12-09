"""Final-day task A, step 3: per-configuration algorithm choices -> Open MPI rules files.

One rules file per (table, transport, nodes, PPN) layout, holding both
collectives, for coll_tuned's dynamic rules (format and matching verified in
the Open MPI 2.1.1 source, data/ompi_dynamic_rules.txt):

    --mca coll_tuned_use_dynamic_rules 1
    --mca coll_tuned_dynamic_rules_filename cluster/rules/<table>/<tr>_n<N>_p<P>.rules

Inside a file nprocs is fixed, so each collective gets one comm-size entry
(= nprocs). The rule for OMB size s sits at threshold s * nprocs (the size
Open MPI matches on is type_size * comm_size * count), except that the 1 B rule
sits at 0 (the file is rejected if the first rule is not at 0). Consecutive
sizes with the same choice are merged. Numbers are written without leading
zeros (fscanf "%li" would read "010" as octal).

Tables (choices per configuration = transport, collective, nodes, PPN, size):
  oof     (a) RF out-of-fold choices: each configuration predicted by an RF that
              never saw it (Phase 4a 10-fold runs, seed 0; data/p4a_predictions_*.csv,
              column rf_oof_choice_seed0).
  node    (b) RF node-split choices for 4-node configurations, RF trained on
              1-2 nodes only, Phase 4a features F0 (data/p6_node_choices.csv,
              seed 0; same model as Phase 4a's rf_node_choice_seed0 for IB).
  nodefx  (b') same, with the feature set chosen in step 2 (written only if step 2
              chose a set other than F0 for at least one collective).
  exh     (c) exhaustive best from the Phase 3 sweep (the oracle; upper bound).
A choice that is not valid for the layout (e.g. two_proc on more than 2 ranks)
is written as algorithm 0, which makes Open MPI use its fixed default for that
size (the same convention as Phase 4a: an invalid pick is charged the default).

Every file is read back with a Python copy of Open MPI's parser and matching
(read_rules, lookup below, mirroring coll_tuned_dynamic_file.c and
coll_tuned_dynamic_rules.c) and checked size by size against the intended
choices.

Also reported: how many configurations with the same process count but a
different nodes x PPN layout would conflict if one comm-size-keyed table had to
serve all layouts (Open MPI's rules are keyed by comm size only).

Outputs:
  cluster/rules/<table>/<tr>_n<N>_p<P>.rules
  data/p6_tables.csv       one row per configuration: choices of every table,
                           their Phase 3 sweep times, the default's time, and
                           the predicted speedup over the default
  data/p6_rules_report.txt validity, read-back check, conflicts, predicted speedups

Run: py analysis/make_rules.py   (after analysis/node_split_features.py)
     py analysis/make_rules.py --proof   check the step-4 proof job instead
"""
import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
RULES = ROOT / "cluster" / "rules"
COLL_ID = {"allgather": 0, "alltoall": 3}           # coll_base_functions.h 40-44
ALG_ID = {                                          # *_decision.c enum tables
    "allgather": {"linear": 1, "bruck": 2, "recursive_doubling": 3, "ring": 4,
                  "neighbor": 5, "two_proc": 6},
    "alltoall": {"linear": 1, "pairwise": 2, "modified_bruck": 3, "linear_sync": 4,
                 "two_proc": 5},
}
ALG_NAME = {c: {v: k for k, v in d.items()} for c, d in ALG_ID.items()}
SIZES = [2 ** i for i in range(21)]
TABLE_DESC = {
    "oof": "(a) RF out-of-fold (10-fold, seed 0)",
    "node": "(b) RF node split, trained on 1-2 nodes, features F0 (seed 0)",
    "nodefx": "(b') RF node split, trained on 1-2 nodes, step-2 feature set (seed 0)",
    "exh": "(c) exhaustive best from the Phase 3 sweep",
}


def valid(coll, alg, nprocs):
    """Same skip rules as the sweep (cluster/make_plan.valid_algs)."""
    if alg == "two_proc":
        return nprocs == 2
    if alg == "recursive_doubling":
        return nprocs & (nprocs - 1) == 0
    if alg == "neighbor":
        return nprocs % 2 == 0
    return alg in ALG_ID[coll]


# ---------------------------------------------------------------------------
# Writing and reading rules files
# ---------------------------------------------------------------------------
def rules_for(coll, nprocs, choices):
    """choices: {msg_bytes: alg name} for the 21 sizes -> [(threshold, alg_id, name)]."""
    out = []
    for s in SIZES:
        name = choices[s]
        aid = ALG_ID[coll][name] if valid(coll, name, nprocs) else 0
        thr = 0 if s == 1 else s * nprocs
        if out and out[-1][1] == aid:
            continue
        out.append((thr, aid, name if aid else "%s(invalid->default)" % name))
    return out


def write_file(path, header, nprocs, per_coll):
    lines = ["# " + h for h in header]
    lines.append("%d            # collectives in this file" % len(per_coll))
    for coll, rules in per_coll.items():
        lines.append("%d            # %s" % (COLL_ID[coll], coll.upper()))
        lines.append("1            # comm sizes")
        lines.append("%d           # comm size (nprocs)" % nprocs)
        lines.append("%d            # message rules" % len(rules))
        for thr, aid, name in rules:
            lines.append("%d %d 0 0      # %s from msg %d B" % (thr, aid, name,
                                                             max(thr // nprocs, 1)))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="ascii", newline="\n")


def tokens(text):
    """getnext() of coll_tuned_dynamic_file.c: integers; '#' skips to end of line."""
    out = []
    for line in text.splitlines():
        line = line.split("#", 1)[0]
        for t in line.split():
            if not t.lstrip("-").isdigit() or (len(t) > 1 and t.startswith("0")):
                raise ValueError("token %r would not parse as intended with %%li" % t)
            out.append(int(t))
    return out


def read_rules(text):
    """Parse like ompi_coll_tuned_read_rules_config_file. Returns
    {coll_id: [(comsize, [(msg, alg), ...]), ...]} or raises like the C code
    rejects (it then falls back to the fixed rules)."""
    it = iter(tokens(text))
    rules = {}
    for _ in range(next(it)):
        ci = next(it)
        coms = []
        for _ in range(next(it)):
            cs = next(it)
            msgs = []
            for k in range(next(it)):
                ms, alg, _fan, _seg = next(it), next(it), next(it), next(it)
                if k == 0 and ms != 0:
                    raise ValueError("first message rule not at 0: file rejected")
                msgs.append((ms, alg))
            coms.append((cs, msgs))
        rules[ci] = coms
    return rules


def lookup(rules, coll, nprocs, msg_bytes, type_size=1):
    """Algorithm id Open MPI would run (0 = fixed decision), as in
    get_com_rule_ptr + get_target_method_params + *_intra_dec_dynamic."""
    coms = rules.get(COLL_ID[coll])
    if not coms:
        return 0
    best = coms[0]
    for cs, msgs in coms:                  # last comsize <= nprocs, stop at first larger
        if cs > nprocs:
            break
        best = (cs, msgs)
    dsize = type_size * nprocs * msg_bytes  # decision_dynamic.c 117-119 / 405-407
    alg = best[1][0][1]
    for ms, a in best[1]:
        if ms <= dsize:
            alg = a
        else:
            break
    return alg


# ---------------------------------------------------------------------------
# Tables
# ---------------------------------------------------------------------------
def load_tables():
    rows = []
    for tr in ["ib", "ipoib"]:
        cfg = pd.read_csv(ROOT / "data" / f"p4a_configs_{tr}.csv")
        pred = pd.read_csv(ROOT / "data" / f"p4a_predictions_{tr}.csv")
        key = ["transport", "collective", "nodes", "ppn", "nprocs", "msg_bytes"]
        assert (pred[key].to_numpy() == cfg[key].to_numpy()).all()
        t = cfg[key + ["oracle", "default_rule", "decidable", "t_default", "t_oracle"]
                + [c for c in cfg.columns if c.startswith("t:")]].copy()
        t["oof"] = pred["rf_oof_choice_seed0"].to_numpy()
        t["exh"] = cfg["oracle"].to_numpy()
        t["p4a_node"] = pred["rf_node_choice_seed0"].to_numpy()
        rows.append(t)
    T = pd.concat(rows, ignore_index=True)
    nc = pd.read_csv(ROOT / "data" / "p6_node_choices.csv")
    key = ["transport", "collective", "nodes", "ppn", "msg_bytes"]
    chosen = {}
    f0 = nc[nc.fset == "F0"][key + ["choice"]].rename(columns={"choice": "node"})
    fx = nc[nc.fset != "F0"][key + ["choice"]].rename(columns={"choice": "nodefx"})
    T = T.merge(f0, on=key, how="left")
    if len(fx):
        T = T.merge(fx, on=key, how="left")
    for coll, g in nc.groupby("collective"):
        sets = sorted(set(g.fset) - {"F0"})
        chosen[coll] = sets[0] if sets else "F0"
    if "nodefx" not in T:
        T["nodefx"] = np.nan
    # collectives whose chosen set is F0 have no separate nodefx choices: same as node
    for coll, fs in chosen.items():
        m = (T.collective == coll) & (T.nodes == 4)
        if fs == "F0":
            T.loc[m, "nodefx"] = T.loc[m, "node"]
    return T, chosen


def t_of(T, col):
    out = np.full(len(T), np.nan)
    for i, (a, n, c) in enumerate(zip(T[col], T.nprocs, T.collective)):
        if isinstance(a, str):
            if valid(c, a, n) and ("t:" + a) in T.columns and not np.isnan(T["t:" + a].iat[i]):
                out[i] = T["t:" + a].iat[i]
            else:
                out[i] = T["t_default"].iat[i]  # invalid -> default (written as alg 0)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--proof", action="store_true", help="analyse the step-4 proof job")
    a = ap.parse_args()
    if a.proof:
        return proof()
    rep = []

    def say(s=""):
        print(s)
        rep.append(s)

    T, chosen = load_tables()
    tables = ["oof", "node", "exh"]
    if any(fs != "F0" for fs in chosen.values()):
        tables.insert(2, "nodefx")
    say("Task A step 3: rules tables (analysis/make_rules.py)")
    say("Step-2 feature set chosen per collective: " +
        ", ".join("%s %s" % kv for kv in chosen.items()))
    for tb in tables:
        say("  %-7s %s" % (tb, TABLE_DESC[tb]))
    # node table (F0) must equal Phase 4a's rf_node_choice_seed0 for IB (same model, same seed)
    m = (T.transport == "ib") & (T.nodes == 4)
    same = (T.loc[m, "node"] == T.loc[m, "p4a_node"]).mean()
    say("Check: table 'node' (IB) equals Phase 4a rf_node_choice_seed0 in %.1f%% of 4-node configs"
        % (100 * same))
    say()

    # ---- write files ---------------------------------------------------------
    say("== 1. Files written (cluster/rules/<table>/<transport>_n<nodes>_p<ppn>.rules) ==")
    nfiles, nbad, ninvalid = 0, 0, {}
    for tb in tables:
        sub = T if tb in ("oof", "exh") else T[T.nodes == 4]
        for (tr, n, p), g in sub.groupby(["transport", "nodes", "ppn"]):
            nprocs = n * p
            per = {}
            for coll in ["allgather", "alltoall"]:
                gc = g[g.collective == coll].set_index("msg_bytes")
                ch = {s: gc.at[s, tb] for s in SIZES}
                per[coll] = rules_for(coll, nprocs, ch)
                ninvalid[tb] = ninvalid.get(tb, 0) + sum(not valid(coll, ch[s], nprocs)
                                                         for s in SIZES)
            path = RULES / tb / f"{tr}_n{n}_p{p}.rules"
            write_file(path, ["Task A rules table '%s': %s" % (tb, TABLE_DESC[tb]),
                              "Layout: %s, %d node(s) x %d PPN = %d ranks. Written by "
                              "analysis/make_rules.py." % (tr, n, p, nprocs),
                              "Rule sizes are msg_bytes * nprocs (data/ompi_dynamic_rules.txt)."],
                       nprocs, per)
            nfiles += 1
            # read back and check every size
            rr = read_rules(path.read_text())
            for coll in ["allgather", "alltoall"]:
                gc = g[g.collective == coll].set_index("msg_bytes")
                for s in SIZES:
                    want = gc.at[s, tb]
                    want_id = ALG_ID[coll][want] if valid(coll, want, nprocs) else 0
                    if lookup(rr, coll, nprocs, s) != want_id:
                        nbad += 1
        say("  %-7s %2d files; invalid choices written as 0 (default): %d"
            % (tb, sub.groupby(["transport", "nodes", "ppn"]).ngroups, ninvalid[tb]))
    say("  read-back check (Python copy of Open MPI's parser + matching, all 21 sizes, both "
        "collectives): %d mismatches in %d files" % (nbad, nfiles))
    say()

    # ---- predicted (sweep) times ------------------------------------------------
    for tb in tables:
        T["tpred_" + tb] = t_of(T, tb)
        T["spdpred_" + tb] = T["t_default"] / T["tpred_" + tb] - 1
    say("== 2. Predicted speedup over the default, from the Phase 3 sweep medians ==")
    say("   mean over configs of t(default)/t(table) - 1; geo = geometric mean of the ratio - 1")
    for tr in ["ib", "ipoib"]:
        for coll in ["allgather", "alltoall"]:
            g = T[(T.transport == tr) & (T.collective == coll)]
            for tb in tables:
                h = g if tb in ("oof", "exh") else g[g.nodes == 4]
                r = h["t_default"] / h["tpred_" + tb]
                say("  %-5s %-9s %-7s n=%3d  mean %+8.2f%%  geo %+7.2f%%  slower than default in %3d "
                    "(by >5%%: %d)"
                    % (tr, coll, tb, len(h), 100 * (r.mean() - 1),
                       100 * (np.exp(np.log(r).mean()) - 1), (r < 1).sum(), (r < 1 / 1.05).sum()))
    say()

    # ---- conflicts in a comm-size-keyed table ---------------------------------
    say("== 3. Conflicts if one table keyed by comm size had to serve every nodes x PPN layout ==")
    say("   group = (transport, collective, nprocs, msg_bytes) with >1 layout; a group conflicts")
    say("   if its layouts' choices differ. 'cost' = mean over the group's configs of")
    say("   t(compromise)/t(layout's own choice) - 1, where the compromise is the one choice among")
    say("   the group's that minimises this (sweep times). For exh (own choice = fastest) it is >= 0;")
    say("   for oof it can be negative: the compromise can beat the RF's own choice.")
    for tb in ["oof", "exh"]:
        for tr in ["ib", "ipoib"]:
            for coll in ["allgather", "alltoall"]:
                g = T[(T.transport == tr) & (T.collective == coll)]
                ng = nconf = ncfg = ncfg_conf = 0
                costs = []
                for _, h in g.groupby(["nprocs", "msg_bytes"]):
                    if len(h) < 2:
                        continue
                    ng += 1
                    ncfg += len(h)
                    if h[tb].nunique() > 1:
                        nconf += 1
                        ncfg_conf += len(h)
                        own = t_of(h, tb)
                        best = None
                        for alg in h[tb].unique():
                            tt = t_of(h.assign(_c=alg), "_c")
                            c = np.mean(tt / own - 1)
                            best = c if best is None or c < best else best
                        costs.append(best)
                say("  %-4s %-5s %-9s %3d groups (%3d configs) share a process count; %3d groups "
                    "(%3d configs) conflict; compromise cost mean %.2f%%, max %.2f%%"
                    % (tb, tr, coll, ng, ncfg, nconf, ncfg_conf,
                       100 * np.mean(costs) if costs else 0, 100 * np.max(costs) if costs else 0))
    say("   Layouts sharing a process count: IB 4 = 1x4, 2x2; 8 = 1x8, 2x4, 4x2; 16 = 1x16, 2x8, "
        "4x4; 32 = 2x16, 4x8. IPoIB 8 = 2x4, 4x2; 16 = 2x8, 4x4; 32 = 2x16, 4x8.")
    say("   Our validation avoids the conflict by passing one file per layout.")
    keep = ["transport", "collective", "nodes", "ppn", "nprocs", "msg_bytes", "oracle",
            "default_rule", "decidable", "t_default", "t_oracle"] + tables + \
        ["tpred_" + t for t in tables] + ["spdpred_" + t for t in tables]
    T[keep].to_csv(ROOT / "data" / "p6_tables.csv", index=False)
    (ROOT / "data" / "p6_rules_report.txt").write_text("\n".join(rep) + "\n", encoding="utf-8")


def proof():
    """Step 4: rules launch vs forced algorithms in job 35580 (data/p6_proof/)."""
    rep = []

    def say(s=""):
        print(s)
        rep.append(s)

    d = pd.read_csv(ROOT / "data" / "p6_proof" / "p6proof_ib.csv", dtype={"algorithm_id": str})
    led = pd.read_csv(ROOT / "data" / "p6_proof" / "p6proof_ib_ledger.csv")
    m = d.groupby(["collective", "algorithm_name", "msg_bytes"]).avg_us.median()
    rr = read_rules((RULES / "proof" / "ib_n2_p4.rules").read_text())
    try:
        read_rules((RULES / "proofbad" / "ib_n2_p4.rules").read_text())
        bad_ok = "accepted (unexpected)"
    except ValueError as e:
        bad_ok = "rejected: %s" % e
    say("Task A step 4: is a rules file really applied? (job 35580, compute01+compute02, IB, "
        "2 nodes x 4 PPN = 8 ranks)")
    say("Launches: %d, ok: %d, repeats per variant: 2 (median shown). Open MPI is a non-debug "
        "build (OPAL_ENABLE_DEBUG 0),"
        % (len(led), (led.status == "ok").sum()))
    say("so coll_base_verbose prints nothing from coll/tuned; the check is by timing.")
    say("Python copy of the parser on the broken file: %s" % bad_ok)
    say()
    nprocs = 8
    for coll in ["allgather", "alltoall"]:
        forced = [a for a in ALG_ID[coll] if (coll, a) in {(c, x) for c, x, _ in m.index}]
        say("[%s] expected algorithm = lookup(proof file, size * nprocs); 'nearest' = forced "
            "algorithm closest in time to the rules launch" % coll)
        say("  %8s %-15s %10s %10s %-15s %8s %10s %10s"
            % ("bytes", "expected", "rules us", "expect us", "nearest", "ratio", "broken us",
               "default us"))
        hit = 0
        per_unit_wrong = 0
        for s in SIZES:
            exp = ALG_NAME[coll][lookup(rr, coll, nprocs, s)]
            tr_ = m[(coll, "rules_proof", s)]
            te = m[(coll, exp, s)]
            near = min(forced, key=lambda a: abs(np.log(m[(coll, a, s)] / tr_)))
            hit += near == exp
            # what the per-rank-size reading (no * nprocs) would have picked
            alt = ALG_NAME[coll][lookup(rr, coll, 1, s)]
            per_unit_wrong += alt != exp
            say("  %8d %-15s %10.2f %10.2f %-15s %8.3f %10.2f %10.2f"
                % (s, exp, tr_, te, near, tr_ / te, m[(coll, "rules_proofbad", s)],
                   m[(coll, "default", s)]))
        rb = np.array([m[(coll, "rules_proofbad", s)] / m[(coll, "default", s)] for s in SIZES])
        ratio = np.array([m[(coll, "rules_proof", s)] /
                          m[(coll, ALG_NAME[coll][lookup(rr, coll, nprocs, s)], s)] for s in SIZES])
        say("  rules launch nearest to the expected forced algorithm at %d of 21 sizes; "
            "t(rules)/t(expected) median %.3f, range %.3f-%.3f"
            % (hit, np.median(ratio), ratio.min(), ratio.max()))
        alts = []
        for s in SIZES:
            exp_id, alt_id = lookup(rr, coll, nprocs, s), lookup(rr, coll, 1, s)
            if alt_id != exp_id:
                alts.append("%d B: %s %.2f vs rules %.2f us (x%.2f)"
                            % (s, ALG_NAME[coll][alt_id], m[(coll, ALG_NAME[coll][alt_id], s)],
                               m[(coll, "rules_proof", s)],
                               m[(coll, "rules_proof", s)] / m[(coll, ALG_NAME[coll][alt_id], s)]))
        say("  a per-rank size (no * nprocs) would expect a different algorithm at %d of 21 sizes;"
            " there the rules launch does NOT match that algorithm:" % per_unit_wrong)
        for x in alts:
            say("    " + x)
        say("  broken file / default: median %.3f, range %.3f-%.3f (falls back to the fixed rules "
            "silently)" % (np.median(rb), rb.min(), rb.max()))
        say()
    (ROOT / "data" / "p6_proof_report.txt").write_text("\n".join(rep) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
