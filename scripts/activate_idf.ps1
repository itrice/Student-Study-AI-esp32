# Activates ESP-IDF for this project without relying on $IDF_TOOLS_PATH/idf-env.json.
#
# The machine's idf-env.json keys the installation as "esp-idf-v6.1" while the
# directory is now "esp-idf", so the stock export.ps1 falls back to a stale 5.3
# environment. This script assembles the same environment from the tool folders
# that are actually installed, and skips optional tools that are missing or
# broken (esp-clangd, esp-clang), which the GCC build does not need.
#
#   . .\scripts\activate_idf.ps1
#   idf.py --version
#   python scripts/build.py study-ai/study-s3-epaper75

param(
    [string]$IdfPath = 'D:\Tools\esp-idf',
    [string]$ToolsPath = 'C:\Espressif',
    [string]$PythonEnv = 'C:\Espressif\python_env\idf6.1_py3.12_env'
)

$ErrorActionPreference = 'Stop'

if (-not (Test-Path (Join-Path $IdfPath 'tools\idf.py'))) {
    throw "ESP-IDF not found at $IdfPath"
}
if (-not (Test-Path $PythonEnv)) {
    throw "ESP-IDF python environment not found at $PythonEnv"
}

$toolsRoot = Join-Path $ToolsPath 'tools'

function Resolve-ToolDir([string]$pattern) {
    $item = Get-Item -Path (Join-Path $toolsRoot $pattern) -ErrorAction SilentlyContinue |
        Sort-Object Name -Descending | Select-Object -First 1
    if ($item) { return $item.FullName }
    return $null
}

$toolDirs = @(
    (Resolve-ToolDir 'xtensa-esp-elf\*\xtensa-esp-elf\bin'),
    (Resolve-ToolDir 'riscv32-esp-elf\*\riscv32-esp-elf\bin'),
    (Resolve-ToolDir 'esp32ulp-elf\*\esp32ulp-elf\bin'),
    (Resolve-ToolDir 'cmake\4*\bin'),
    (Resolve-ToolDir 'ninja\*'),
    (Resolve-ToolDir 'idf-exe\*'),
    (Resolve-ToolDir 'esp-rom-elfs\*')
) | Where-Object { $_ -and (Test-Path $_) }

$ccache = Get-ChildItem -Path (Join-Path $toolsRoot 'ccache') -Recurse -Filter 'ccache.exe' `
    -ErrorAction SilentlyContinue | Select-Object -First 1
if ($ccache) { $toolDirs += $ccache.DirectoryName }

if (-not $toolDirs) {
    throw "no ESP-IDF tool folders found under $toolsRoot"
}

$searchPath = @($toolDirs) + @(
    (Join-Path $PythonEnv 'Scripts'),
    (Join-Path $IdfPath 'tools')
)
$env:PATH = ($searchPath -join ';') + ';' + $env:PATH
$env:IDF_PATH = $IdfPath
$env:IDF_TOOLS_PATH = $ToolsPath
$env:IDF_PYTHON_ENV_PATH = $PythonEnv
# idf.py extensions parse this; export.ps1 normally provides it.
$versionFile = Join-Path $IdfPath 'version.txt'
$versionRaw = ''
if (Test-Path $versionFile) {
    $versionRaw = (Get-Content $versionFile -Raw)
} else {
    $versionRaw = (& git -C $IdfPath describe --tags --always 2>$null | Out-String)
}
$versionRaw = ($versionRaw -replace ([char]0xFEFF), '').Trim()
if ($versionRaw -match '(\d+\.\d+(?:\.\d+)?)') {
    $env:ESP_IDF_VERSION = $Matches[1]
}
# Keep python and the console on UTF-8: the console default (GBK) breaks idf.py.
$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'
$romElfs = Resolve-ToolDir 'esp-rom-elfs\*'
if ($romElfs) { $env:ESP_ROM_ELF_DIR = $romElfs }

Write-Host "ESP-IDF activated: $IdfPath ($($env:ESP_IDF_VERSION))" -ForegroundColor Green
Write-Host "  tools : $ToolsPath" -ForegroundColor DarkGray
Write-Host "  python: $PythonEnv" -ForegroundColor DarkGray

# idf.py and cmake write progress to stderr; a Stop preference would abort the
# build on the first harmless warning line.
$ErrorActionPreference = 'Continue'
