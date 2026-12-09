#!/bin/sh
# Task A (overnight): READ-ONLY description of every pmi_proxy process on this
# host, to decide whether the stray processes are ours (prompt P15). It only
# reads /proc and ps; it never signals or changes anything.
h=$(hostname -s)
echo "### OWNER host=$h me_uid=$(id -u) me_user=$(id -un) loadavg=$(cat /proc/loadavg)"
for pid in $(pgrep -x pmi_proxy); do
    u=$(ps -o user= -p $pid | tr -d ' '); et=$(ps -o etimes= -p $pid | tr -d ' ')
    pp=$(ps -o ppid= -p $pid | tr -d ' '); pc=$(ps -o pcpu= -p $pid | tr -d ' ')
    st=$(ps -o lstart= -p $pid)
    cwd=$(readlink /proc/$pid/cwd 2>/dev/null || echo unreadable)
    exe=$(readlink /proc/$pid/exe 2>/dev/null || echo unreadable)
    echo "### OWNER host=$h pid=$pid ppid=$pp user=$u etimes=$et pcpu=$pc start=\"$st\" cwd=$cwd exe=$exe"
    echo "### OWNER host=$h pid=$pid cmd=$(tr '\0' ' ' < /proc/$pid/cmdline 2>/dev/null | cut -c1-500)"
    echo "### OWNER host=$h pid=$pid env=$(tr '\0' '\n' < /proc/$pid/environ 2>/dev/null | grep -E '^(PBS_JOBID|PBS_JOBNAME|PBS_O_WORKDIR|PBS_O_LOGNAME|PBS_NODEFILE|PWD|USER|LOGNAME|HOME|OLDPWD)=' | tr '\n' ' ')"
    for c in $(pgrep -P $pid); do
        echo "### OWNER host=$h pid=$pid child=$c $(ps -o user=,etimes=,pcpu=,comm= -p $c) cwd=$(readlink /proc/$c/cwd 2>/dev/null) cmd=$(tr '\0' ' ' < /proc/$c/cmdline 2>/dev/null | cut -c1-300)"
    done
done
echo "### OWNER_END host=$h n=$(pgrep -x pmi_proxy | wc -l)"
