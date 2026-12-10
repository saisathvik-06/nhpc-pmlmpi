# Recording guide: the 5-minute project video

Follow the steps in order. Each step has **TIME** (where you should be on the
recording clock), **DO** (the exact action), **SAY** (the exact words) and
sometimes **NOTE** (what to do if something goes wrong).

- Speaking: 626 words, about 4:28 at a normal pace (140 words a minute). With
  window switches the video ends at about 4:48. Hard limit: 5:00.
- Read the SAY text slowly. Pausing between sentences is fine; there's slack.
- Screens: **VS Code** (code + terminal), and **Microsoft Edge** with three
  PDF tabs (tab 1 = slides, tab 2 = paper page 1, tab 3 = paper page 2).
- Background for everything you say: `video/background_notes.md`.
  Likely questions: `video/qa_cheatsheet.md`.

---

## Before you hit record

Do these 15 to 30 minutes before recording, in this order.

**1. Cluster and VPN**
- [ ] Connect the VPN you use for the cluster.
- [ ] In VS Code's terminal (PowerShell, opened at the project folder), run:
  `ssh nhpc hostname`. It must print `master.local`.

**2. Test the demo once (takes about 15 seconds)**
- [ ] In the same terminal run: `.\demo\run_demo.ps1`
- [ ] It should end with a table and `Total demo time: 00:1x`. On the test run
  (2026-12-10, job 35999) it took **13 seconds**.
- [ ] **Then wait at least 4 minutes before recording the demo step.** After a job
  ends, PBS keeps its two nodes reserved for about 3 minutes, so an immediate
  second run finds no free nodes.
- [ ] If it printed a yellow message instead (nodes busy or not clean), test the
  fallback: `py demo\show_saved.py` (prints instantly). Try the live demo again
  10 minutes later. If it still fails, use the fallback in step 9.
- [ ] Run `cls` to clear the terminal.

**3. VS Code**
- [ ] Open the folder `nhpc-pmlmpi`. Close every open tab.
- [ ] Open these files as tabs, in this order (left to right):
  1. `cluster/bench_lib.sh`
  2. `analysis/parse_omb.py`
  3. `analysis/analyze.py`
  4. `analysis/make_rules.py`
  5. `cluster/rules/oof/ib_n2_p8.rules`
- [ ] Click tab 1 (`bench_lib.sh`) so it is in front, scrolled to the top.
- [ ] Zoom: press `Ctrl` + `=` twice (window zoom level 2). Code and terminal
  text must be easy to read on a phone screen.
- [ ] Hide the side bar (`Ctrl+B`) so the code uses the full width.
- [ ] Bell icon at the bottom right → turn on **Do Not Disturb**. Close any chat or
  Copilot panel.
