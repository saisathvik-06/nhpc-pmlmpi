"""Write a plan file (one OSU launch per line) for cluster/bench_lib.sh.

Every valid (transport, collective, algorithm, nodes, PPN) combination is
generated, including alg 0 = library default. Repeats are laid out in
rounds: round 1 holds every configuration once in shuffled order, then
round 2 (shuffled again), and so on. That spreads the repeats of one
configuration over the whole job, so a slow period on the shared cluster
hits all algorithms roughly equally (CLAUDE.md 7.4).

Validity rules (Open MPI 2.1.1 coll/tuned):
  * two_proc (allgather 6, alltoall 5) only when there are exactly 2 ranks.
  * recursive_doubling (allgather 3) only for a power-of-two rank count
    (otherwise the library silently falls back to Bruck, which would
    mislabel the data).
  * neighbor (allgather 5) only for an even rank count (otherwise it
    silently falls back to ring).
  * 1-node runs are intra-node (shared memory), identical for every
    transport, so by default they are generated for the first transport only.

Example (the Phase 2 pilot):
  py cluster/make_plan.py --transports ib --colls allgather --nodes 2 \
     --ppn 4 --repeats 3 --seed 1 --out cluster/plans/p2_pilot.txt
"""
import argparse
import random
import sys

ALGS = {
    "allgather": {1: "linear", 2: "bruck", 3: "recursive_doubling",
                  4: "ring", 5: "neighbor", 6: "two_proc"},
    "alltoall": {1: "linear", 2: "pairwise", 3: "modified_bruck",
                 4: "linear_sync", 5: "two_proc"},
}


def valid_algs(coll, nprocs):
    """Algorithm ids to run for this collective and rank count (0 = default)."""
    out = [0]
    for alg_id, name in ALGS[coll].items():
        if name == "two_proc" and nprocs != 2:
            continue
        if name == "recursive_doubling" and nprocs & (nprocs - 1):
            continue
        if name == "neighbor" and nprocs % 2:
            continue
        out.append(alg_id)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--transports", nargs="+", default=["ib"],
                    choices=["ib", "ipoib", "default"])
    ap.add_argument("--colls", nargs="+", default=["allgather", "alltoall"],
                    choices=sorted(ALGS))
    ap.add_argument("--nodes", nargs="+", type=int, default=[2])
    ap.add_argument("--ppn", nargs="+", type=int, default=[4])
    ap.add_argument("--repeats", type=int, default=3)
    ap.add_argument("--algs", nargs="+", type=int, default=None,
                    help="only these algorithm ids (0 = default); still filtered by validity")
    ap.add_argument("--one-node-all-transports", action="store_true",
                    help="also repeat 1-node runs for every transport (normally only the first)")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    configs = []
    for ti, tr in enumerate(a.transports):
        for coll in a.colls:
            for n in a.nodes:
                if n == 1 and ti > 0 and not a.one_node_all_transports:
                    continue
                for p in a.ppn:
                    for alg in valid_algs(coll, n * p):
                        if a.algs is not None and alg not in a.algs:
                            continue
                        configs.append((tr, coll, alg, n, p))

    rng = random.Random(a.seed)
    lines = []
    for r in range(1, a.repeats + 1):
        block = list(configs)
        rng.shuffle(block)
        lines += ["%s %s %d %d %d %d" % (tr, coll, alg, n, p, r)
                  for (tr, coll, alg, n, p) in block]

    with open(a.out, "w", newline="\n") as f:
        f.write("# Plan written by: py cluster/make_plan.py %s\n" % " ".join(sys.argv[1:]))
        f.write("# %d configurations x %d repeats = %d launches\n"
                % (len(configs), a.repeats, len(lines)))
        f.write("# transport bench alg nodes ppn repeat\n")
        f.write("\n".join(lines) + "\n")
    print("%s: %d configurations x %d repeats = %d launches"
          % (a.out, len(configs), a.repeats, len(lines)))


if __name__ == "__main__":
    main()
