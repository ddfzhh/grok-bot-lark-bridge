$root = $PSScriptRoot
Stop-ScheduledTask -TaskName 'Grok Bot Lark Bridge' -ErrorAction SilentlyContinue
Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like "*$root\Start-Bridge.ps1*" -or $_.CommandLine -like "*$root\bridge.py*" } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue; "stopped pid $($_.ProcessId)" }
