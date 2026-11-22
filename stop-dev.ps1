$ErrorActionPreference = 'Stop'
$statePath = Join-Path $PSScriptRoot '.run/processes.json'
if (-not (Test-Path -LiteralPath $statePath)) { Write-Host 'Không có tiến trình VIBE2VN được ghi nhận.'; return }
$state = Get-Content -Raw -LiteralPath $statePath | ConvertFrom-Json
function Stop-OwnedTree([int]$processId) {
    $children = Get-CimInstance Win32_Process -Filter "ParentProcessId=$processId" -ErrorAction SilentlyContinue
    foreach ($child in $children) { Stop-OwnedTree -processId $child.ProcessId }
    Stop-Process -Id $processId -ErrorAction SilentlyContinue
}
foreach ($entry in $state) {
    $process = Get-Process -Id $entry.id -ErrorAction SilentlyContinue
    if ($process -and $process.StartTime.ToUniversalTime().Ticks.ToString() -eq $entry.startTicks) {
        Stop-OwnedTree -processId $process.Id
    }
}
Remove-Item -LiteralPath $statePath
Write-Host 'Đã dừng các tiến trình do start-dev.ps1 của VIBE2VN tạo.'
