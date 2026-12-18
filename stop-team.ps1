$ErrorActionPreference = 'Stop'
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
$listener = Get-NetTCPConnection -LocalAddress 127.0.0.1 -LocalPort 8443 -State Listen -ErrorAction SilentlyContinue
if (!$listener) { return }
$gateway = Get-CimInstance Win32_Process -Filter "ProcessId=$($listener.OwningProcess)"
$expected = '^"?' + [regex]::Escape($python) + '"?\s+-m\s+backend\.team_start\s+[\d./]+$'
if ($gateway.CommandLine -notmatch $expected) { throw 'Port 8443 is owned by another program.' }
Stop-Process -Id $gateway.ProcessId
