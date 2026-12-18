$ErrorActionPreference = 'Stop'
$action = New-ScheduledTaskAction -Execute (Join-Path $PSScriptRoot '.venv\Scripts\pythonw.exe') -Argument '-m backend.supplier_daily' -WorkingDirectory $PSScriptRoot
$trigger = New-ScheduledTaskTrigger -Daily -At '09:00'
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 20) -ExecutionTimeLimit (New-TimeSpan -Hours 1)
Register-ScheduledTask -TaskName 'GIGA Supplier Inventory Daily' -Action $action -Trigger $trigger -Settings $settings -Description '每天同步 GIGA 收藏夹供应商库存、价格和评分' 
