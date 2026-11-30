[CmdletBinding()]
param(
    [switch] $AppOnly
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

function Find-Python313 {
    $probe = "import struct, sys; print(sys.executable) if sys.version_info[:2] == (3, 13) and struct.calcsize('P') == 8 else sys.exit(1)"
    $launcher = Get-Command py.exe -ErrorAction SilentlyContinue
    if ($launcher) {
        $executable = & $launcher.Source -3.13 -c $probe 2>$null
        if ($LASTEXITCODE -eq 0 -and $executable) { return $executable }
    }

    $candidates = @(
        (Join-Path $env:LOCALAPPDATA 'Programs\Python\Python313\python.exe')
        (Join-Path $env:ProgramFiles 'Python313\python.exe')
    )
    $onPath = Get-Command python.exe -ErrorAction SilentlyContinue
    if ($onPath -and $onPath.Source -notlike '*\Microsoft\WindowsApps\*') {
        $candidates += $onPath.Source
    }
    foreach ($candidate in $candidates) {
        if (Test-Path -LiteralPath $candidate -PathType Leaf) {
            $executable = & $candidate -c $probe 2>$null
            if ($LASTEXITCODE -eq 0 -and $executable) { return $executable }
        }
    }
}

$python = Find-Python313
if (-not $python) {
    $winget = Get-Command winget.exe -ErrorAction SilentlyContinue
    if (-not $winget) {
        throw 'Install Python 3.13 (64-bit) from python.org or enable WinGet, then rerun install.ps1.'
    }
    & $winget.Source install --id Python.Python.3.13 --exact --source winget --accept-source-agreements --accept-package-agreements
    $python = Find-Python313
    if (-not $python) {
        throw 'Python 3.13 (64-bit) was not found. Open a new PowerShell window and rerun install.ps1.'
    }
}

$venv = Join-Path $PSScriptRoot '.venv'
$venvPython = Join-Path $venv 'Scripts\python.exe'
if (-not (Test-Path -LiteralPath $venvPython -PathType Leaf)) {
    & $python -m venv $venv
    if ($LASTEXITCODE -ne 0) { throw 'Creating the virtual environment failed.' }
}
& $venvPython -c "import struct, sys; sys.exit(not (sys.version_info[:2] == (3, 13) and struct.calcsize('P') == 8))"
if ($LASTEXITCODE -ne 0) { throw 'Rename the existing .venv and rerun the installer for Python 3.13 (64-bit).' }

& $venvPython -m pip install --disable-pip-version-check -r (Join-Path $PSScriptRoot 'requirements.txt')
if ($LASTEXITCODE -ne 0) { throw 'Installing the Python dependencies failed.' }

Push-Location -LiteralPath $PSScriptRoot
try {
    & $venvPython -c "from nameplate_app.window import MainWindow; import win32com.client"
    if ($LASTEXITCODE -ne 0) { throw 'The workstation app could not import its dependencies.' }
}
finally {
    Pop-Location
}

if (-not $AppOnly) {
    $codexBin = Join-Path $env:LOCALAPPDATA 'Programs\OpenAI\Codex\bin'
    $env:Path = "$codexBin;$env:Path"
    $codex = Get-Command codex.exe -ErrorAction SilentlyContinue
    if (-not $codex) {
        $installer = Join-Path ([IO.Path]::GetTempPath()) ("codex-install-" + [guid]::NewGuid() + ".ps1")
        try {
            Invoke-WebRequest -UseBasicParsing -Uri 'https://chatgpt.com/codex/install.ps1' -OutFile $installer
            & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $installer
            if ($LASTEXITCODE -ne 0) { throw 'The official Codex CLI installer reported a failure.' }
        }
        finally {
            Remove-Item -LiteralPath $installer -ErrorAction SilentlyContinue
        }
        $codex = Get-Command codex.exe -ErrorAction SilentlyContinue
        if (-not $codex) { throw 'Codex CLI was installed. Open a new PowerShell window and rerun install.ps1.' }
    }
    & $codex.Source --version
    if ($LASTEXITCODE -ne 0) { throw 'Codex CLI could not start.' }
    & $codex.Source login status
    if ($LASTEXITCODE -ne 0) {
        Write-Host 'Sign in with codex login before generating a drawing. The demo can open now.'
    }
}

Write-Host 'Setup complete. Run .\start.cmd --demo to view the sample or .\start.cmd to open the app.'
