#!/bin/sh
# extract_features.sh: PML-MPI's 11 hardware features of this node.
#
# PML-MPI (Han et al., IPDPSW 2024) describes each cluster by 11 hardware
# features read with built-in Linux commands: CPU max clock, L3 cache,
# memory bandwidth, cores, threads, sockets, NUMA nodes, PCIe lanes, PCIe
# version, HCA link speed and HCA link width. This script reads the same 11
# on one node, using only what a normal user can run inside a PBS job here
# (no root, no numactl, no python3; see CLUSTER_FACTS.md 5b).
#
# Usage: extract_features.sh <transport label>
#   Normally started by features_all_hosts in cluster/bench_lib.sh, one copy
#   per host, by an mpirun that carries the transport's BTL flags. Those
#   flags reach this script as OMPI_MCA_* variables, which are recorded too:
#   that shows which transport configuration the features were read under.
#
# Output: one line per item,
#   ### FEAT host=<host> transport=<label> <name>=<value>
# (spaces in values become "_"). A value "not_measured" comes with a
# <name>_reason line. analysis/build_features.py collects these lines from
# the job logs into data/features.json.

PATH=/usr/sbin:/sbin:/usr/bin:/bin:$PATH
export PATH
TR=${1:-none}
H=$(hostname -s)
D=$(cd "$(dirname "$0")" && pwd)

emit() { echo "### FEAT host=$H transport=$TR $1=$(echo "$2" | sed 's/^[[:space:]]*//; s/[[:space:]]*$//; s/[[:space:]][[:space:]]*/_/g')"; }
lsc() { lscpu | awk -F: -v k="$1" '$1 == k { sub(/^[ \t]+/, "", $2); print $2; exit }'; }

# --- CPU, caches, NUMA (lscpu) ------------------------------------------
sockets=$(lsc "Socket(s)")
cps=$(lsc "Core(s) per socket")
cores=$((sockets * cps))
emit cpu_model "$(lsc 'Model name')"
emit cpu_max_mhz "$(lsc 'CPU max MHz')"            # feature 1: CPU max clock
emit l3_cache "$(lsc 'L3 cache')"                  # feature 2: L3 (per socket, as lscpu prints it)
emit cores "$cores"                                # feature 4
emit threads "$(lsc 'CPU(s)')"                     # feature 5: logical CPUs
emit sockets "$sockets"                            # feature 6
emit numa_nodes "$(lsc 'NUMA node(s)')"            # feature 7
emit threads_per_core "$(lsc 'Thread(s) per core')"  # PML-MPI excludes this one; recorded only
emit mem_total_kb "$(awk '/^MemTotal/ { print $2 }' /proc/meminfo)"
emit kernel "$(uname -r)"

# --- feature 3: memory bandwidth, STREAM-style run on every physical core --
# One OpenMP thread per physical core, each pinned to the first logical CPU
# of its core (so HT nodes use no sibling threads). The binary runs
# STREAM_RUNS times (each a fresh process, so fresh page placement); the
# feature is the median triad, and every run's value is recorded too,
# because the first test (job 32973) varied by up to 16% on one node.
: ${STREAM_RUNS:=3}
cpus=$(lscpu -p=CPU,CORE 2>/dev/null | grep -v '^#' | awk -F, '!seen[$2]++ { print $1 }' | paste -sd' ')
sget() { echo "$1" | tr ' ' '\n' | awk -F= -v k="$2" '$1 == k { print $2 }'; }
if [ -x "$D/stream_lite" ]; then
    triads="" bad=""
    i=0
    while [ $i -lt "$STREAM_RUNS" ]; do
        out=$(OMP_NUM_THREADS=$cores GOMP_CPU_AFFINITY="$cpus" "$D/stream_lite" 2>&1)
        if [ -n "$(sget "$out" triad_mbs)" ] && [ "$(sget "$out" check)" = ok ]; then
            triads="$triads $(sget "$out" triad_mbs)"
            last=$out
        else
            bad=$out
        fi
        i=$((i + 1))
    done
    if [ -n "$triads" ]; then
        emit mem_bw_triad_mbs "$(echo $triads | tr ' ' '\n' | sort -n | awk '{ v[NR] = $1 } END { print (NR % 2) ? v[(NR + 1) / 2] : (v[NR / 2] + v[NR / 2 + 1]) / 2 }')"
        emit stream_triad_runs_mbs "$(echo $triads | tr ' ' ',')"
        for k in copy_mbs scale_mbs add_mbs threads n ntimes; do
            emit "stream_last_$k" "$(sget "$last" $k)"
        done
        [ -n "$bad" ] && emit stream_failed_run "$(echo "$bad" | head -c 200)"
    else
        emit mem_bw_triad_mbs not_measured
        emit mem_bw_triad_mbs_reason "stream_lite failed: $(echo "$bad" | head -c 200)"
    fi
