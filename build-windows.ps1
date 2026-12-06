param([switch]$SkipTests)
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

function Invoke-Checked {
    param([string]$Executable, [string[]]$Arguments)
    & $Executable @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Executable encerrou com código $LASTEXITCODE." }
}

Invoke-Checked 'py' @('-3.12', '-m', 'venv', '.venv')
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
Invoke-Checked $python @('-m', 'pip', 'install', '-r', 'requirements.txt', 'pyinstaller==6.16.0')

$env:PLAYWRIGHT_BROWSERS_PATH = Join-Path $PSScriptRoot 'build-browser'
Invoke-Checked $python @('-m', 'playwright', 'install', 'chromium')
if (!$SkipTests) {
    Invoke-Checked $python @('-m', 'unittest', 'discover', '-s', 'tests', '-v')
}
Invoke-Checked $python @('-m', 'PyInstaller', '--noconfirm', '--clean', '--windowed', '--onedir',
    '--name', 'YNOVA SAP Automation Studio', '--collect-all', 'playwright', '--collect-all', 'jsonschema_specifications',
    '--add-data', 'models:models', '--add-data', 'build-browser:browsers', 'main.py')

$inno = Get-Command ISCC.exe -ErrorAction SilentlyContinue
$iscc = if ($inno) { $inno.Source } else { "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe" }
if (!(Test-Path $iscc)) { throw 'Instale o Inno Setup 6 para gerar o instalador.' }
Invoke-Checked $iscc @('installer.iss')
