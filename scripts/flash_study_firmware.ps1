# Flashes a study firmware image to an ESP32-S3 over USB.
#
#   .\scripts\flash_study_firmware.ps1 -List
#   .\scripts\flash_study_firmware.ps1                      # auto-detect the only port
#   .\scripts\flash_study_firmware.ps1 -Port COM5
#   .\scripts\flash_study_firmware.ps1 -Port COM5 -Firmware dist\study-epaper-75.bin
#   .\scripts\flash_study_firmware.ps1 -Port COM5 -Erase -Monitor
#
# Without -Firmware the newest versioned image in the shared folder is flashed,
# so the file always carries the build version in its name:
#   .\scripts\flash_study_firmware.ps1 -Port COM5                  # newest merged
#   .\scripts\flash_study_firmware.ps1 -Port COM5 -AppOnly          # newest app
#
# Merged images (bootloader + partition table + app + assets) are written at
# offset 0x0; app images at 0x20000 and keep NVS (Wi-Fi credentials).
# The candidate list spans every board, so ALWAYS read the board/version the
# script prints before answering the confirmation prompt (or pass -Firmware).
#
# E1001 has a 32MB flash and a different partition table (app at 0x200000), so
# -AppOnly is refused for it; flash its merged image instead.

param(
    [string]$Port,
    [string]$Firmware = '',
    [string]$ArtifactDir = '\\192.168.1.66\Extend\WorkingExtend\esp32-bin',
    [int]$Baud = 460800,
    [switch]$Erase,
    [switch]$Monitor,
    [switch]$List,
    # Skip the "is this the right board?" prompt for unattended flashing. The
    # image identity is still printed.
    [switch]$Yes,
    # Flash only build/xiaozhi.bin at the app offset. Keeps NVS (Wi-Fi
    # credentials, settings) untouched, which a merged image can damage because
    # it writes across the whole flash range.
    [switch]$AppOnly
)

$ErrorActionPreference = 'Continue'

function Get-SerialPorts {
    @([System.IO.Ports.SerialPort]::GetPortNames() | Sort-Object)
}

# Version stamped into the app descriptor (build.py adds yyyymmddHHMM). The
# descriptor sits 0x20 into the app image: 0x30 for a bare app, 0x20030 inside a
# merged image (app at 0x20000 on the 16m table). Returns $null when the file is
# not one of ours.
function Get-ImageVersion([string]$path) {
    try {
        $bytes = [System.IO.File]::ReadAllBytes($path)
        foreach ($off in @(0x30, 0x20030)) {
            if ($bytes.Length -lt ($off + 32)) { continue }
            $text = [System.Text.Encoding]::ASCII.GetString($bytes, $off, 32)
            $text = $text.Split([char]0)[0]
            if ($text -match '^\d+\.\d+\.\d+') { return $text }
        }
    } catch {
        return $null
    }
    return $null
}

if ($List) {
    $found = Get-SerialPorts
    if ($found.Count -eq 0) {
        Write-Host 'No serial port found. Plug the board in with a DATA usb cable.' -ForegroundColor Yellow
    } else {
        $found | ForEach-Object { Write-Host $_ }
    }
    exit 0
}

$activate = Join-Path $PSScriptRoot 'activate_idf.ps1'
if (Test-Path $activate) {
    try { . $activate } catch { Write-Host "activate_idf.ps1 skipped: $($_.Exception.Message)" -ForegroundColor Yellow }
}

# An empty -Firmware means "the newest merged image in the shared folder"; when
# only versioned app images are present, the newest app image is used too.
if (-not $Firmware -and -not $AppOnly) {
    $candidates = @(Get-ChildItem (Join-Path $ArtifactDir '*_v*_merged.bin') -ErrorAction SilentlyContinue |
        Sort-Object Name -Descending)
    if ($candidates.Count -gt 0) { $Firmware = $candidates[0].FullName }
}
if (-not $Firmware -and $AppOnly) {
    $candidates = @(Get-ChildItem (Join-Path $ArtifactDir '*_v*_app.bin') -ErrorAction SilentlyContinue |
        Sort-Object Name -Descending)
    if ($candidates.Count -gt 0) { $Firmware = $candidates[0].FullName }
}
if (-not $Firmware) {
    $Firmware = 'build/merged-binary.bin'
}

if (-not $Port) {
    $found = Get-SerialPorts
    if ($found.Count -eq 1) {
        $Port = $found[0]
        Write-Host "Using the only serial port: $Port" -ForegroundColor Cyan
    } elseif ($found.Count -eq 0) {
        Write-Host 'No serial port found.' -ForegroundColor Yellow
        Write-Host '  1. Use a USB DATA cable, not a charge-only one.' -ForegroundColor Yellow
        Write-Host '  2. Install the USB-UART driver (CH340 or CP210x) if the port never appears.' -ForegroundColor Yellow
        Write-Host '  3. Hold BOOT, tap RST, release BOOT to force download mode.' -ForegroundColor Yellow
        exit 1
    } else {
        Write-Host "Several ports found, pass -Port with one of: $($found -join ', ')" -ForegroundColor Yellow
        exit 1
    }
}

