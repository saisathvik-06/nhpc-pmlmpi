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
