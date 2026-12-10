#!/bin/sh
# demo_remote.sh: the cluster side of demo/run_demo.ps1 (final-day task D,
# live demo for the video). Runs on the master (login node) over ssh and
# only reads PBS state, writes the small demo job file and submits it.
# It never runs a benchmark itself: the benchmark runs inside the PBS job.
#
#   sh demo_remote.sh nodes              one line per compute node: host state ncpus_assigned
#   sh demo_remote.sh submit HOSTA HOSTB write cluster/jobs/demo.pbs for these 2 hosts and qsub it
#   sh demo_remote.sh status JOBNUM      one line: state=.. launches=../6 gate=.. end=0|1
#   sh demo_remote.sh cancel JOBNUM      qdel our own demo job (used only if it never started)
#
# Why a helper script instead of inline ssh commands: Windows PowerShell 5.1
# strips embedded double quotes from arguments to native programs, so
# run_demo.ps1 passes only plain words to ssh.

B=/home/student4/BT2024209/pmlmpi
R=$B/results
PLAN=$B/cluster/plans/demo_ib_n2_p8.txt
NLAUNCH=$(grep -c -v -E '^[[:space:]]*(#|$)' "$PLAN")

case $1 in
nodes)
    /opt/pbs/bin/pbsnodes -a | awk '/^compute/ { h = $1 }
        /^ *state = / { s = $3 }
        /resources_assigned.ncpus/ { print h, s, $3 }'
    ;;
submit)
    case "$2:$3" in
        compute0[0-6]:compute0[0-6]) ;;
        *) echo "ERROR need two hosts compute00..compute06"; exit 2 ;;
    esac
    [ "$2" != "$3" ] || { echo "ERROR the two hosts must differ"; exit 2; }
    sed -e "s/@HOSTA@/$2/g" -e "s/@HOSTB@/$3/g" "$B/cluster/demo/demo.pbs.in" > "$B/cluster/jobs/demo.pbs"
    cd "$B/cluster/jobs" && qsub demo.pbs 2>&1
    ;;
status)
    st=$(/opt/pbs/bin/qstat -f "$2" 2>/dev/null | awk '/job_state/ { print $3 }')
    [ -n "$st" ] || st=gone
    log=$R/${2}_demo.log
    n=0 gate=- end=0
    if [ -f "$log" ]; then
        n=$(grep -c '^### END ' "$log")
        gate=$(sed -n 's/^### GATE_RESULT ok=\([01]\).*/\1/p' "$log" | tail -1)
        [ -n "$gate" ] || gate=-
        grep -q '^### JOB_END' "$log" && end=1
    fi
    echo "state=$st launches=$n total=$NLAUNCH gate=$gate end=$end"
    ;;
cancel)
    qdel "$2" 2>&1
    ;;
*)
    echo "usage: sh demo_remote.sh nodes | submit HOSTA HOSTB | status JOBNUM | cancel JOBNUM"
    exit 2
    ;;
esac
