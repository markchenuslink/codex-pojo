$ErrorActionPreference = 'Stop'
$name = 'GIGA Mac Node Bridge'
# Close the running bridge (manual window or older version) so the new code takes over.
Stop-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='pythonw.exe'" |
    Where-Object { $_.CommandLine -match '\s-m\s+backend\.node_bridge\s*$' } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }

$action = New-ScheduledTaskAction -Execute (Join-Path $PSScriptRoot '.venv\Scripts\pythonw.exe') -Argument '-m backend.node_bridge' -WorkingDirectory $PSScriptRoot
# Checked every minute while signed in; IgnoreNew keeps a single copy.
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 1)
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero)
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Description 'Receives Mac collection results on port 8743 and restarts automatically' -Force | Out-Null
Start-ScheduledTask -TaskName $name

$address = (Get-Content (Join-Path $PSScriptRoot '.team\bridge-host.txt') -Raw).Trim()
foreach ($i in 1..20) {
    Start-Sleep -Seconds 1
    if (Get-NetTCPConnection -LocalAddress $address -LocalPort 8743 -State Listen -ErrorAction SilentlyContinue) {
        Write-Host "OK: bridge is listening on ${address}:8743 and will restart automatically."
        return
    }
}
Write-Host 'Bridge did not start. Last log lines:'
Get-Content (Join-Path $PSScriptRoot '.team\bridge.log') -Tail 20 -Encoding UTF8 -ErrorAction SilentlyContinue
exit 1
