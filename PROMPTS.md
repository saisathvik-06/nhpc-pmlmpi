# Prompts log

Every prompt that produced code or text for this project, in order (CLAUDE.md rule 5).
Tool: Claude Code (desktop app, Code tab), model Claude Opus 5.5.

---

## P1. 2026-11-27, Phase 1 (cluster probe)

> Read CLAUDE.md. This is Phase 1. Create STATUS.md and PROMPTS.md, and init a git repo. Then, over `ssh nhpc`, find out everything listed under "Unknown, to check in Phase 1" in Section 4: available MPI modules and whether a newer Open MPI than 2.1.1 exists; the forced-algorithm lists for allgather and alltoall from ompi_info; available BTL and PML components; network interfaces on a compute node (run that part through a tiny PBS job, not on the master); whether multi-node MPI jobs work (a 2-node hostname test through qsub); how to request specific nodes in PBS; whether OSU benchmarks and Python exist. Remember that job output lands in ~/.pbs_route/output/. Write the findings to CLUSTER_FACTS.md, update STATUS.md, and tell me if anything blocks Part A or Part B. Ask me before anything that needs a decision.

Produced: `STATUS.md`, `PROMPTS.md`, `CLUSTER_FACTS.md`, git repo, probe scripts in `cluster/probe/`.

## P2. 2026-11-27, Phase 1 wrap-up

> Before we move on: make sure STATUS.md and CLUSTER_FACTS.md contain everything Phase 1 found (the --prefix requirement, compute07 being broken, node choice and hyperthreading fallback, the features we can't measure, the latency difference). Also rename the PDFs in refs/ to pml-mpi.pdf and hipc-model-paper.pdf so they match CLAUDE.md. Commit.

Produced: node-choice section (5a) and hardware-feature availability table (5b) in `CLUSTER_FACTS.md`, fuller Phase 1 findings in `STATUS.md`, renamed `refs/` PDFs.

## P3. 2026-11-27, Phase 2 (OMB build, transport check, smoke test, pilot)

> Phase 2. Following Section 7.1 to 7.3 of CLAUDE.md: get OSU Micro-Benchmarks built on the cluster with Open MPI 2.1.1 (download on my laptop and copy it over if the cluster has no internet). Then run through PBS: (1) osu_latency and osu_bw between two nodes on IB and on IPoIB, to prove the transports differ; (2) a smoke test of osu_allgather with default and with each forced algorithm, confirming each forced algorithm really runs; (3) the pilot from Section 7.4. Write the PBS job template and a parser that turns OMB output into the CSV schema in 7.5. From the pilot's wall time, estimate the full sweep for both transports and propose cuts if it's over about 8 hours total. Update STATUS.md and log this prompt.

Produced: OMB 7.5.3 build on the cluster; `cluster/bench_lib.sh` (launch library), `cluster/make_plan.py` (shuffled plan generator), `cluster/jobs/TEMPLATE.pbs` + Phase 2 jobs, `cluster/plans/p2_*.txt`, `cluster/initfix/initfix.c` (workaround for an Open MPI 2.1.1 openib start-up bug found in this phase), `cluster/README.md`; `analysis/parse_omb.py` (OMB logs to CSV), `analysis/p2_report.py` (Phase 2 tables), `analysis/estimate_sweep.py` (sweep-time estimate); raw logs in `data/raw/`, CSVs in `data/`.

## P4. 2026-11-27, Phase 3 decisions (repeats, node fallback)

> Decisions: (1) use 5 repeats for IPoIB and 3 for IB. (2) If 4 non-hyperthreaded nodes aren't free when a 4-node job is due, compute00 may be used, binding to physical cores only (PPN ≤ 16); prefer non-HT nodes whenever free, and record hostnames so the analysis can check for any effect. Write both decisions into STATUS.md, then commit. Don't submit anything yet.

Produced: both decisions in `STATUS.md` (Decisions taken, Next); `analysis/estimate_sweep.py` gained `--repeats-ib`/`--repeats-ipoib` and a per-job breakdown; `data/p2_estimate_ib3_ipoib5.txt` (new estimate: 4.5–7.3 h, mid 5.9 h; IPoIB 4-node Alltoall split into S6a/S6b so every job stays under 3 h).
