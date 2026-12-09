#!/bin/sh
# Task A (overnight): tiny read-only status query run on the master by the laptop
# watcher. Usage: sh nodecheck.sh WATCH_JOB "OUR_JOB_IDS..."
# Prints: HHMM / timestamp / INQ|GONE for WATCH_JOB / node states / our job states.
date +%H%M; date '+%F %T'
qstat "$1" >/dev/null 2>&1 && echo INQ || echo GONE
for n in compute00 compute04 compute05 compute06; do
    pbsnodes $n | awk -v n=$n -F' = ' '/ state = /{s=$2} / jobs = /{j=$2}
        END{gsub(/\/[0-9]+/,"",j); gsub(/\.master\.local/,"",j); k=split(j,a,", "); o="";
            for(i=1;i<=k;i++) if(!(a[i] in u)){u[a[i]]=1; o=o (o?"+":"") a[i]}
            printf "%s:%s[%s] ", n, s, o}'
done; echo
qstat $2 2>/dev/null | awk 'NR>2{printf "%s:%s ", $1, $5}'; echo
