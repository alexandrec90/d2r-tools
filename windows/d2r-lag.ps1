# D2R lag logger. Started every minute by the SYSTEM task "d2r-lag"; exits at once unless
# D2R.exe is running, then samples once a second until D2R closes:
#   rtt to each D2R game/bnet server it is connected to (ICMP; -1 = no reply/blocked),
#   rtt to 1.1.1.1 (internet) and the router, and this PC's Ethernet rx/tx kbps.
# Output: C:\ProgramData\netlog\d2r-YYYY-MM-DD.csv   Read with d2r-report.ps1.
param([string]$Router = '192.168.0.1')
$ErrorActionPreference = 'SilentlyContinue'
if (-not (Get-Process D2R -ErrorAction SilentlyContinue)) { return }
$dir = 'C:\ProgramData\netlog'; New-Item -ItemType Directory -Force $dir | Out-Null
$nicName = (Get-NetAdapter -Physical | Where-Object Status -eq 'Up' | Select-Object -First 1).InterfaceDescription
$nic = [System.Net.NetworkInformation.NetworkInterface]::GetAllNetworkInterfaces() | Where-Object Description -eq $nicName | Select-Object -First 1
$ping = { param($ip) $p = New-Object System.Net.NetworkInformation.Ping
    try { $r = $p.Send($ip, 900); if ($r.Status -eq 'Success') { [int]$r.RoundtripTime } else { -1 } } catch { -1 } }
$servers = @(); $lastScan = [datetime]0
$prev = $null; $prevT = $null
while ($proc = Get-Process D2R -ErrorAction SilentlyContinue) {
    $t = Get-Date
    if (($t - $lastScan).TotalSeconds -ge 15) {   # D2R's current remote endpoints
        $servers = @(Get-NetTCPConnection -OwningProcess $proc.Id -State Established |
            Where-Object { $_.RemoteAddress -notmatch '^(127\.|::1|0\.0|192\.168\.|10\.|172\.(1[6-9]|2\d|3[01])\.|fe80)' } |
            Group-Object RemoteAddress | Sort-Object Count -Descending | Select-Object -First 3 -ExpandProperty Name)
        $lastScan = $t
    }
    $s = $nic.GetIPStatistics(); $rxk = $null; $txk = $null
    if ($prev) { $dt = ($t - $prevT).TotalSeconds
        if ($dt -ge 0.5) { $rxk = [int](($s.BytesReceived - $prev.BytesReceived) * 8 / $dt / 1000); $txk = [int](($s.BytesSent - $prev.BytesSent) * 8 / $dt / 1000) } }
    $prev = $s; $prevT = $t
    $srv = foreach ($ip in $servers) { "$ip=$(& $ping $ip)" }
    [pscustomobject]@{ time = $t.ToString('yyyy-MM-ddTHH:mm:ss'); inet_ms = (& $ping '1.1.1.1'); router_ms = (& $ping $Router)
        servers = ($srv -join ' '); eth_rx_kbps = $rxk; eth_tx_kbps = $txk } |
        Export-Csv -Append -NoTypeInformation (Join-Path $dir ("d2r-{0:yyyy-MM-dd}.csv" -f $t))
    $wait = 1000 - [int]((Get-Date) - $t).TotalMilliseconds; if ($wait -gt 0) { Start-Sleep -Milliseconds $wait }
}
