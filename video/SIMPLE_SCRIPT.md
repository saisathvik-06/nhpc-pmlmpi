# Simple script: what to show, what to say (about 4:55, no slides)

Keep open before you start: `paper/main.pdf`, VS Code with the code files, and
the VS Code terminal. Run the demo once at least 4 minutes before recording.

---

## 1. Introduction (0:00 – 0:45)

**SHOW:** The PML-MPI paper (`pml-mpi.pdf`), page 1: the title and the Abstract.

**SAY:**
Hi, I'm Sai Sathvik. My project is based on this paper, PML-MPI. In Allgather
and Alltoall, every process sends data to every other process, and MPI has
several algorithms for each. The fastest one depends on message size, nodes and
hardware, and the default often picks wrong. Benchmarking everything on every
new cluster costs a lot of machine time. PML-MPI trains a random forest once, on
eighteen clusters, with hardware features, so a new cluster gets its tuning table
in under a second, within 6 percent of exhaustive tuning.

**SHOW:** My paper (`main.pdf`), page 1: the title and the Abstract.

**SAY:**
But it describes the network only by link speed and width. So my question is:
is link speed enough? I rebuilt its pipeline on our cluster, then kept the same
card and changed only the transport.

---

## 2. What I built (0:45 – 1:25)

**SHOW:** Paper, page 1, Fig. 1 (top of the right column).

**SAY:**
This is what I built. Each node has a 40-gigabit InfiniBand card, and two nodes
can talk over it in two ways: native InfiniBand verbs with RDMA, or TCP over
IPoIB. My feature script reads PML-MPI's hardware features, and they're identical
for both. Then I ran an exhaustive sweep: every algorithm, on one, two and four
nodes, up to sixteen processes per node, message sizes from one byte to one
megabyte. That's 842 runs, all successful. The fastest algorithm in each case is
the label for the random forest, and its choices become an Open MPI rules file.

---

## 3. Code (1:25 – 2:25)

**SHOW:** VS Code, `cluster/bench_lib.sh`, lines 206–213, then lines 232–233.

**SAY:**
I wrote the code with Claude Code, and every prompt is logged. bench_lib.sh runs
each benchmark. These lines force one algorithm or load our rules file with
Open MPI's MCA flags, and this is the mpirun line.

**SHOW:** Same file, lines 353–358.

**SAY:**
Every finished run goes into a ledger, so a killed job is just resubmitted and
skips what's done.

**SHOW:** `analysis/parse_omb.py`, lines 96–117.

**SAY:**
parse_omb.py turns the raw benchmark output into CSV rows.

**SHOW:** `analysis/analyze.py`, lines 140–157, then lines 248–261.

**SAY:**
analyze.py has Open MPI's default rule, checked against its source code, and the
paper's four models: random forest, gradient boosting, KNN and SVM.

**SHOW:** `analysis/make_rules.py`, lines 90–100, then
`cluster/rules/oof/ib_n2_p8.rules`, lines 14–23.

**SAY:**
make_rules.py turns the choices into rules files. The first rule must start at
size zero, or Open MPI silently ignores the whole file. This is the file my demo
uses.

---

## 4. Live demo (2:25 – 3:05)

**SHOW:** VS Code terminal. Run `.\demo\run_demo.ps1`.

**SAY:**
Now a live demo. This script submits a small PBS job: Alltoall on two nodes with
eight processes each, three times with Open MPI's default and three times with
our rules file, after checking that the nodes are clean.

**SHOW:** The table when it appears (after about 13 seconds).

**SAY:**
Here's the result. For small messages Open MPI uses modified Bruck, but our table
picks linear sync, which is about 1.3 to 1.6 times faster. Where both pick the
same algorithm, like 512 bytes, there's no gain. This is just one configuration;
the paper reports the means.

> If a yellow message appears instead of the table, run `py demo\show_saved.py`
> and say: "The nodes are busy right now, so this is the same comparison from my
> saved validation run." Then say the result part above as written.

---

## 5. Results (3:05 – 4:10)

**SHOW:** Paper, page 1, Table I, column "Measured": rows "IB: RF, held out"
(1.0/13.3) and "IPoIB: RF trained on IPoIB" (2.0/40.6).

**SAY:**
Now the measured results. With our random-forest table, Open MPI's Alltoall is
13.3 percent faster than its default on InfiniBand, and 40.6 percent faster on
IPoIB. On InfiniBand that's within half a percent of exhaustive tuning. PML-MPI
reported 2.5 percent.

**SHOW:** Same table, column "Accuracy", row "IB: RF, held out" (81.4/83.8).

**SAY:**
The forest picks the fastest algorithm in 81 to 84 percent of held-out cases;
PML-MPI had 89 to 90.

**SHOW:** Paper, page 2, Fig. 2, panel (a).

**SAY:**
In Figure 2a, each dot is one layout. Allgather gains are small, one to two
percent, because the default already picks the fastest Allgather in 73 percent
of cases.

**SHOW:** Page 2, Fig. 2, panel (c).

**SAY:**
Is link speed enough? No. With identical hardware features, the best algorithm
changes between transports in 47.9 percent of cases, and keeping InfiniBand's
choice on IPoIB is up to 825 times slower. Exceptions: seven layouts lose up to
3.4 percent, and two cases are 8 times slower, from one RF mistake and one host
effect.

---

## 6. Challenges (4:10 – 4:40)

**SHOW:** Page 2, "III. Evaluation", the first paragraph "Testbed" (left column).

**SAY:**
Challenges: one node never ran jobs, and twice our jobs were stopped or removed,
so I made the sweep resumable. Another user's stray processes made three nodes up
to 15 times slower; I proved they weren't mine, left them alone, and moved to
clean nodes. The qsub wrapper ignored options, so dependencies went inside the
job file. TCP stalled at 64 processes, and I verified Open MPI's defaults in its
source.

---

## 7. Conclusion (4:40 – 4:55)

**SHOW:** Page 2, "IV. Conclusion and Future Work" (right column).

**SAY:**
To conclude: PML-MPI's recipe works here, but link speed is not enough; a model
needs a real network feature or a few samples from the new network. Next: more
clusters, more nodes, more collectives. Thank you.
