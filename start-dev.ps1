$ErrorActionPreference = 'Stop'
$projectRoot = $PSScriptRoot
$runPath = Join-Path $projectRoot '.run'
$statePath = Join-Path $runPath 'processes.json'
$backendPath = Join-Path $projectRoot 'backend'
$frontendPath = Join-Path $projectRoot 'frontend'
$pythonPath = Join-Path $backendPath '.venv/Scripts/python.exe'
$vitePath = Join-Path $frontendPath 'node_modules/vite/bin/vite.js'
if (-not (Test-Path -LiteralPath $pythonPath) -or -not (Test-Path -LiteralPath $vitePath)) {
    throw 'Chưa cài dependencies. Chạy uv sync --frozen trong backend và npm ci trong frontend theo README.'
}
if (Test-Path -LiteralPath $statePath) {
    $oldState = Get-Content -Raw -LiteralPath $statePath | ConvertFrom-Json
    foreach ($entry in $oldState) {
        $existing = Get-Process -Id $entry.id -ErrorAction SilentlyContinue
        if ($existing -and $existing.StartTime.ToUniversalTime().Ticks.ToString() -eq $entry.startTicks) {
            throw 'VIBE2VN đã có tiến trình đang chạy. Dùng stop-dev.ps1 trước khi mở lại.'
        }
    }
}
foreach ($port in @(8000,5173)) {
    if (Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue) { throw "Cổng $port đang được dùng. Không dừng ứng dụng khác tự động." }
}
New-Item -ItemType Directory -Path $runPath -Force | Out-Null
$apiProcess = Start-Process -FilePath $pythonPath -ArgumentList @('-m','uvicorn','app.main:app','--app-dir', ('"{0}"' -f $backendPath),'--host','127.0.0.1','--port','8000') -WorkingDirectory $backendPath -WindowStyle Hidden -RedirectStandardOutput (Join-Path $runPath 'backend.log') -RedirectStandardError (Join-Path $runPath 'backend-error.log') -PassThru
$nodePath = (Get-Command node -ErrorAction Stop).Source
$uiProcess = Start-Process -FilePath $nodePath -ArgumentList @(('"{0}"' -f $vitePath),'--configLoader','native','--host','127.0.0.1','--port','5173','--strictPort') -WorkingDirectory $frontendPath -WindowStyle Hidden -RedirectStandardOutput (Join-Path $runPath 'frontend.log') -RedirectStandardError (Join-Path $runPath 'frontend-error.log') -PassThru
@($apiProcess,$uiProcess) | ForEach-Object { @{id=$_.Id;startTicks=$_.StartTime.ToUniversalTime().Ticks.ToString()} } | ConvertTo-Json | Set-Content -Encoding utf8 -LiteralPath $statePath
Write-Host 'VIBE2VN: http://127.0.0.1:5173'
Write-Host 'API docs: http://127.0.0.1:8000/docs'
Write-Host 'Logs: .run/. Stop: .\stop-dev.ps1'
