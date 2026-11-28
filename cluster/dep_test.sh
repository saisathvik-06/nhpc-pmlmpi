#!/bin/sh
# dep_test.sh: does PBS job dependency work through this site's qsub wrapper?
# The wrapper takes no command-line options (only the script path), but it
# copies every "#PBS" line of the script into the job it submits, so the
# dependency is written into the file. Three 1-core jobs on compute05:
#   A sleeps 45 s; B depends afterany:A; C depends afterany:A:B (two parents).
# Pass: B and C sit in state H while A runs, and their start times come
# after A's end time (and C's after B's). Run on the master:
#   sh ~/BT2024209/pmlmpi/cluster/dep_test.sh
D=$HOME/BT2024209/pmlmpi/cluster/jobs/deptest
mkdir -p "$D"; cd "$D" || exit 1
hdr='#PBS -l select=1:ncpus=1:host=compute05
#PBS -l walltime=00:05:00'
printf '#!/bin/sh\n%s\necho "A start $(date +%%s) $(hostname -s)"; sleep 45; echo "A end $(date +%%s)"\n' "$hdr" > a.pbs
A=$(qsub a.pbs 2>/dev/null)
printf '#!/bin/sh\n%s\n#PBS -W depend=afterany:%s\necho "B start $(date +%%s) $(hostname -s)"; sleep 5; echo "B end $(date +%%s)"\n' "$hdr" "$A" > b.pbs
B=$(qsub b.pbs 2>/dev/null)
printf '#!/bin/sh\n%s\n#PBS -W depend=afterany:%s:%s\necho "C start $(date +%%s) $(hostname -s)"\n' "$hdr" "$A" "$B" > c.pbs
C=$(qsub c.pbs 2>/dev/null)
echo "A=$A B=$B C=$C"
sleep 3
/opt/pbs/bin/qstat -a | grep -E "^(${A%%.*}|${B%%.*}|${C%%.*})\."
