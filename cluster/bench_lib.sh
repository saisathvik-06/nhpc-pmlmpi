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
# Phase 3 sweep jobs (written by cluster/make_sweep.py) use run_sweep
# instead of run_plan: same launches, plus resume after a crash and one
# CSV per transport (see "Phase 3: resumable sweep" further down).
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
#              NAME (starts with a letter) = rules table (final-day task A):
#                          --mca coll_tuned_use_dynamic_rules 1
#                          --mca coll_tuned_dynamic_rules_filename
#                                $RULES_DIR/NAME/<transport>_n<nodes>_p<ppn>.rules
#                          (files written by analysis/make_rules.py; format and
#                          matching in data/ompi_dynamic_rules.txt). A missing
#                          file makes the launch a SKIP, never a silent default.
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

: ${B:=/home/student4/BT2024209/pmlmpi}   # overridable only for testing off the cluster
O=/opt/apps/mpi/openmpi-2.1.1
OMB=$B/omb/install/libexec/osu-micro-benchmarks/mpi
: ${RESULTS:=$B/results}
PATH=$O/bin:/usr/sbin:/sbin:/usr/bin:/bin:$PATH
LD_LIBRARY_PATH=$O/lib:$LD_LIBRARY_PATH
export PATH LD_LIBRARY_PATH

# Defaults; a job script may set these before sourcing this file.
: ${OMB_COLL_ARGS:="-f -m 1:1048576"}   # 21 sizes 1 B..1 MiB; -f adds min/max/iterations
: ${OMB_PT2PT_ARGS:="-m 1:4194304"}     # osu_latency / osu_bw sizes 1 B..4 MiB
: ${LAUNCH_TIMEOUT:=1800}               # seconds; a hung launch is killed, the job goes on
: ${INITFIX:=1}                         # 1 = preload cluster/initfix/libinitfix.so (see below)
: ${MAX_ATTEMPTS:=5}                    # retries, only for the openib start-up failure
: ${RULES_DIR:=$B/cluster/rules}        # rules tables, one folder per table (task A)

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
        *:[A-Za-z]*) echo "rules_$2" ;;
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
    host_diag
}

# Load and busiest processes on every host of the job (task A, 2026-12-10: the
# first validation job found 2x16 launches 10-50x slower than in Phase 3 while
# 2x8 matched, i.e. something else busy on the nodes). One line per host
# for uptime, then the 8 busiest processes. Non-MPI, so no BTL flags needed.
host_diag() {
    hd_n=$(wc -l < "$TMPD/hosts" | tr -d ' ')
    hd_hf=$TMPD/hf.diag
    sed 's/$/ slots=20/' "$TMPD/hosts" > "$hd_hf"
    echo "### HOSTDIAG_BEGIN ts=$(now) hosts=$hd_n" >> "$LOG"
    if [ -z "$DRYRUN" ]; then
        timeout -k 5 60 $O/bin/mpirun --prefix $O -x LD_LIBRARY_PATH --mca plm_rsh_args -oBatchMode=yes             --mca hwloc_base_mem_bind_failure_action silent --bind-to none             --hostfile "$hd_hf" -np "$hd_n" --map-by ppr:1:node /bin/sh -c             'h=$(hostname -s); echo "### HOSTDIAG host=$h $(uptime | sed "s/.*load/load/")"; ps -eo user:12,pid,pcpu,psr,etime,comm --sort=-pcpu | head -9 | sed "s/^/### HOSTDIAG host=$h ps: /"'             >> "$LOG" 2>&1 < /dev/null
        echo "### HOSTDIAG_END rc=$?" >> "$LOG"
    else
        echo "### HOSTDIAG_END rc=dryrun" >> "$LOG"
    fi
}