if ($AppOnly -and (Test-Path 'build/xiaozhi.bin')) {
    # An explicit versioned -Firmware wins; otherwise the local build is used.
    if (-not $Firmware -or $Firmware -like 'build/*') {
        $Firmware = 'build/xiaozhi.bin'
    }
}

if (-not (Test-Path $Firmware)) {
    Write-Host "Firmware not found: $Firmware" -ForegroundColor Red
    foreach ($dir in @($ArtifactDir, 'build', 'dist')) {
        Write-Host "Available images in ${dir}:" -ForegroundColor Yellow
        Get-ChildItem (Join-Path $dir '*.bin') -ErrorAction SilentlyContinue |
            ForEach-Object { Write-Host "  $($_.Name)" }
    }
    Write-Host 'Build first: .\scripts\publish_study_firmware.ps1 -Only study-tft-18' -ForegroundColor Yellow
    exit 1
}

$size = [math]::Round((Get-Item $Firmware).Length / 1MB, 2)
# (Resolve-Path).Path comes back provider-qualified ("Microsoft.PowerShell.Core\
# FileSystem::\\host\share\..."), which .NET File.ReadAllBytes cannot open.
$imagePath = (Get-Item $Firmware).FullName
$imageVersion = Get-ImageVersion $imagePath
$imageBoard = [System.IO.Path]::GetFileName($Firmware) -replace '^study-ai-', '' -replace '_v.*$', ''
if ($imageBoard -eq [System.IO.Path]::GetFileName($Firmware)) { $imageBoard = '' }

Write-Host ""
Write-Host "Image:  $Firmware" -ForegroundColor Cyan
if ($imageBoard) { Write-Host "Board:  $imageBoard" -ForegroundColor Cyan }
if ($imageVersion) { Write-Host "Version: $imageVersion (from the app descriptor)" -ForegroundColor Cyan }

# -AppOnly writes ota_0 of the 16m table. E1001's ota_0 is at 0x200000, so
# 0x20000 there would land in nvsfactory/nvs and wipe Wi-Fi plus settings.
if ($AppOnly -and $imageBoard -eq 'reterminal-e1001') {
    Write-Host 'E1001 uses a 32MB flash and ota_0 at 0x200000; -AppOnly (0x20000) would wipe NVS.' -ForegroundColor Red
    Write-Host 'Flash the merged image instead: .\scripts\flash_study_firmware.ps1 -Port ' -NoNewline -ForegroundColor Yellow
    Write-Host "$Port -Firmware <merged image>" -ForegroundColor Yellow
    exit 1
}

if (-not $Yes) {
    $answer = Read-Host "Flash this image to $Port? [y/N]"
    if ($answer -notmatch '^(y|yes)$') {
        Write-Host 'Aborted.' -ForegroundColor Yellow
        exit 1
    }
}

if ($AppOnly) {
    # 0x20000 is ota_0 in partitions/v2/16m.csv; writing it leaves nvs (0x9000)
    # and assets (0x800000) alone, so Wi-Fi stays configured.
    # Keep the target offset in sync with the partition table before using -AppOnly.
    $offset = '0x20000'
    Write-Host "Flashing app only: $Firmware ($size MB) at $offset (NVS preserved)" -ForegroundColor Cyan
} else {
    $offset = '0x0'
    Write-Host "Flashing merged image: $Firmware ($size MB) at 0x0" -ForegroundColor Cyan
    Write-Host 'WARNING: a merged image can overwrite the NVS partition and wipe Wi-Fi settings.' -ForegroundColor Yellow
    Write-Host '         Back up NVS first: esptool read-flash 0x9000 0x4000 dist\nvs-backup.bin' -ForegroundColor Yellow
}

if ($Erase) {
    Write-Host 'Erasing the whole flash first...' -ForegroundColor Yellow
    & python -m esptool --chip esp32s3 -p $Port erase-flash
}

& python -m esptool --chip esp32s3 -p $Port -b $Baud write-flash $offset $Firmware
if ($LASTEXITCODE -ne 0) {
    Write-Host 'Flash failed. Check the port, the cable, and that the board is in download mode.' -ForegroundColor Red
    exit 1
}

Write-Host 'Flash finished; esptool printed a hash check above (all "OK" means verified).' -ForegroundColor Green

if ($Monitor) {
    Write-Host 'Opening the serial monitor at 115200 (Ctrl+] to quit)...' -ForegroundColor Cyan
    & idf.py -p $Port monitor
}
