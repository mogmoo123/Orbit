param([switch]$NoBrowser)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$base = "http://127.0.0.1:7842"
function Test-OrbitHub {
    try {
        $health = Invoke-RestMethod -Uri "$base/api/health" -TimeoutSec 2
        return $health.app -eq 'Orbit'
    } catch { return $false }
}
if (!(Test-OrbitHub)) {
    $service = Start-Process -FilePath 'wsl.exe' -ArgumentList '--exec bash -lic "exec python3 hub.py --worker"' -WorkingDirectory $PSScriptRoot -PassThru -WindowStyle Hidden
    for ($attempt=0; $attempt -lt 20; $attempt++) {
        Start-Sleep -Milliseconds 500
        if (Test-OrbitHub) { break }
        if ($service.HasExited) { throw 'Hub exited. Run wsl.exe -e bash -lic "python3 hub.py --worker" in this folder to check the error.' }
    }
    if (!(Test-OrbitHub)) { throw 'Orbit unavailable. Check WSL localhost forwarding.' }
}
if (!$NoBrowser) { Start-Process -FilePath $base }
Write-Output $base
