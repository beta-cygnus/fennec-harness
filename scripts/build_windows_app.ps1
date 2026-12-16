<#
.SYNOPSIS
    Reproducible Windows build script for Fennec Desktop (`dist\Fennec-Desktop\Fennec.exe`).
.DESCRIPTION
    1. Generates multi-resolution `dist\Fennec-Desktop\fennec.ico` using the PySide6 GUI runtime.
    2. Writes `dist\Fennec-Desktop\runtime_config.json` and `dist\Fennec-Desktop\Fennec.cmd`.
    3. Compiles `desktop\FennecLauncher.cs` into a native Windows GUI launcher (`Fennec.exe`)
       using the built-in .NET Framework 4.x C# compiler (`csc.exe`).
    4. Leaves the original Neon installation and `neon-state` completely untouched.
#>
[CmdletBinding()]
param(
    [string]$GuiPython = "C:\Users\JHNgo\Documents\Codex\2026-12-14\bu\work\neon-env\Scripts\python.exe",
    [string]$GuiPythonW = "C:\Users\JHNgo\Documents\Codex\2026-12-14\bu\work\neon-env\Scripts\pythonw.exe",
    [string]$FennecPython = "C:\Users\JHNgo\AppData\Local\Python\pythoncore-3.12-64\python.exe",
    [string]$NeonSource = "C:\Users\JHNgo\Documents\Codex\2026-12-14\bu\outputs",
    [string]$CscPath = "C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
)

$ErrorActionPreference = "Stop"

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$DistDir = Join-Path $RepoRoot "dist\Fennec-Desktop"
New-Item -ItemType Directory -Force -Path $DistDir | Out-Null

Write-Host "[1/4] Verifying compilers and runtimes..."
if (-not (Test-Path $GuiPython)) { throw "PySide6 GUI python not found at $GuiPython" }
if (-not (Test-Path $GuiPythonW)) { throw "PySide6 GUI pythonw not found at $GuiPythonW" }
if (-not (Test-Path $FennecPython)) { throw "Fennec engine python not found at $FennecPython" }
if (-not (Test-Path $CscPath)) { throw ".NET csc.exe compiler not found at $CscPath" }

Write-Host "[2/4] Generating multi-resolution fennec.ico..."
$IconPath = Join-Path $DistDir "fennec.ico"
$env:QT_QPA_PLATFORM = "offscreen"
& $GuiPython (Join-Path $RepoRoot "desktop\make_icon.py") $IconPath
if ($LASTEXITCODE -ne 0) { throw "Icon generation failed with exit code $LASTEXITCODE" }

Write-Host "[3/4] Writing runtime_config.json and Fennec.cmd..."
$RuntimeCfg = [ordered]@{
    schema_version = "1.0.0"
    gui_python = $GuiPythonW
    gui_python_console = $GuiPython
    fennec_python = $FennecPython
    fennec_root = "..\.."
    neon_source = $NeonSource
    default_mode = "offline"
    notes = "Edit paths here if moving to another Windows machine. Original Neon install and neon-state are never modified."
}
$RuntimeCfgPath = Join-Path $DistDir "runtime_config.json"
$RuntimeCfg | ConvertTo-Json -Depth 4 | Set-Content -Path $RuntimeCfgPath -Encoding UTF8

$CmdContent = @"
@echo off
setlocal
set "DIST_DIR=%~dp0"
for %%I in ("%DIST_DIR%..\..") do set "REPO_ROOT=%%~fI"
set "PYTHONPATH=%REPO_ROOT%\src"
set "FENNEC_PROJECT_ROOT=%REPO_ROOT%"
set "FENNEC_PYTHON=$FennecPython"
set "FENNEC_NEON_SOURCE_DIR=$NeonSource"
set "FENNEC_TUTORIAL_PATH=%DIST_DIR%Fennec-Tutorial.html"
set "PYTHONUTF8=1"
"$GuiPython" -I -B "%REPO_ROOT%\src\fennec_desktop\app.py" %*
"@
Set-Content -Path (Join-Path $DistDir "Fennec.cmd") -Value $CmdContent -Encoding ASCII

Write-Host "[4/4] Compiling native Windows launcher Fennec.exe via csc.exe..."
$ExePath = Join-Path $DistDir "Fennec.exe"
$CsSource = Join-Path $RepoRoot "desktop\FennecLauncher.cs"
& $CscPath /nologo /optimize+ /target:winexe /win32icon:$IconPath /reference:System.Windows.Forms.dll /out:$ExePath $CsSource
if ($LASTEXITCODE -ne 0) { throw "csc.exe compilation failed with exit code $LASTEXITCODE" }

$ExeInfo = Get-Item $ExePath
Write-Host ""
Write-Host "Build succeeded!"
Write-Host "  Executable : $($ExeInfo.FullName) ($($ExeInfo.Length) bytes)"
Write-Host "  Icon       : $IconPath"
Write-Host "  CMD helper : $(Join-Path $DistDir 'Fennec.cmd')"
Write-Host "  Config     : $RuntimeCfgPath"