# Hostfile with the first $1 hosts of the job (20 slots each). A job may
# instead name the hosts for n-node launches with HOSTS_FOR_<n>="a b ..."
# (used by the catch-up job, so its 1- and 2-node launches land on the same
# hosts as the original S1/S2/S4 jobs).
hostfile_for() {
    hf=$TMPD/hf.$1
    if [ ! -s "$hf" ]; then
        eval "hf_pick=\${HOSTS_FOR_$1:-}"
        if [ -n "$hf_pick" ]; then
            : > "$hf.tmp"
            for hf_h in $hf_pick; do
                grep -q "^$hf_h" "$TMPD/hosts" || { rm -f "$hf.tmp"; return 1; }   # must be a job host
                echo "$hf_h slots=20" >> "$hf.tmp"
            done
            mv "$hf.tmp" "$hf"
        else
            [ "$1" -le "$(wc -l < "$TMPD/hosts")" ] || return 1
            head -n "$1" "$TMPD/hosts" | sed 's/$/ slots=20/' > "$hf"
        fi
    fi
    echo "$hf"
}

# BTL flags of a transport (empty for "default"); fails for an unknown name.
transport_flags() {
    case $1 in
        ib)      echo "--mca pml ob1 --mca btl openib,vader,self" ;;
        ipoib)   echo "--mca pml ob1 --mca btl tcp,vader,self --mca btl_tcp_if_include ib0" ;;
        default) echo "" ;;
        *) return 1 ;;
    esac
}

# One OMB launch. Arguments: tag, then the fields of one plan line.
# Leaves behind, for run_sweep: l_rc (exit code, or "skip"), l_off (log
# offset where the last attempt's output starts), l_ts, l_secs, l_att,
# l_hosts, l_np.
launch() {
    l_tag=$1 l_tr=$2 l_bench=$3 l_alg=$4 l_nodes=$5 l_ppn=$6 l_rep=$7
    shift 7
    l_extra="$*"
    l_rc=skip l_secs= l_att=0 l_hosts= l_np=
    l_tf=$(transport_flags "$l_tr") || { echo "### SKIP unknown transport '$l_tr'" >> "$LOG"; return; }
    case $l_bench in
        allgather|alltoall) l_exe=$OMB/collective/osu_$l_bench; l_args=$OMB_COLL_ARGS ;;
        latency|bw)         l_exe=$OMB/pt2pt/osu_$l_bench;      l_args=$OMB_PT2PT_ARGS ;;
        *) echo "### SKIP unknown bench '$l_bench'" >> "$LOG"; return ;;
    esac
    case $l_alg in
        0|-) l_cf="" ;;
        [A-Za-z]*)
             l_rf=$RULES_DIR/$l_alg/${l_tr}_n${l_nodes}_p${l_ppn}.rules
             [ -s "$l_rf" ] || { echo "### SKIP rules file $l_rf missing" >> "$LOG"; return; }
             l_cf="--mca coll_tuned_use_dynamic_rules 1 --mca coll_tuned_dynamic_rules_filename $l_rf" ;;
        *)   l_cf="--mca coll_tuned_use_dynamic_rules 1 --mca coll_tuned_${l_bench}_algorithm $l_alg" ;;
    esac
    l_hf=$(hostfile_for "$l_nodes") || { echo "### SKIP nodes=$l_nodes but job has fewer hosts" >> "$LOG"; return; }
    l_np=$((l_nodes * l_ppn))
    l_hosts=$(sed 's/[. ].*//' "$l_hf" | paste -sd+)
    l_pre=""
    [ "$INITFIX" = 1 ] && l_pre="-x LD_PRELOAD=$INITFIX_LIB"
    l_att=1
    while :; do
        l_ts=$(now)
        echo "### BEGIN ts=$l_ts job=$JOBNUM tag=$l_tag hosts=$l_hosts transport=$l_tr bench=$l_bench alg_id=$l_alg alg_name=$(alg_name "$l_bench" "$l_alg") nodes=$l_nodes ppn=$l_ppn nprocs=$l_np repeat=$l_rep attempt=$l_att initfix=$INITFIX args=$l_args $l_extra" >> "$LOG"
        l_off=$(wc -c < "$LOG")
        l_t0=$(date +%s.%N)
        if [ -n "$DRYRUN" ]; then   # DRYRUN=1: only print the command (for testing on the master)
            echo $MPIRUN_BASE $l_pre --hostfile "$l_hf" -np $l_np --map-by ppr:$l_ppn:node $l_tf $l_cf $l_exe $l_args $l_extra >> "$LOG"
            if [ "$DRYRUN" = rows ]; then   # DRYRUN=rows: also fake 21 OMB result lines
                awk 'BEGIN{for (s = 1; s <= 1048576; s *= 2) printf "%-10d %18.2f %17.2f %17.2f %12d\n", s, 1.5, 1.0, 2.0, 1000}' >> "$LOG"
            fi
            l_rc=0
        else
            timeout -k 15 "$LAUNCH_TIMEOUT" $MPIRUN_BASE $l_pre --hostfile "$l_hf" -np $l_np \
                --map-by ppr:$l_ppn:node $l_tf $l_cf $l_exe $l_args $l_extra >> "$LOG" 2>&1 < /dev/null
            l_rc=$?
        fi
        l_t1=$(date +%s.%N)
        l_secs=$(awk -v a="$l_t0" -v b="$l_t1" 'BEGIN{printf "%.2f", b-a}')
        echo "### END rc=$l_rc secs=$l_secs" >> "$LOG"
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

