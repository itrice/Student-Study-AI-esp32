# Pre-flight checks to run BEFORE flashing the study firmware.
#
# Flashing is slow and a bad build costs a full round trip, so every check that
# can be done off-device happens here: the learning backend must answer the exact
# URLs the firmware will call, the artifact must be newer than the sources, and
# the host-side unit tests must pass.
#
#   .\scripts\preflight_study.ps1
#   .\scripts\preflight_study.ps1 -Port COM7 -SkipTests
#
# The audio check only demands what the device requires: an Ogg Opus container
# with one channel. The OpusHead input rate may be 8/12/16/24/48 kHz because
# main/audio/demuxer/ogg_demuxer.cc accepts all of them and AudioService
# resamples to the codec output rate (English words ship at 16 kHz, Chinese at
# 24 kHz today).

param(
    [string]$Port = 'COM7',
    [string]$Api = 'http://192.168.1.66:3000',
    [switch]$SkipTests
)

$ErrorActionPreference = 'Continue'
$script:fail = @()
$script:warn = @()

function Ok($msg)   { Write-Host "  [OK]   $msg" -ForegroundColor Green }
function Bad($msg)  { Write-Host "  [FAIL] $msg" -ForegroundColor Red; $script:fail += $msg }
function Warn($msg) { Write-Host "  [WARN] $msg" -ForegroundColor Yellow; $script:warn += $msg }

Write-Host ""
Write-Host "== 1. serial port =="
if (Test-Path "\\.\$Port") {
    Ok "$Port present"
} else {
    Warn "$Port not found (device may be unplugged)"
}

Write-Host ""
Write-Host "== 2. backend endpoints the firmware calls =="
$probe = @'
import json, struct, sys, urllib.request, urllib.error
base = sys.argv[1]
def get(path):
    try:
        return urllib.request.urlopen(base + path, timeout=8).read(), None
    except urllib.error.HTTPError as e:
        return None, "HTTP %d" % e.code
    except Exception as e:
        return None, type(e).__name__
body, err = get("/api/home/summary")
print("home/summary\t" + (err or "%dB" % len(body)))
body, err = get("/api/vocab/dictation?subject=chinese&scope=new")
zh = json.loads(body)["items"] if not err else []
print("dictation chinese/new\t" + (err or "%d items" % len(zh)))
body, err = get("/api/vocab/dictation?subject=english&scope=new")
en = json.loads(body)["items"] if not err else []
print("dictation english/new\t" + (err or "%d items" % len(en)))
if zh:
    iid = zh[0]["itemId"]
    body, err = get("/api/eink/audio?subject=chinese&id=%d" % iid)
    if err:
        print("audio zh id=%d\t%s" % (iid, err))
    else:
        i = body.find(b"OpusHead")
        ch = body[i+9] if i >= 0 else None
        rate = struct.unpack_from("<I", body, i+12)[0] if i >= 0 else None
        good = body[:4] == b"OggS" and ch == 1 and rate == 24000
        print("audio zh id=%d\t%dB ogg=%s ch=%s rate=%s %s" % (iid, len(body), body[:4] == b"OggS", ch, rate, "" if good else "<-- BAD FORMAT"))
    print("first word\t%s" % json.dumps({"itemId": zh[0]["itemId"], "prompt": zh[0]["prompt"], "answer": zh[0]["answer"]}, ensure_ascii=True))
if en:
    # English word audio comes back at OpusHead input rate 16000 (Chinese is
    # 24000). The device's Ogg demuxer accepts 8/12/16/24/48 kHz and resamples
    # to the codec output rate, so any of those is fine here; only the container
    # and channel count are hard requirements.
    iid = en[0]["itemId"]
    body, err = get("/api/eink/audio?subject=english&id=%d" % iid)
    if err:
        print("audio en id=%d\t%s" % (iid, err))
    else:
        i = body.find(b"OpusHead")
        ch = body[i+9] if i >= 0 else None
        rate = struct.unpack_from("<I", body, i+12)[0] if i >= 0 else None
        good = body[:4] == b"OggS" and ch == 1 and rate in (8000, 12000, 16000, 24000, 48000)
        print("audio en id=%d\t%dB ogg=%s ch=%s rate=%s %s" % (iid, len(body), body[:4] == b"OggS", ch, rate, "" if good else "<-- BAD FORMAT"))
'@
$probeFile = Join-Path $env:TEMP "preflight_probe.py"
Set-Content -Path $probeFile -Value $probe -Encoding UTF8
$lines = & python $probeFile $Api 2>&1
foreach ($line in $lines) {
    $parts = $line -split "`t", 2
    if ($parts.Count -lt 2) { continue }
    if ($parts[1] -match "HTTP |Error|BAD FORMAT|Errno|URLError") {
        Bad "$($parts[0]): $($parts[1])"
    } else {
        Ok "$($parts[0]): $($parts[1])"
    }
}
Remove-Item $probeFile -ErrorAction SilentlyContinue

Write-Host ""
Write-Host "== 3. build artifact vs sources =="
$bin = "build\xiaozhi.bin"
if (-not (Test-Path $bin)) {
    Bad "build/xiaozhi.bin missing (not built yet)"
} else {
    $binTime = (Get-Item $bin).LastWriteTime
    $newest = Get-ChildItem -Recurse -Path main -Include *.cc,*.h -File |
              Where-Object { $_.FullName -notmatch "\\build\\" } |
              Sort-Object LastWriteTime -Descending | Select-Object -First 1
    if ($newest -and $newest.LastWriteTime -gt $binTime) {
        Bad "source newer than firmware: $($newest.Name) at $($newest.LastWriteTime) vs $binTime - rebuild needed"
    } else {
        Ok ("firmware {0:N0} KB, built {1:HH:mm:ss}" -f ((Get-Item $bin).Length/1KB), $binTime)
    }
}

Write-Host ""
Write-Host "== 4. host unit tests =="
if ($SkipTests) {
    Warn "skipped (-SkipTests)"
} else {
    $testOut = & python -m unittest discover -s scripts/tests -q 2>&1
    if ($LASTEXITCODE -eq 0) { Ok "passed" } else { Bad "failed: $($testOut | Select-Object -Last 3)" }
}

Write-Host ""
Write-Host "== result =="
if ($script:fail.Count -eq 0) {
    Write-Host "  GO - safe to flash" -ForegroundColor Green
    exit 0
} else {
    Write-Host "  NO-GO - $($script:fail.Count) check(s) failed, fix first" -ForegroundColor Red
    exit 1
}
