# bench_lib.sh: shared launch logic for every benchmark job.
#
# Sourced by the job scripts in cluster/jobs/*.pbs (POSIX sh, because the
# site's qsub wrapper runs job bodies under /bin/sh). A job script does:
#
#     JOBNAME=p2_pilot
#     . /home/student4/BT2024209/pmlmpi/cluster/bench_lib.sh
#     job_begin
#     run_plan pilot $B/cluster/plans/p2_pilot.txt
#     job_end
#
# ---------------------------------------------------------------------------
# Plan file format: one OSU (OMB) launch per line, whitespace separated
#
#     transport  bench  alg  nodes  ppn  repeat  [extra OMB args ...]
#
#   transport  ib      = native InfiniBand verbs   (--mca btl openib,vader,self)
#              ipoib   = TCP over IPoIB on ib0     (--mca btl tcp,vader,self, ib0 only)
#              default = no BTL flags at all (whatever the library picks)
#   bench      allgather | alltoall   (osu_allgather / osu_alltoall)
#              latency   | bw         (osu_latency / osu_bw, use nodes=2 ppn=1)
#   alg        0 = library default (no coll flags at all)
#              N = forced: --mca coll_tuned_use_dynamic_rules 1
#                          --mca coll_tuned_<bench>_algorithm N
#              - = not a collective (pt2pt)
#   nodes ppn  ranks = nodes*ppn, ppn ranks per node, on the first <nodes>
#              hosts of the job, each rank bound to its own core
#   repeat     repeat number, just recorded in the log
# Blank lines and lines starting with # are skipped.
# Plans are written by cluster/make_plan.py (shuffled) or by hand.
#
# ---------------------------------------------------------------------------
# Output: one log per job, $RESULTS/<jobnum>_<JOBNAME>.log (and a copy on the
# job's stdout, which the wrapper puts in ~/.pbs_route/output/<tag>.out).
# Every launch is wrapped as
#
#     ### BEGIN ts=... job=... tag=... hosts=a+b transport=... bench=...
#               alg_id=... alg_name=... nodes=... ppn=... nprocs=... repeat=...
#               args=<all OMB args>                       (one line)
#     <raw mpirun + OMB output>
#     ### END rc=<exit code> secs=<wall seconds of the mpirun>
#
# analysis/parse_omb.py turns these logs into the CSV schema of CLAUDE.md 7.5.
#
# Why things are the way they are (see CLUSTER_FACTS.md):
#  * --prefix is mandatory: jobs run as student3, whose ssh shell on other
#    nodes has no Open MPI on PATH ("orted: command not found" otherwise).
#  * Our own hostfile: this Open MPI has no PBS (tm) support.
#  * The job user (student3) can only write to world-writable folders, so
#    $RESULTS is mode 1733 (others may create files, not list or delete).
#  * hwloc can bind cores but not memory here; the warning is silenced.
#  * mpirun reads stdin, so it gets </dev/null (otherwise it would swallow
#    the rest of the plan file).
# ---------------------------------------------------------------------------

B=/home/student4/BT2024209/pmlmpi
O=/opt/apps/mpi/openmpi-2.1.1
OMB=$B/omb/install/libexec/osu-micro-benchmarks/mpi
RESULTS=$B/results
PATH=$O/bin:/usr/sbin:/sbin:/usr/bin:/bin:$PATH
LD_LIBRARY_PATH=$O/lib:$LD_LIBRARY_PATH
export PATH LD_LIBRARY_PATH

# Defaults; a job script may set these before sourcing this file.
: ${OMB_COLL_ARGS:="-f -m 1:1048576"}   # 21 sizes 1 B..1 MiB; -f adds min/max/iterations
: ${OMB_PT2PT_ARGS:="-m 1:4194304"}     # osu_latency / osu_bw sizes 1 B..4 MiB
: ${LAUNCH_TIMEOUT:=1800}               # seconds; a hung launch is killed, the job goes on
: ${INITFIX:=1}                         # 1 = preload cluster/initfix/libinitfix.so (see below)
: ${MAX_ATTEMPTS:=5}                    # retries, only for the openib start-up failure