# ---------------------------------------------------------------------------
# Phase 3: resumable sweep.
#
#     run_sweep <tag> <planfile>
#
# Runs a plan like run_plan, with three additions:
#  * Resume. Every launch has a key transport:bench:alg:nodes:ppn:repeat.
#    A key that is already "ok" in the ledger, or has failed MAX_FAILS times
#    over all jobs, is skipped. So a job that crashed or ran out of walltime
#    is simply submitted again and carries on where it stopped.
#  * One CSV per transport. After a launch that exited 0 with EXPECT_ROWS
#    data rows, those rows (CLAUDE.md 7.5 schema, hosts included) are
#    appended to $RESULTS/<SWEEP_PREFIX>_<transport>.csv.
#  * Ledger. Every finished launch, ok or not, gets one line in
#    $RESULTS/<SWEEP_PREFIX>_<transport>_ledger.csv:
#        key,status,rows,rc,secs,attempts,job_id,hosts,timestamp
#    status: ok | failed (rc != 0) | timeout | short (rc 0, wrong row count)
# Rows are appended only after the launch has finished, so a launch cut off
# by a crash leaves nothing in the CSV and no ledger line; it simply runs
# again next time. Jobs running at the same time append under a lock.
# The raw OMB output stays in the job log as before (parse_omb.py can
# rebuild every row from it, which analysis/check_sweep.py uses as a cross-check).
: ${SWEEP_PREFIX:=sweep}   # file prefix; tests use another one
: ${EXPECT_ROWS:=21}       # rows of a complete launch: 21 sizes, 1 B..1 MiB
: ${MAX_FAILS:=2}          # a key that failed this often is not tried again

SWEEP_CSV_HEADER=timestamp,job_id,hosts,transport,collective,algorithm_id,algorithm_name,nodes,ppn,nprocs,msg_bytes,avg_us,min_us,max_us,iters,repeat_id
SWEEP_LEDGER_HEADER=key,status,rows,rc,secs,attempts,job_id,hosts,timestamp

sweep_csv()    { echo "$RESULTS/${SWEEP_PREFIX}_$1.csv"; }
sweep_ledger() { echo "$RESULTS/${SWEEP_PREFIX}_$1_ledger.csv"; }

# mkdir is atomic on NFS, so a directory serves as the lock. It is held for
# milliseconds; if it can't be had for about 60 s, its holder died while
# holding it, and the lock is broken (and the event logged).
lock_take() {
    lk_d=$RESULTS/.lock_${SWEEP_PREFIX}_$1 lk_n=0
    until mkdir "$lk_d" 2>/dev/null; do
        lk_n=$((lk_n + 1))
        if [ "$lk_n" -ge 300 ]; then
            echo "### LOCK_BROKEN $lk_d" >> "$LOG"
            rmdir "$lk_d" 2>/dev/null
            lk_n=0
        fi
        sleep 0.2
    done
}
lock_drop() { rmdir "$RESULTS/.lock_${SWEEP_PREFIX}_$1" 2>/dev/null; }

# True if the key needs no (further) run: already ok, or failed MAX_FAILS times.
key_done() { # transport key
    kd_l=$(sweep_ledger "$1")
    [ -f "$kd_l" ] || return 1
    awk -F, -v k="$2" -v mf="$MAX_FAILS" '$1 == k { if ($2 == "ok") ok = 1; else f++ }
        END { exit !(ok || f >= mf) }' "$kd_l"
}

