# run_demo.ps1: live demo for the video (final-day task D).
#
# From VS Code's PowerShell terminal, in the project folder:
#     .\demo\run_demo.ps1
#
# What it does:
#   1. Asks PBS (over `ssh nhpc`) which compute nodes are free and picks two of
#      compute04/05/06 (compute04 + compute05 first). compute01/02/03 are left
#      out: other users' stray pmi_proxy processes were still there on
#      2026-12-10 (job 36000's clean check), so the job would refuse to run.
#   2. Submits a short PBS job (2 nodes, walltime 2 min, place=excl) that runs
#      IB MPI_Alltoall on 2 nodes x 8 processes per node, sizes 1 B..8 KiB,
#      3 times with Open MPI's default and 3 times with our tuned rules file
#      (cluster/rules/oof/ib_n2_p8.rules), interleaved. The job first checks
#      both nodes are clean (no stray processes) and benchmarks only if so.
#   3. Waits for the job, copies its log to demo\out\ and prints the
#      side-by-side table with the speedup (demo\demo_table.py).
# If the nodes are busy or not clean, it says so: then run the fallback
#     py demo\show_saved.py
#
# Options: -Hosts compute05,compute06  (force a node pair; any free compute00-06)
#          -QueueWaitSec 20            (cancel our job if PBS keeps it queued this long)
#          -TimeoutSec 240             (give up waiting after this long)
# Cluster side: cluster/demo/demo_remote.sh, cluster/demo/demo.pbs.in,
# cluster/plans/demo_ib_n2_p8.txt. This file is plain ASCII on purpose
# (Windows PowerShell 5.1 reads scripts without a BOM as ANSI).

param(
    [string[]]$Hosts = @(),
    [int]$QueueWaitSec = 20,
    [int]$TimeoutSec = 240
)

$Root = Split-Path -Parent $PSScriptRoot
$Remote = 'sh BT2024209/pmlmpi/cluster/demo/demo_remote.sh'
$Prefer = @('compute04', 'compute05', 'compute06')
$Start = Get-Date

function Invoke-Nhpc([string]$Args1) {
    # Plain words only (PowerShell 5.1 drops embedded double quotes on native calls).
    $out = & ssh -o ConnectTimeout=10 -o BatchMode=yes nhpc "$Remote $Args1"
    if ($LASTEXITCODE -ne 0 -and $LASTEXITCODE -ne $null) {
        throw "ssh nhpc failed (exit $LASTEXITCODE). Is the VPN connected?"
    }
    return $out
}

function Show-Fallback([string]$Why) {
    Write-Host ""
    Write-Host $Why -ForegroundColor Yellow
    Write-Host "Fallback (saved validation data, instant):  py demo\show_saved.py" -ForegroundColor Yellow
}

function Get-Elapsed { '{0:mm\:ss}' -f ((Get-Date) - $Start) }

Write-Host ""
Write-Host "LIVE DEMO: MPI_Alltoall on 2 nodes x 8 processes, Open MPI default vs our tuned rules file" -ForegroundColor Cyan

# 1. Free nodes ---------------------------------------------------------------
try { $nodes = Invoke-Nhpc 'nodes' } catch { Show-Fallback $_.Exception.Message; exit 1 }
$free = @{}
foreach ($line in $nodes) {
    $f = -split $line
    if ($f.Count -ge 3) { $free[$f[0]] = ($f[1] -eq 'free' -and $f[2] -eq '0') }
}
if ($Hosts.Count -gt 0) {
    $Hosts = @($Hosts | ForEach-Object { $_ -split ',' } | Where-Object { $_ })
    if ($Hosts.Count -ne 2) { Write-Host "Give exactly two hosts, e.g. -Hosts compute04,compute05"; exit 2 }
    $pick = $Hosts
    foreach ($h in $pick) {
        if (-not $free[$h]) { Show-Fallback "$h is not free right now."; exit 1 }
    }
} else {
    $pick = @($Prefer | Where-Object { $free[$_] } | Select-Object -First 2)
}
$cand = if ($Hosts.Count -gt 0) { $Hosts } else { $Prefer }
Write-Host ("[{0}] Free among {1}: {2}" -f (Get-Elapsed), ($cand -join ' '), ((@($cand | Where-Object { $free[$_] })) -join ' '))
if ($pick.Count -lt 2) {
    Show-Fallback "Fewer than two of the clean nodes (compute04/05/06) are free right now.`nNote: after a demo run PBS keeps the two nodes for about 3 minutes, so wait 4 minutes between runs."
    exit 1
}