MPIRUN_BASE="$O/bin/mpirun --prefix $O -x LD_LIBRARY_PATH \
 --mca plm_rsh_args -oBatchMode=yes \
 --mca hwloc_base_mem_bind_failure_action silent \
 --bind-to core"

# Open MPI 2.1.1's openib BTL fails to open mlx5_0 in about 1 of 25
# processes ("ibv_exp_query_device: invalid comp_mask", uninitialised
# comp_mask_2). libinitfix.so zero-fills malloc() during MPI_Init only;
# details in cluster/initfix/initfix.c. If a launch still dies with that
# error it is re-run (each attempt is logged; failed ones are dropped by
# the parser because their exit code is not 0).
INITFIX_LIB=$B/cluster/initfix/libinitfix.so
OPENIB_INIT_ERR='error obtaining device attributes|invalid comp_mask'

now() { date '+%Y-%m-%dT%H:%M:%S'; }

# Library algorithm numbers (ompi_info --param coll tuned --level 9, Open MPI 2.1.1)
alg_name() { # bench alg
    case "$1:$2" in
        *:0) echo default ;;
        *:-) echo - ;;
        allgather:1) echo linear ;;
        allgather:2) echo bruck ;;
        allgather:3) echo recursive_doubling ;;
        allgather:4) echo ring ;;
        allgather:5) echo neighbor ;;
        allgather:6) echo two_proc ;;
        alltoall:1)  echo linear ;;
        alltoall:2)  echo pairwise ;;
        alltoall:3)  echo modified_bruck ;;
        alltoall:4)  echo linear_sync ;;
        alltoall:5)  echo two_proc ;;
        *) echo unknown ;;
    esac
}

job_begin() {
    umask 022
    JOBNUM=${PBS_JOBID%%.*}
    [ -n "$JOBNUM" ] || JOBNUM=nojob
    TMPD=$(mktemp -d /tmp/pmlmpi.XXXXXX)
    awk '!seen[$0]++' "$PBS_NODEFILE" > "$TMPD/hosts"   # unique hosts, allocation order
    LOG=$RESULTS/${JOBNUM}_${JOBNAME:-job}.log
    if ! ( : >> "$LOG" ) 2>/dev/null; then
        echo "cannot write $LOG, logging to stdout only"
        LOG=$TMPD/job.log
        : > "$LOG"
    fi
    {
        echo "### JOB job=$JOBNUM name=${JOBNAME:-job} start=$(now) hosts=$(sed 's/\..*//' "$TMPD/hosts" | paste -sd+)"
        echo "### HW cpu=$(lscpu | awk -F: '/^Model name/{sub(/^ +/,"",$2); gsub(/ +/,"_",$2); print $2}') hca_rate=$(cat /sys/class/infiniband/mlx5_0/ports/1/rate 2>/dev/null | tr ' ' '_')"
        echo "### OMB coll_args=$OMB_COLL_ARGS pt2pt_args=$OMB_PT2PT_ARGS timeout=$LAUNCH_TIMEOUT initfix=$INITFIX max_attempts=$MAX_ATTEMPTS"
    } >> "$LOG"
    echo "log: $LOG"
}

# Hostfile with the first $1 hosts of the job (20 slots each).
hostfile_for() {
    hf=$TMPD/hf.$1
    if [ ! -s "$hf" ]; then
        [ "$1" -le "$(wc -l < "$TMPD/hosts")" ] || return 1
        head -n "$1" "$TMPD/hosts" | sed 's/$/ slots=20/' > "$hf"
    fi
    echo "$hf"
}