# After launch(): pull the data rows of its last attempt out of the log,
# append them to the transport's CSV if the launch is complete, and write
# its ledger line. Sets sr_st (status).
sweep_record() { # key
    sr_rows=$TMPD/rows
    tail -c +$((l_off + 1)) "$LOG" | awk \
        -v pre="$l_ts,$JOBNUM,$l_hosts,$l_tr,$l_bench,$l_alg,$(alg_name "$l_bench" "$l_alg"),$l_nodes,$l_ppn,$l_np" \
        -v rep="$l_rep" '
        /^### END/ { exit }
        NF >= 5 && $1 ~ /^[0-9]+$/ && $2 ~ /^[0-9.]+$/ && $3 ~ /^[0-9.]+$/ && $4 ~ /^[0-9.]+$/ && $5 ~ /^[0-9]+$/ {
            print pre "," $1 "," $2 "," $3 "," $4 "," $5 "," rep }' > "$sr_rows"
    sr_n=$(wc -l < "$sr_rows" | tr -d ' ')
    case $l_rc in
        0) if [ "$sr_n" -eq "$EXPECT_ROWS" ]; then sr_st=ok; else sr_st=short; fi ;;
        124|137) sr_st=timeout ;;
        *) sr_st=failed ;;
    esac
    sr_c=$(sweep_csv "$l_tr") sr_l=$(sweep_ledger "$l_tr")
    lock_take "$l_tr"
    [ -s "$sr_c" ] || echo "$SWEEP_CSV_HEADER" > "$sr_c"
    [ -s "$sr_l" ] || echo "$SWEEP_LEDGER_HEADER" > "$sr_l"
    if [ "$sr_st" = ok ]; then cat "$sr_rows" >> "$sr_c"; fi
    echo "$1,$sr_st,$sr_n,$l_rc,$l_secs,$l_att,$JOBNUM,$l_hosts,$l_ts" >> "$sr_l"
    lock_drop "$l_tr"
    echo "### RECORD key=$1 status=$sr_st rows=$sr_n" >> "$LOG"
}

run_sweep() { # tag planfile
    rs_tag=$1 rs_plan=$2
    rs_p=$TMPD/plan.$rs_tag
    grep -v -E '^[[:space:]]*(#|$)' "$rs_plan" > "$rs_p"
    rs_total=$(wc -l < "$rs_p" | tr -d ' ') rs_skip=0 rs_ran=0 rs_ok=0
    echo "### SWEEP tag=$rs_tag plan=$rs_plan launches=$rs_total prefix=$SWEEP_PREFIX start=$(now) initfix=$INITFIX max_attempts=$MAX_ATTEMPTS max_fails=$MAX_FAILS expect_rows=$EXPECT_ROWS" >> "$LOG"
    rs_s0=$(date +%s)
    # Read from a file, not a pipe, so the counters survive the loop.
    while read -r rs_tr rs_bench rs_alg rs_nodes rs_ppn rs_rep rs_extra; do
        rs_key=$rs_tr:$rs_bench:$rs_alg:$rs_nodes:$rs_ppn:$rs_rep
        if key_done "$rs_tr" "$rs_key"; then
            rs_skip=$((rs_skip + 1))
            continue
        fi
        launch "$rs_tag" $rs_tr $rs_bench $rs_alg $rs_nodes $rs_ppn $rs_rep $rs_extra
        [ "$l_rc" = skip ] && continue
        sweep_record "$rs_key"
        rs_ran=$((rs_ran + 1))
        [ "$sr_st" = ok ] && rs_ok=$((rs_ok + 1))
    done < "$rs_p"
    echo "### SWEEP_END tag=$rs_tag launches=$rs_total skipped_done=$rs_skip ran=$rs_ran ok=$rs_ok not_ok=$((rs_ran - rs_ok)) secs=$(( $(date +%s) - rs_s0 ))" >> "$LOG"
}

