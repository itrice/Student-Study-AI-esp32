# Flashes a study firmware image to an ESP32-S3 over USB.
#
#   .\scripts\flash_study_firmware.ps1 -List
#   .\scripts\flash_study_firmware.ps1                      # auto-detect the only port
#   .\scripts\flash_study_firmware.ps1 -Port COM5
#   .\scripts\flash_study_firmware.ps1 -Port COM5 -Firmware dist\study-epaper-75.bin
#   .\scripts\flash_study_firmware.ps1 -Port COM5 -Erase -Monitor
#
# The images in dist/ are merged binaries (bootloader + partition table + app +
# assets), so they are written at offset 0x0 and need no --flash-size argument.

param(
    [string]$Port,
    [string]$Firmware = 'dist/study-tft-18-server.bin',
    [int]$Baud = 460800,
    [switch]$Erase,
    [switch]$Monitor,
    [switch]$List,
    # Flash only build/xiaozhi.bin at the app offset. Keeps NVS (Wi-Fi
    # credentials, settings) untouched, which a merged image can damage because
    # it writes across the whole flash range.
    [switch]$AppOnly
)

$ErrorActionPreference = 'Continue'

function Get-SerialPorts {
    @([System.IO.Ports.SerialPort]::GetPortNames() | Sort-Object)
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

. (Join-Path $PSScriptRoot 'activate_idf.ps1')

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

if ($AppOnly) {
    $Firmware = 'build/xiaozhi.bin'
}

if (-not (Test-Path $Firmware)) {
    Write-Host "Firmware not found: $Firmware" -ForegroundColor Red
    Write-Host 'Available images:' -ForegroundColor Yellow
    Get-ChildItem dist\*.bin -ErrorAction SilentlyContinue | ForEach-Object { Write-Host "  $($_.Name)" }
    exit 1
}

$size = [math]::Round((Get-Item $Firmware).Length / 1MB, 2)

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