# One OMB launch. Arguments: tag, then the fields of one plan line.
launch() {
    l_tag=$1 l_tr=$2 l_bench=$3 l_alg=$4 l_nodes=$5 l_ppn=$6 l_rep=$7
    shift 7
    l_extra="$*"
    case $l_tr in
        ib)      l_tf="--mca pml ob1 --mca btl openib,vader,self" ;;
        ipoib)   l_tf="--mca pml ob1 --mca btl tcp,vader,self --mca btl_tcp_if_include ib0" ;;
        default) l_tf="" ;;
        *) echo "### SKIP unknown transport '$l_tr'" >> "$LOG"; return ;;
    esac
    case $l_bench in
        allgather|alltoall) l_exe=$OMB/collective/osu_$l_bench; l_args=$OMB_COLL_ARGS ;;
        latency|bw)         l_exe=$OMB/pt2pt/osu_$l_bench;      l_args=$OMB_PT2PT_ARGS ;;
        *) echo "### SKIP unknown bench '$l_bench'" >> "$LOG"; return ;;
    esac
    case $l_alg in
        0|-) l_cf="" ;;
        *)   l_cf="--mca coll_tuned_use_dynamic_rules 1 --mca coll_tuned_${l_bench}_algorithm $l_alg" ;;
    esac
    l_hf=$(hostfile_for "$l_nodes") || { echo "### SKIP nodes=$l_nodes but job has fewer hosts" >> "$LOG"; return; }
    l_np=$((l_nodes * l_ppn))
    l_hosts=$(sed 's/[. ].*//' "$l_hf" | paste -sd+)
    l_pre=""
    [ "$INITFIX" = 1 ] && l_pre="-x LD_PRELOAD=$INITFIX_LIB"
    l_att=1
    while :; do
        echo "### BEGIN ts=$(now) job=$JOBNUM tag=$l_tag hosts=$l_hosts transport=$l_tr bench=$l_bench alg_id=$l_alg alg_name=$(alg_name "$l_bench" "$l_alg") nodes=$l_nodes ppn=$l_ppn nprocs=$l_np repeat=$l_rep attempt=$l_att initfix=$INITFIX args=$l_args $l_extra" >> "$LOG"
        l_off=$(wc -c < "$LOG")
        l_t0=$(date +%s.%N)
        if [ -n "$DRYRUN" ]; then   # DRYRUN=1: only print the command (for testing on the master)
            echo $MPIRUN_BASE $l_pre --hostfile "$l_hf" -np $l_np --map-by ppr:$l_ppn:node $l_tf $l_cf $l_exe $l_args $l_extra >> "$LOG"
            l_rc=0
        else
            timeout -k 15 "$LAUNCH_TIMEOUT" $MPIRUN_BASE $l_pre --hostfile "$l_hf" -np $l_np \
                --map-by ppr:$l_ppn:node $l_tf $l_cf $l_exe $l_args $l_extra >> "$LOG" 2>&1 < /dev/null
            l_rc=$?
        fi
        l_t1=$(date +%s.%N)
        echo "### END rc=$l_rc secs=$(awk -v a="$l_t0" -v b="$l_t1" 'BEGIN{printf "%.2f", b-a}')" >> "$LOG"
        # Retry only the known openib start-up failure, nothing else.
        if [ "$l_rc" -ne 0 ] && [ "$l_att" -lt "$MAX_ATTEMPTS" ] \
           && tail -c +$((l_off + 1)) "$LOG" | grep -q -E "$OPENIB_INIT_ERR"; then
            echo "### RETRY reason=openib_init_failure" >> "$LOG"
            l_att=$((l_att + 1))
        else
            break
        fi
    done
}

# Run every line of a plan file, in file order.
run_plan() { # tag planfile
    p_tag=$1 p_plan=$2
    echo "### SECTION tag=$p_tag plan=$p_plan start=$(now) initfix=$INITFIX max_attempts=$MAX_ATTEMPTS" >> "$LOG"
    p_s0=$(date +%s)
    grep -v -E '^[[:space:]]*(#|$)' "$p_plan" | while read -r p_line; do
        launch "$p_tag" $p_line
    done
    echo "### SECTION_END tag=$p_tag secs=$(( $(date +%s) - p_s0 ))" >> "$LOG"
}

# Show where ranks land (sanity check for --map-by ppr / --bind-to core).
report_bindings() { # nodes ppn
    rb_hf=$(hostfile_for "$1") || return
    echo "### BINDINGS nodes=$1 ppn=$2" >> "$LOG"
    timeout 120 $MPIRUN_BASE --hostfile "$rb_hf" -np $(($1 * $2)) --map-by ppr:$2:node \
        --report-bindings true >> "$LOG" 2>&1 < /dev/null
    echo "### BINDINGS_END rc=$?" >> "$LOG"
}

job_end() {
    echo "### JOB_END end=$(now)" >> "$LOG"
    echo "===== full log: $LOG ====="
    cat "$LOG"
    rm -rf "$TMPD"
}