# Hardware features of every host of the job (cluster/features/
# extract_features.sh), once per transport given. mpirun starts one copy per
# host with that transport's flags, which reach the script as OMPI_MCA_*
# variables (the script records them). Processes are not bound, so the
# STREAM-style run inside can use every core. Output: "### FEAT host=..
# transport=.. name=value" lines in the log; analysis/build_features.py
# turns them into data/features.json.
features_all_hosts() { # transport...
    f_n=$(wc -l < "$TMPD/hosts" | tr -d ' ')
    f_hf=$(hostfile_for "$f_n")
    for f_tr in "$@"; do
        f_tf=$(transport_flags "$f_tr") || continue
        echo "### FEATURES_BEGIN ts=$(now) transport=$f_tr hosts=$(sed 's/[. ].*//' "$f_hf" | paste -sd+)" >> "$LOG"
        f_cmd="$O/bin/mpirun --prefix $O -x LD_LIBRARY_PATH --mca plm_rsh_args -oBatchMode=yes \
 --mca hwloc_base_mem_bind_failure_action silent --bind-to none \
 --hostfile $f_hf -np $f_n --map-by ppr:1:node $f_tf \
 /bin/sh $B/cluster/features/extract_features.sh $f_tr"
        if [ -n "$DRYRUN" ]; then
            echo $f_cmd >> "$LOG"; f_rc=0
        else
            timeout -k 15 600 $f_cmd >> "$LOG" 2>&1 < /dev/null; f_rc=$?
        fi
        echo "### FEATURES_END rc=$f_rc" >> "$LOG"
    done
}

# clean_gate: task A (prompt P15) allows 4x16 runs only on clean hosts. Before
# any launch, check every host of the job, read-only: count pmi_proxy processes
# and processes that have averaged >= 50% CPU for >= 10 min (strays; our own job
# is seconds old). Optional GATE_DEADLINE (epoch seconds, compute-node clock):
# the gate also fails if the job starts after it. Sets GATE_OK=1 only if every
# host reports pmi_proxy=0 busy_procs=0. Never signals anything.
# (An earlier opt-in strays_signal SIGSTOP/SIGCONT helper was removed unused:
# job 35608 showed the strays on compute01/02/03 are not ours, see STATUS.)
clean_gate() {
    cg_n=$(wc -l < "$TMPD/hosts" | tr -d ' ')
    cg_hf=$TMPD/hf.diag
    [ -s "$cg_hf" ] || sed 's/$/ slots=20/' "$TMPD/hosts" > "$cg_hf"
    cg_out=$TMPD/gate.out
    echo "### GATE_BEGIN ts=$(now) hosts=$cg_n deadline=${GATE_DEADLINE:-none} now_epoch=$(date +%s)" >> "$LOG"
    if [ -n "$DRYRUN" ]; then GATE_OK=1; echo "### GATE_RESULT ok=1 dryrun" >> "$LOG"; return; fi
    timeout -k 5 60 $O/bin/mpirun --prefix $O -x LD_LIBRARY_PATH --mca plm_rsh_args -oBatchMode=yes \
        --mca hwloc_base_mem_bind_failure_action silent --bind-to none \
        --hostfile "$cg_hf" -np "$cg_n" --map-by ppr:1:node /bin/sh -c \
        'h=$(hostname -s); np=$(pgrep -x pmi_proxy | wc -l); nb=$(ps -e -o pcpu= -o etimes= | awk "\$1>=50 && \$2>=600" | wc -l); la=$(cat /proc/loadavg); echo "### GATE host=$h pmi_proxy=$np busy_procs=$nb loadavg=$la"' \
        > "$cg_out" 2>&1 < /dev/null
    cg_rc=$?
    cat "$cg_out" >> "$LOG"
    GATE_OK=0
    if [ $cg_rc -eq 0 ] && [ "$(grep -c '^### GATE host=' "$cg_out")" -eq "$cg_n" ] \
        && ! grep '^### GATE host=' "$cg_out" | grep -qv 'pmi_proxy=0 busy_procs=0 '; then
        GATE_OK=1
    fi
    if [ -n "$GATE_DEADLINE" ] && [ "$(date +%s)" -gt "$GATE_DEADLINE" ]; then
        GATE_OK=0; echo "### GATE past deadline" >> "$LOG"
    fi
    echo "### GATE_RESULT ok=$GATE_OK rc=$cg_rc" >> "$LOG"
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