# 2. Submit -------------------------------------------------------------------
$sub = Invoke-Nhpc ("submit {0} {1}" -f $pick[0], $pick[1])
$m = [regex]::Match(($sub -join ' '), '(\d+)\.master')
if (-not $m.Success) { Show-Fallback ("qsub did not return a job id: " + ($sub -join ' ')); exit 1 }
$job = $m.Groups[1].Value
Write-Host ("[{0}] Submitted PBS job {1} on {2} + {3} (walltime 2 min)." -f (Get-Elapsed), $job, $pick[0], $pick[1])

# 3. Wait ---------------------------------------------------------------------
$done = $false
$why = ''
$last = ''
$state = ''
$qSince = $null
try {
    while (((Get-Date) - $Start).TotalSeconds -lt $TimeoutSec) {
        $st = (Invoke-Nhpc "status $job") -join ' '
        $kv = @{}
        foreach ($tok in (-split $st)) { $p = $tok -split '=', 2; if ($p.Count -eq 2) { $kv[$p[0]] = $p[1] } }
        $state = $kv['state']
        $what = switch ($state) { 'Q' { 'waiting in the queue' } 'R' { 'running' } 'E' { 'finishing' } default { $state } }
        $clean = switch ($kv['gate']) { '1' { 'nodes clean' } '0' { 'nodes NOT clean' } default { 'clean check pending' } }
        $msg = "job $what, $clean, runs done $($kv['launches'])/$($kv['total'])"
        if ($msg -ne $last) { Write-Host ("[{0}] {1}" -f (Get-Elapsed), $msg); $last = $msg }
        if ($kv['gate'] -eq '0') {
            $done = $true
            Show-Fallback "The nodes did not pass the clean check (stray processes), so no benchmark was run."
            exit 1
        }
        if ($kv['end'] -eq '1') { $done = $true; break }
        if ($state -eq 'gone') { $done = $true; Show-Fallback "Job $job left the queue without finishing."; exit 1 }
        if ($state -eq 'Q') {
            if ($null -eq $qSince) { $qSince = Get-Date }
            if (((Get-Date) - $qSince).TotalSeconds -gt $QueueWaitSec) { $why = "PBS kept the job queued for over $QueueWaitSec s (nodes taken meanwhile)."; break }
        }
        Start-Sleep -Seconds 3
    }
} finally {
    if (-not $done -and $state -eq 'Q') {
        Invoke-Nhpc "cancel $job" | Out-Null
        Write-Host "Cancelled our queued demo job $job." -ForegroundColor Yellow
    }
}
if (-not $done) { if (-not $why) { $why = "Timed out after $TimeoutSec s." }; Show-Fallback $why; exit 1 }

# 4. Copy the log and print the table ----------------------------------------
$outDir = Join-Path $PSScriptRoot 'out'
New-Item -ItemType Directory -Force $outDir | Out-Null
$local = Join-Path $outDir ("{0}_demo.log" -f $job)
& scp -q -o BatchMode=yes ("nhpc:BT2024209/pmlmpi/results/{0}_demo.log" -f $job) $local
if ($LASTEXITCODE -ne 0) { Show-Fallback "Could not copy the job log."; exit 1 }
Write-Host ("[{0}] Log copied to demo\out\{1}_demo.log" -f (Get-Elapsed), $job)
& py (Join-Path $PSScriptRoot 'demo_table.py') --log $local
Write-Host ("Total demo time: {0} (mm:ss)" -f (Get-Elapsed)) -ForegroundColor Cyan
