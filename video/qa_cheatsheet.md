# Q&A cheat sheet: the 10 hardest questions

Honest short answers from our data. Say the number, say where it comes from,
and say the limitation before the professor does. Sources: `STATUS.md` and the
reports in `data/`; plain-words background in `video/background_notes.md`.

---

**1. Your accuracy (81–84%) is lower than PML-MPI's (89–90%). Why should we trust it?**

Accuracy counts exact hits, but often two algorithms are within noise: only
80.6% / 77.0% of our IB configurations are "decidable". On the undecidable ones
the RF's misses cost just 1.3% / 1.0%. What matters is time: the RF is 2.0% /
1.3% from the best (PML-MPI 0.6–5.8%), and measured within 1.2% / 0.5% of the
exhaustive table.

**2. You report +13.3% and PML-MPI +2.5%. Are you better than PML-MPI?**

No, that comparison isn't fair: different library, cluster and baseline.
Most of our gain is a weakness of Open MPI 2.1.1's default: it never uses
linear sync, the fastest Alltoall in 112 of 252 IB configurations. The fair
comparison is the gap to exhaustive tuning: ours 0.5% (IB Alltoall),
theirs at most 6%.

**3. With one cluster, hardware features are constant. Did you reproduce the "pre-trained" part at all?**

No, and the paper says so. Their 18-cluster data, code and model aren't public,
so we reproduced the per-cluster pipeline (sweep, features, four models,
splits, measured tables). We used the one cluster to test a single assumption:
whether link speed and width describe the network well enough.

**4. Nobody runs MPI over IPoIB. Isn't the transport test artificial?**

It is a controlled experiment. It's the only way to change network behaviour
while every PML-MPI feature stays identical (shown by the feature script). It
stands in for real hidden differences: drivers, firmware, protocol limits,
congestion. And we saw the same thing without changing the transport: two node
pairs with the same CPU model, card, link and `ib0` settings had different best
IPoIB algorithms at 2 × 16, 64 KiB. (Not identical in every feature: compute05
has hyperthreading on, so its thread count differs.)

**5. The demo looks cherry-picked.**

Yes, it is one configuration, chosen because validation showed a clear win, and
the video says so. The paper reports means over all 36 measured layouts,
including the losses: 7 RF layout means slower than the default by up to 3.4%,
and two single cases about 8× slower (one RF mistake, one host effect).

**6. How do you know Open MPI really ran the algorithm you forced, or your rules file?**

Our build is non-debug, so verbose output shows nothing; we checked by timing.
Every forced algorithm gives its own curve, and two-proc on 8 processes aborts.
A rules file runs within 0.98–1.05× of the forced algorithm it names, and a
deliberately broken file gives the default's times. The file format and the
"size × processes" matching were read from the Open MPI 2.1.1 source.

**7. Your node split fails on Alltoall. Doesn't that break the "train small, run large" idea?**

Partly, yes. Trained on 1–2 nodes and tested on 4, the RF's regret is 9.5% vs
the default's 9.0%. The loss is mostly at 4 × 16, which the small nodes never
showed. At 4 × 2–8 it was measured 7.8% faster than the default. Scale features
(data volume) didn't fix it. PML-MPI did better here (86.7%); more node counts
are future work. 4 × 16 wasn't validated because four clean nodes were never free.

**8. The cluster is shared and noisy. How do you know the differences are real?**

Repeats (IB 3, IPoIB 5) in shuffled order, medians, and exclusive nodes.
IB noise is about 1%; re-choosing the best on 2 repeats and scoring on the 3rd
loses only 0.3–0.4%. For Q2 we count only changes beyond noise too: 31.0% of
pairs even under that strict test. The validation ran on clean nodes, and the
default matched the sweep within 1–3%.

**9. Isn't 825× an artifact?**

It's real but extreme: at 4 × 16 over IPoIB, linear and linear sync stall
0.2–0.5 s per call (consistent with TCP incast and its 200 ms retransmission
timeout), while modified Bruck needs about 1 ms. That's why we also report
results without 4 × 16 (Alltoall regret 42.2% for the IB-trained RF) and
medians. Even without it, the IB-trained RF is worse than Open MPI's default on
IPoIB Allgather (12.4% vs 5.5%).

**10. What did you do yourself, and what did the AI do?**

Claude Code wrote the code and the draft text and ran jobs on my prompts, all
logged in `PROMPTS.md`, as the course allows. I chose the questions and the
transport test, made every decision (repeats, nodes, what to do about the stray
processes, cut-offs), and checked the results. `paper/check_numbers.py` ties
every number in the paper to a file in `data/`.

---

**Spare answers (if there's time)**

- *Why Open MPI 2.1.1 and not MVAPICH2 like the paper?* It runs on the compute
  nodes, lets us force each algorithm, and has a TCP transport for IPoIB.
  MVAPICH2 2.0 has no simple IPoIB path. Stated as a limitation.
- *Is ML even needed?* For Allgather barely: one size threshold has 4.4% regret vs
  the RF's 2.0% (IB). For Alltoall yes: 9.7% vs 1.3%.
- *How much does a few IPoIB samples help?* With 17 IPoIB configurations (10%) an
  IPoIB-trained RF already beats the IB-trained one on Allgather (11.3% vs 12.4%
  regret); 8 are enough for Alltoall.
- *What would you do next?* Network features measured on many clusters, 8 nodes
  and 4 × 16, Allreduce and Bcast, a real application (MiniFE) with our rules,
  and MVAPICH2.
