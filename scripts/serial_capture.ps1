# Serial capture that survives the device rebooting.
#
# A panic or watchdog reset re-enumerates the ESP32-S3 USB serial port, so a
# single open() goes silent forever. This script reopens the port whenever the
# handle is lost and marks the gap, so the panic text printed just before the
# reset is kept and the following boot is captured too.
#
#   .\scripts\serial_capture.ps1 -Port COM7 -Minutes 20 -Out dist\serial-capture.log

param(
    [string]$Port = 'COM7',
    [int]$Minutes = 20,
    [string]$Out = 'dist/serial-capture.log',
    [int]$Baud = 115200
)

$ErrorActionPreference = 'Continue'

$dir = Split-Path -Parent $Out
if ($dir -and -not (Test-Path $dir)) { New-Item -ItemType Directory -Force -Path $dir | Out-Null }

function Write-Log([string]$text) {
    try { Add-Content -Path $Out -Value $text -Encoding utf8 } catch {}
}

$deadline = (Get-Date).AddMinutes($Minutes)
Write-Log "=== capture start $(Get-Date -Format o) port=$Port ==="

$reconnects = 0
while ((Get-Date) -lt $deadline) {
    $sp = $null
    try {
        $sp = New-Object System.IO.Ports.SerialPort $Port, $Baud, 'None', 8, 'One'
        $sp.ReadTimeout = 500
        $sp.Open()
        $reconnects++
        Write-Log "--- port open #$reconnects $(Get-Date -Format o) ---"

        while ((Get-Date) -lt $deadline) {
            try {
                $line = $sp.ReadLine()
                if ($line) { Write-Log $line.TrimEnd() }
            } catch [System.TimeoutException] {
                # No data this second; keep waiting.
            }
        }
    } catch {
        Write-Log "--- port lost: $($_.Exception.Message) $(Get-Date -Format o) ---"
    } finally {
        if ($sp -ne $null) {
            try { if ($sp.IsOpen) { $sp.Close() } } catch {}
            try { $sp.Dispose() } catch {}
        }
    }
    Start-Sleep -Milliseconds 700
}

Write-Log "=== capture end $(Get-Date -Format o) reconnects=$reconnects ==="