else
    emit mem_bw_triad_mbs not_measured
    emit mem_bw_triad_mbs_reason "no stream_lite binary in $D"
fi

# --- HCA: features 10 and 11 -------------------------------------------
hca=$(ls /sys/class/infiniband 2>/dev/null | head -n 1)
if [ -n "$hca" ]; then
    emit hca "$hca"
    emit hca_rate "$(cat /sys/class/infiniband/$hca/ports/1/rate 2>/dev/null)"   # e.g. 40 Gb/sec (4X QDR)
    dv=$(ibv_devinfo -v -d "$hca" 2>/dev/null)
    emit hca_link_speed "$(echo "$dv" | awk -F: '/active_speed/ { print $2; exit }')"   # feature 10, per lane
    emit hca_link_width "$(echo "$dv" | awk -F: '/active_width/ { print $2; exit }')"   # feature 11
    emit hca_board_id "$(echo "$dv" | awk -F: '/board_id/ { print $2; exit }')"
    emit hca_fw "$(echo "$dv" | awk -F: '/fw_ver/ { print $2; exit }')"
    emit hca_active_mtu "$(echo "$dv" | awk -F: '/active_mtu/ { print $2; exit }')"
else
    emit hca not_found
fi

# --- features 8 and 9: PCIe lanes and version of the HCA's slot ----------
# sysfs first (current_link_* is missing on this 3.10 kernel), then lspci,
# which needs root for the link registers here ("<access denied>").
pci=""
[ -n "$hca" ] && pci=$(readlink -f "/sys/class/infiniband/$hca/device" 2>/dev/null)
lanes="" gts=""
if [ -n "$pci" ]; then
    emit hca_pci_addr "$(basename "$pci")"
    [ -r "$pci/current_link_width" ] && lanes=$(cat "$pci/current_link_width")
    [ -r "$pci/current_link_speed" ] && gts=$(cat "$pci/current_link_speed" | awk '{ print $1 }')
    if [ -z "$lanes" ] || [ -z "$gts" ]; then
        lnk=$(lspci -vv -s "$(basename "$pci")" 2>&1 | grep -E 'LnkSta:|access denied' | head -n 1)
        case $lnk in
            *LnkSta:*)
                gts=$(echo "$lnk" | sed -n 's/.*Speed \([0-9.]*\)GT\/s.*/\1/p')
                lanes=$(echo "$lnk" | sed -n 's/.*Width x\([0-9]*\).*/\1/p') ;;
        esac
    fi
fi
if [ -n "$lanes" ] && [ -n "$gts" ]; then
    emit pcie_lanes "$lanes"
    case $gts in 2.5) g=1 ;; 5|5.0) g=2 ;; 8|8.0) g=3 ;; 16|16.0) g=4 ;; *) g="unknown_${gts}GT/s" ;; esac
    emit pcie_version "$g"
    emit pcie_gts "$gts"
else
    emit pcie_lanes not_measured
    emit pcie_lanes_reason "no current_link_width in sysfs; lspci link registers need root (${lnk:-no lspci output})"
    emit pcie_version not_measured
    emit pcie_version_reason "no current_link_speed in sysfs; lspci link registers need root"
fi

# --- the transport this copy ran under (not a PML-MPI feature) -----------
emit mca_pml "${OMPI_MCA_pml:-unset}"
emit mca_btl "${OMPI_MCA_btl:-unset}"
emit mca_btl_tcp_if_include "${OMPI_MCA_btl_tcp_if_include:-unset}"
emit ib0_mode "$(cat /sys/class/net/ib0/mode 2>/dev/null || echo none)"
emit ib0_mtu "$(cat /sys/class/net/ib0/mtu 2>/dev/null || echo none)"
emit ib0_ipv4 "$(ip -o -4 addr show ib0 2>/dev/null | awk '{ print $4; exit }')"
emit done 1
