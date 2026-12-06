$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$logs = Join-Path $root 'logs'
New-Item -ItemType Directory -Force -Path $logs | Out-Null
function Write-Launcher([string]$Msg) { Add-Content -Path (Join-Path $logs 'launcher.log') -Value ("{0:o} {1}" -f (Get-Date), $Msg) }
$mutex = New-Object Threading.Mutex($false, 'Global\LarkBridgeLauncher')
if (-not $mutex.WaitOne(0)) { Write-Launcher 'another launcher is already running; exiting'; exit 0 }
. (Join-Path $root 'Credential.ps1')
$py = Join-Path $root 'venv\Scripts\python.exe'
$script = Join-Path $root 'bridge.py'
Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object { $_.CommandLine -like "*$script*" } |
    ForEach-Object { Write-Launcher ("stopping leftover bridge pid {0}" -f $_.ProcessId); Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
while ($true) {
    try {
        foreach ($n in 'lark-app-secret', 'webhook-secret') {
            if (-not (Test-Path -LiteralPath (Join-Path $root "secrets\$n.dpapi"))) { throw "$n.dpapi is missing. Run Save-Lark-App-Secret.cmd / Save-Webhook-Secret.cmd first." }
        }
        if (-not (Test-Path -LiteralPath (Join-Path $root 'config.json'))) { throw 'config.json is missing. Copy config.example.json to config.json and fill it in.' }
        $env:LARK_APP_SECRET = Read-Credential (Join-Path $root 'secrets\lark-app-secret.dpapi')
        $env:WEBHOOK_SECRET = Read-Credential (Join-Path $root 'secrets\webhook-secret.dpapi')
        $env:BRIDGE_LOG = Join-Path $logs 'bridge.log'
        $env:PYTHONUTF8 = '1'
        $env:PYTHONUNBUFFERED = '1'
        $out = Join-Path $logs 'bridge-out.log'
        $err = Join-Path $logs 'bridge-err.log'
        foreach ($f in $out, $err) { if (Test-Path $f) { Move-Item -Force $f "$f.prev" } }
        Write-Launcher 'starting bridge.py'
        $p = Start-Process -FilePath $py -ArgumentList '-u', "`"$script`"" -WorkingDirectory $root -WindowStyle Hidden `
             -RedirectStandardOutput $out -RedirectStandardError $err -PassThru
        $p.WaitForExit()
        Write-Launcher ("bridge.py exited with code {0}" -f $p.ExitCode)
    } catch {
        Write-Launcher ("launcher error: {0}" -f $_.Exception.Message)
    } finally {
        Remove-Item Env:\LARK_APP_SECRET, Env:\WEBHOOK_SECRET -ErrorAction SilentlyContinue
    }
    Start-Sleep -Seconds 10
}
