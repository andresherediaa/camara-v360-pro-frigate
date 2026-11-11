param()

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$config = Join-Path $root 'config\ptz.json'
$diagnostics = Join-Path $root 'diagnostics'
$pidFile = Join-Path $diagnostics 'ptz-bridge-windows.pid'

if (-not (Test-Path -LiteralPath $config -PathType Leaf)) {
    throw "Missing private PTZ configuration: $config"
}

if (Test-Path -LiteralPath $pidFile -PathType Leaf) {
    $savedPid = [int](Get-Content -LiteralPath $pidFile -Raw)
    $existing = Get-CimInstance Win32_Process -Filter "ProcessId = $savedPid" -ErrorAction SilentlyContinue
    if ($existing -and $existing.CommandLine -like '*ptz_bridge.server*') {
        "PTZ bridge is already running (PID $savedPid)."
        exit 0
    }
}

New-Item -ItemType Directory -Path $diagnostics -Force | Out-Null
$env:PTZ_CONFIG = $config
$env:PTZ_BASE_URL = 'http://host.docker.internal:8000'
$env:PTZ_ALLOWED_CLIENTS = '127.0.0.1'
$process = Start-Process -FilePath 'python' `
    -ArgumentList '-m', 'ptz_bridge.server' `
    -WorkingDirectory $root `
    -RedirectStandardOutput (Join-Path $diagnostics 'ptz-bridge-windows.out.log') `
    -RedirectStandardError (Join-Path $diagnostics 'ptz-bridge-windows.err.log') `
    -WindowStyle Hidden `
    -PassThru
$process.Id | Set-Content -LiteralPath $pidFile -NoNewline

for ($attempt = 0; $attempt -lt 20; $attempt++) {
    Start-Sleep -Milliseconds 250
    try {
        $health = Invoke-RestMethod -Uri 'http://127.0.0.1:8000/health' -TimeoutSec 1
        if ($health.status -eq 'ok') {
            "PTZ bridge started (PID $($process.Id))."
            exit 0
        }
    } catch {
        if ($process.HasExited) {
            break
        }
    }
}

if (-not $process.HasExited) {
    Stop-Process -Id $process.Id -Force
}
Remove-Item -LiteralPath $pidFile -Force -ErrorAction SilentlyContinue
throw 'PTZ bridge did not become healthy; inspect diagnostics/ptz-bridge-windows.err.log'