- [ ] Terminal panel open (`` Ctrl+` ``), about 40% of the window height, cleared.

**4. Edge with three PDF tabs**
- [ ] Tab 1: `video/slides.pdf`. Press `Ctrl+\` until one whole slide fits the
  window. Go to slide 1.
- [ ] Tab 2: `paper/main.pdf`, page 1. Zoom to about 175% and scroll so that
  **Fig. 1** (top of the right column) fills the screen. Table I is just below it.
- [ ] Tab 3: `paper/main.pdf` again, page 2. Use "Fit to width" (`Ctrl+\`)
  and scroll to the top of page 2, so **Fig. 2** (all four panels) is on screen.
- [ ] Switch tabs with `Ctrl+1`, `Ctrl+2`, `Ctrl+3`. Try it once.
- [ ] Close every other Edge tab (nothing personal on screen).

**5. Windows**
- [ ] Notifications off: Settings → System → Notifications → **Do not disturb**
  on (on Windows 10 this is called Focus assist → Alarms only).
- [ ] Close every other app: WhatsApp, Discord, Teams, Outlook, other browsers,
  this Claude window.
- [ ] Recorder: Snipping Tool → Record (`Win+Shift+R`) → select the whole screen →
  microphone **on**. Record a 10-second test and play it back: is the voice clear
  and the code readable?

**6. Start position**
- [ ] Edge in front, tab 1, slide 1. Guide open on your phone or a second screen.
- [ ] Rehearse once with a timer if you can.

---

## Overview

| # | Time | Screen | Part |
|---|---|---|---|
| 1–2 | 0:00–0:33 | Slides 1–2 | Problem and PML-MPI |
| 3 | 0:33–1:16 | Paper p.1, Fig. 1 | What we built |
| 4–8 | 1:16–2:16 | VS Code | Code tour |
| 9–10 | 2:16–2:56 | VS Code terminal | Live demo |
| 11–14 | 2:56–4:00 | Slide 3, paper p.2 / p.1 | Results |
| 15 | 4:00–4:32 | Slide 4 | Challenges |
| 16 | 4:32–4:48 | Slide 5 | Conclusion |

---

## The shot list

### Part 1: Problem and PML-MPI (0:00–0:33)

**Step 1**
- **TIME:** 0:00–0:06
- **DO:** Start recording. Edge, tab 1, slide 1 (title) is on screen.
- **SAY:** "Hi, I'm Sai Sathvik. My NHPC project asks one question: is link speed enough?"

**Step 2**
- **TIME:** 0:06–0:33
- **DO:** Press `Page Down` → slide 2. While you speak, move the mouse over the left
  column, then the right column, and at the end over the blue "Our test" box.
- **SAY:** "In Allgather and Alltoall, every process sends data to every other process. Open MPI has several algorithms for each, and the fastest depends on message size, nodes and hardware. PML-MPI trains a random forest on eighteen clusters to pick it, but describes the network only by link speed and width. So I kept the same card and changed only the transport."

### Part 2: What we built (0:33–1:16)

**Step 3**
- **TIME:** 0:33–1:16
- **DO:** Press `Ctrl+2` (paper, page 1, Fig. 1). Point at, in this order: the blue
  "openib BTL" box, the orange "tcp BTL" box, the grey "Connect-IB HCA" box, the
  "same 11 HW features" text, then the bottom row from **Sweep** to **Tuning table**.
- **SAY:** "This is what I built. Each node has a 40-gigabit InfiniBand card, and two nodes can talk over it in two ways: native InfiniBand verbs with RDMA, or TCP over IPoIB. My feature script reads PML-MPI's hardware features, and they're identical for both. Then I ran an exhaustive sweep: every algorithm, on one, two and four nodes, up to sixteen processes per node, message sizes from one byte to one megabyte. That's 842 runs, all successful. The fastest algorithm in each case is the label for the random forest, and its choices become an Open MPI rules file."

### Part 3: Code tour (1:16–2:16)

How to highlight lines in VS Code: `Ctrl+G`, type the first line number, `Enter`;
then click that line's number in the left margin and **Shift+click** the last
line's number.

**Step 4**
- **TIME:** 1:16–1:34
- **DO:** `Alt+Tab` to VS Code. Tab `bench_lib.sh` is in front. `Ctrl+G` → `206` →
  `Enter`, highlight **lines 206–213** (the `case $l_alg in` block that builds the
  algorithm flags). Then `Ctrl+G` → `232`, highlight **lines 232–233** (the `mpirun` line).
- **SAY:** "I wrote the code with Claude Code, and every prompt is logged. bench_lib.sh runs each benchmark. These lines force one algorithm or load our rules file with Open MPI's MCA flags, and this is the mpirun line."

**Step 5**
- **TIME:** 1:34–1:43
- **DO:** `Ctrl+G` → `353`, highlight **lines 353–358** (`run_sweep`: the `key_done` check and `continue`).
- **SAY:** "Every finished run goes into a ledger, so a killed job is just resubmitted and skips what's done."

**Step 6**
- **TIME:** 1:43–1:49
- **DO:** Click tab `parse_omb.py`. `Ctrl+G` → `96`, highlight **lines 96–117** (`def blocks`).
- **SAY:** "parse_omb.py turns the raw benchmark output into CSV rows."

**Step 7**
- **TIME:** 1:49–2:01
- **DO:** Click tab `analyze.py`. `Ctrl+G` → `140`, highlight **lines 140–157**
  (`def default_rule`). Then `Ctrl+G` → `248`, highlight **lines 248–261** (`def make_models`).
- **SAY:** "analyze.py has Open MPI's default rule, checked against its source code, and the paper's four models: random forest, gradient boosting, KNN and SVM."

**Step 8**
- **TIME:** 2:01–2:16
- **DO:** Click tab `make_rules.py`. `Ctrl+G` → `90`, highlight **lines 90–100**
  (`def rules_for`; point at line 96, `thr = 0 if s == 1 ...`). Then click tab
  `ib_n2_p8.rules` and highlight **lines 14–23** (the ALLTOALL block; point at
  line 18, `linear_sync from msg 1 B`).
- **SAY:** "make_rules.py turns the choices into rules files. The first rule must start at size zero, or Open MPI silently ignores the whole file. This is the file my demo uses."

### Part 4: Live demo (2:16–2:56)

**Step 9**
- **TIME:** 2:16–2:35
- **DO:** Click inside the terminal panel. Type `.\demo\run_demo.ps1` and press
  `Enter`. Start talking straight away. Point at the line `Submitted PBS job ...`
  and then at `nodes clean`.
- **SAY:** "Now a live demo. This script submits a small PBS job: Alltoall on two nodes with eight processes each, three times with Open MPI's default and three times with our rules file, after checking that the nodes are clean."
- **NOTE:** The table appears after about 13 seconds. If a **yellow message**
  appears instead (nodes busy, not clean, or kept in the queue; the script cancels
  its own job by itself), type `py demo\show_saved.py`, press `Enter`, and say
  instead: *"The nodes are busy right now, so this is the same comparison from my
  saved validation run."* Then continue with step 10 unchanged.
- **NOTE:** If ssh fails (red text), the VPN has dropped. Use the fallback the same way.

**Step 10**
- **TIME:** 2:35–2:56
- **DO:** Scroll so the whole table is visible. Point at the rows **1 B to 128 B**
  (speedup about 1.3x–1.6x), then the row **512 B** (`same: linear`, 1.00x), then
  the last two lines ("This is ONE configuration...").
- **SAY:** "Here's the result. For small messages Open MPI uses modified Bruck, but our table picks linear sync, which is about 1.3 to 1.6 times faster. Where both pick the same algorithm, like 512 bytes, there's no gain. This is just one configuration; the paper reports the means."
- **NOTE:** Live numbers can differ by a few hundredths from the test run. If the
  small-message speedups on screen are outside 1.3–1.6, say the range you see.

### Part 5: Results (2:56–4:00)

**Step 11**
- **TIME:** 2:56–3:15
- **DO:** `Alt+Tab` to Edge, `Ctrl+1` (slides), `Page Down` twice → slide 3
  "Key results". Point at the four boxes, left to right.
- **SAY:** "Now the measured results. With our random-forest table, Open MPI's Alltoall is 13.3 percent faster than its default on InfiniBand, and 40.6 percent faster on IPoIB. On InfiniBand that's within half a percent of exhaustive tuning. PML-MPI reported 2.5 percent."

**Step 12**
- **TIME:** 3:15–3:28
- **DO:** `Ctrl+3` (paper, page 2). Point at panel **(a)** (top left): the blue and
  grey bars, then the white dots, then the red dots under "IB Allgather".
- **SAY:** "In Figure 2a, each dot is one layout. Allgather gains are small, one to two percent, because the default already picks the fastest Allgather in 73 percent of cases."

**Step 13**
- **TIME:** 3:28–3:37
- **DO:** `Ctrl+2` (paper, page 1). Scroll down a little to **Table I**. Point at the
  row "IB: RF, held out", column "Accuracy", value **81.4/83.8**.
- **SAY:** "The forest picks the fastest algorithm in 81 to 84 percent of held-out cases; PML-MPI had 89 to 90."

**Step 14**
- **TIME:** 3:37–4:00
- **DO:** `Ctrl+3` (paper, page 2). Point at panel **(c)** (third panel): first at the
  dark blue squares (more than 2x slower), then at the bottom rows of "Alltoall".
- **SAY:** "Is link speed enough? No. With identical hardware features, the best algorithm changes between transports in 47.9 percent of cases, and keeping InfiniBand's choice on IPoIB is up to 825 times slower. Exceptions: seven layouts lose up to 3.4 percent, and two cases are 8 times slower, from one RF mistake and one host effect."

### Part 6: Challenges (4:00–4:32)

**Step 15**
- **TIME:** 4:00–4:32
- **DO:** `Ctrl+1` (slides), `Page Down` → slide 4 "Challenges and how we solved
  them". Move the mouse down the rows as you speak.
- **SAY:** "Challenges: one node never ran jobs, and twice our jobs were stopped or removed, so I made the sweep resumable. Another user's stray processes made three nodes up to 15 times slower; I proved they weren't mine, left them alone, and moved to clean nodes. The qsub wrapper ignored options, so dependencies went inside the job file. TCP stalled at 64 processes, and I verified Open MPI's defaults in its source."

### Part 7: Conclusion (4:32–4:48)

**Step 16**
- **TIME:** 4:32–4:48
- **DO:** `Page Down` → slide 5 "Conclusion and future work". Point at the
  three bullets, then the "Future work" line. Stop recording 2 seconds after
  "Thank you".
- **SAY:** "To conclude: PML-MPI's recipe works here, but link speed is not enough; a model needs a real network feature or a few samples from the new network. Next: more clusters, more nodes, more collectives. Thank you."

---

## If something goes wrong

- **You stumble on a sentence:** pause, say the sentence again, and cut the
  stumble later. Or restart; the demo needs a 4-minute gap between runs.
- **The demo fails during recording:** use the fallback in step 9. It's honest:
  the saved table comes from real validation runs (job 35597, compute04 +
  compute05) and says so in its first line.
- **You are running long:** at step 14, drop the last sentence ("Exceptions...")
  and, at step 15, drop the last sentence. That saves about 20 seconds.
- **A notification pops up:** keep going; cut it later if it shows anything personal.

---

## After recording

- [ ] Check the length: right-click the video file → Properties → Details →
  Length. It must be **5:00 or less**. If it's longer, trim the start or the end
  (open it in Clipchamp or Photos → Trim).
- [ ] Watch it once at normal speed: voice clear, code and numbers readable.
- [ ] Upload to Google Drive: drive.google.com → **New** → **File upload**.
- [ ] Right-click the file → **Share** → under "General access" choose
  **"Anyone with the link"**, role **Viewer** → **Copy link** → **Done**.
- [ ] Test the link in an incognito window (`Ctrl+Shift+N` in Chrome or Edge):
  the video must play without signing in. If Drive says the video is still being
  processed, wait a few minutes and try again.
- [ ] Paste the link where the course asks for it.

---

## What the demo does (so you can explain it)

- `demo/run_demo.ps1` asks PBS over `ssh nhpc` which of compute04/05/06 are free,
  then submits `cluster/demo/demo.pbs.in` for two of them (2 nodes, exclusive,
  walltime 2 minutes). compute01/02/03 are skipped: another user's stray
  processes were still on them on 2026-12-10.
- The job first runs a read-only clean check on both nodes (no stray `pmi_proxy`
  processes, nothing busy for over 10 minutes). Only then it runs OSU's
  `osu_alltoall` 6 times: default, tuned, tuned, default, default, tuned
  (`cluster/plans/demo_ib_n2_p8.txt`), IB transport, 2 nodes × 8 processes,
  1 B to 8 KiB.
- The tuned runs use `cluster/rules/oof/ib_n2_p8.rules`, the same file as the
  validation job 35597. Its choices came from a random forest that never saw
  these configurations (10-fold out-of-fold).
- `demo/demo_table.py` reads the log with the project's own parser
  (`analysis/parse_omb.py`), takes the median of the 3 runs, and names the
  algorithms using Open MPI's default rule and the rules file.
- Test runs on 2026-12-10 (logs in `demo/out/`): jobs 35999 and 36001 on
  compute05 + compute06 took 13 seconds each, end to end. Speedups were
  1.30–1.62x at 1–128 B, every size within 0.03x of the validation run. Job 36000
  went to compute02 + compute03 (before those were excluded): the clean check
  found 6 stray `pmi_proxy` processes on each and ran nothing.
- **Honest framing:** this is one configuration chosen because validation showed
  a clear, stable win there. At 16 KiB the same file is slower (0.85x), and the
  table prints that. The paper reports means over all measured layouts.

---

## Where every number comes from

| Said | Value | Source |
|---|---|---|
| sweep runs | 842, all OK | `data/p3_check_all.txt` line 4 |
| card | 40 Gb/s, 4X QDR | `CLUSTER_FACTS.md` §2 |
| tuned vs default, Alltoall | IB +13.28%, IPoIB +40.58% | `data/p6_validation_report.txt` §5 |
| Allgather | IB +1.04%, IPoIB +1.96% | same, §5 |
| gap to exhaustive, IB Alltoall | 0.48% | `data/p7_paper_numbers.txt` |
| PML-MPI | +2.5% Alltoall (MRI), within 6%, 88.8/89.9% | `refs/pml-mpi.pdf`, `CLAUDE.md` §5 |
| default already fastest, Allgather | 73.4% (185 of 252) | `data/p4a_report_ib.txt` line 31 |
| RF accuracy | 81.4 / 83.8% | `data/p4a_report_ib.txt` lines 49, 63 |
| best algorithm changes | 47.9% (161 of 336) | `data/p4b_report.txt` line 79 |
| IB's choice on IPoIB | up to 825.2x | `data/p4b_report.txt` line 77 |
| losing layouts | 7 of 36 (RF), at most 3.35% | `data/p7_paper_numbers.txt`, "Fig. 2a data" |
| two big losses | 8.43x (host effect), 7.63x (RF mistake) | `data/p7_paper_numbers.txt` |
| stray processes | 16 per node up to 15.59x slower | `STATUS.md`, task A, diag jobs 35591/35594 |
| TCP stall | 211–535 ms per call at 4 × 16 = 64 processes | `data/p5_paper_numbers.txt` line 27 |
| demo | 1.32–1.62x at 1–128 B | `demo/out/35999_demo.log` |
