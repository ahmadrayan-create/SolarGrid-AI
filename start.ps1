$ErrorActionPreference = "Stop"
$projectRoot = $PSScriptRoot
$pythonPath = Join-Path $projectRoot ".venv\Scripts\python.exe"

Push-Location $projectRoot
try {
    if (-not (Test-Path -LiteralPath $pythonPath)) {
        $pythonLauncher = Get-Command py.exe -ErrorAction SilentlyContinue
        if ($pythonLauncher) {
            & $pythonLauncher.Source -3 -m venv .venv
        } else {
            $pythonCommand = Get-Command python.exe -ErrorAction SilentlyContinue
            if (-not $pythonCommand) {
                throw "Python 3 is required. Install Python and make the py launcher or python.exe available."
            }
            & $pythonCommand.Source -m venv .venv
        }
        if ($LASTEXITCODE -ne 0) {
            throw "Could not create the .venv environment (exit code $LASTEXITCODE)."
        }
    }

    function Invoke-ProjectPython {
        param([string[]]$Arguments)
        & $pythonPath @Arguments
        if ($LASTEXITCODE -ne 0) {
            throw "Python command failed with exit code $LASTEXITCODE`: $($Arguments -join ' ')"
        }
    }

    Invoke-ProjectPython -Arguments @("-m", "pip", "install", "-r", "requirements.txt")

    $testClientCheck = & $pythonPath -c "from fastapi.testclient import TestClient" 2>&1
    if ($LASTEXITCODE -ne 0) {
        $testClientOutput = $testClientCheck | Out-String
        $testTransport = if ($testClientOutput -match "httpx2") { "httpx2" } else { "httpx" }
        Invoke-ProjectPython -Arguments @("-m", "pip", "install", $testTransport)
    }

    Invoke-ProjectPython -Arguments @("tests\test_engine.py")

    Write-Host "SolarGrid-AI is starting at http://127.0.0.1:8000"
    & $pythonPath -m uvicorn app.main:app --host 127.0.0.1 --port 8000
    $serverExitCode = $LASTEXITCODE
    if ($serverExitCode -notin @(0, -1, -1073741510, 130)) {
        throw "Uvicorn exited with code $serverExitCode."
    }
} finally {
    Pop-Location
}
