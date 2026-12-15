# Summarize D2R lag logs: per session, latency percentiles, loss and spikes, and whether
# spikes line up with this PC's traffic or with the other PCs' traffic (netlog, per minute).
# Usage: powershell -NoProfile -File d2r-report.ps1 [-Days 1] [-SpikeMs 150]
param([double]$Days = 1, [int]$SpikeMs = 150)
$since = (Get-Date).AddDays(-$Days)
$rows = Get-ChildItem C:\ProgramData\netlog\d2r-*.csv -ErrorAction SilentlyContinue | ForEach-Object { Import-Csv $_ } |
    Where-Object { [datetime]$_.time -ge $since }
if (-not $rows) { "No D2R samples in the last $Days day(s)."; return }
function Pct($v, $p) { $s = @($v | Sort-Object); if (-not $s) { return '-' }; $s[[math]::Min($s.Count - 1, [int]([math]::Ceiling($p / 100 * $s.Count)) - 1)] }
foreach ($r in $rows) {   # best game-server rtt this second (first server that answered)
    $g = @($r.servers -split ' ' | ForEach-Object { [int](($_ -split '=')[1]) } | Where-Object { $_ -ge 0 })
    $r | Add-Member -NotePropertyName game_ms -NotePropertyValue ($(if ($g) { $g[0] } else { -1 })) -Force
}
# sessions = runs of samples with < 2 min gaps
$sessions = @(); $cur = @()
foreach ($r in $rows | Sort-Object { [datetime]$_.time }) {
    if ($cur -and ([datetime]$r.time - [datetime]$cur[-1].time).TotalSeconds -gt 120) { $sessions += , $cur; $cur = @() }
    $cur += $r
}
if ($cur) { $sessions += , $cur }
foreach ($s in $sessions) {
    $inet = @($s | Where-Object { [int]$_.inet_ms -ge 0 } | ForEach-Object { [int]$_.inet_ms })
    $game = @($s | Where-Object { $_.game_ms -ge 0 } | ForEach-Object { $_.game_ms })
    $lossI = 100 * ($s.Count - $inet.Count) / $s.Count
    "== Session {0} -> {1}  ({2} s)" -f $s[0].time, $s[-1].time, $s.Count
    "   internet 1.1.1.1 : p50 {0} ms  p95 {1} ms  max {2} ms  loss {3:N1}%" -f (Pct $inet 50), (Pct $inet 95), (Pct $inet 100), $lossI
    if ($game) { "   game server      : p50 {0} ms  p95 {1} ms  max {2} ms  (answered {3:N0}% of seconds)" -f (Pct $game 50), (Pct $game 95), (Pct $game 100), (100 * $game.Count / $s.Count) }
    else { "   game server      : does not answer ping (using 1.1.1.1 as the lag signal)" }
    $spikes = @($s | Where-Object { [int]$_.inet_ms -lt 0 -or [int]$_.inet_ms -ge $SpikeMs -or $_.game_ms -ge $SpikeMs })
    "   spikes/drops (>= $SpikeMs ms or lost): $($spikes.Count)"
    if ($spikes) {
        $busy = @($spikes | Where-Object { [int]$_.eth_rx_kbps -gt 4000 -or [int]$_.eth_tx_kbps -gt 1000 }).Count
        "   ... of which while THIS PC moved >4 Mbps down or >1 Mbps up: $busy (includes LAN traffic between PCs)"
        $spikes | Select-Object -First 8 time, inet_ms, game_ms, router_ms, eth_rx_kbps, eth_tx_kbps | Format-Table -AutoSize | Out-String
    }
}
