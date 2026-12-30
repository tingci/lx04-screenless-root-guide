# Download the external tools needed by this guide into tools/ and tools/mtkclient/.
# Run from the repo root:  powershell -ExecutionPolicy Bypass -File scripts\get_tools.ps1
#
# What it fetches (all from official / upstream release URLs):
#   tools/mtkclient/            bkerler/mtkclient v2.1.4.1 (GPL-3.0) -- BROM/DA flashing
#   tools/platform-tools/       Google platform-tools (adb)        -- USB ADB
#   tools/Magisk-v26.1.apk      topjohnwu/Magisk v26.1 (GPL-3.0)   -- root (flash from app)
# Magisk patch binaries (magiskboot/magiskinit/magisk32/stub.xz) are already bundled
# under tools/magisk/ (GPL-3.0, extracted from Magisk v26.1).
# Python packages needed by mtkclient: pyusb, pycryptodome, pycryptodomex, pyserial,
# libusb-package, capstone, keystone-engine, unicorn (see requirements note at the end).

param(
    [switch]$Force
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Tools = Join-Path $Root "tools"
New-Item -ItemType Directory -Path $Tools -Force | Out-Null

function Get-Zip($url, $dest, $extractTo) {
    if ((Test-Path $extractTo) -and -not $Force) { Write-Host "exists: $extractTo (use -Force to re-download)"; return }
    $tmp = Join-Path $env:TEMP ("dl_" + [guid]::NewGuid().ToString("N") + ".zip")
    Write-Host "downloading $url"
    Invoke-WebRequest -Uri $url -OutFile $tmp -UseBasicParsing
    if (Test-Path $extractTo) { Remove-Item $extractTo -Recurse -Force }
    Expand-Archive -Path $tmp -DestinationPath $extractTo -Force
    Remove-Item $tmp -Force
    Write-Host "extracted -> $extractTo"
}

# --- mtkclient (v2.1.4.1) ---
$mtkDir = Join-Path $Tools "mtkclient"
if (-not (Test-Path (Join-Path $mtkDir "mtk.py")) -or $Force) {
    $tmpRoot = Join-Path $env:TEMP ("mtkc_" + [guid]::NewGuid().ToString("N"))
    Get-Zip "https://github.com/bkerler/mtkclient/archive/refs/tags/v2.1.4.1.zip" $null $tmpRoot
    $inner = Get-ChildItem $tmpRoot -Directory | Select-Object -First 1
    if (Test-Path $mtkDir) { Remove-Item $mtkDir -Recurse -Force }
    Move-Item $inner.FullName $mtkDir
    Remove-Item $tmpRoot -Recurse -Force
    # libusb DLLs: use the copies bundled under tools/mtkclient_win/ if present,
    # otherwise download libusb-1.0.dll from the mtkclient release/Windows folder.
    $winDir = Join-Path $mtkDir "mtkclient\Windows"
    New-Item -ItemType Directory -Path $winDir -Force | Out-Null
    $bundled = Join-Path $Root "tools\win_dll"
    if (Test-Path $bundled) { Copy-Item (Join-Path $bundled "*") $winDir -Force }
    $dll = Join-Path $winDir "libusb-1.0.dll"
    if (-not (Test-Path $dll)) {
        Write-Host "downloading libusb-1.0.dll (from mtkclient release assets)"
        Invoke-WebRequest -Uri "https://github.com/bkerler/mtkclient/raw/v2.1.4.1/mtkclient/Windows/libusb-1.0.dll" -OutFile $dll -UseBasicParsing
    }
    $dll32 = Join-Path $winDir "libusb32-1.0.dll"
    if (-not (Test-Path $dll32)) {
        try { Invoke-WebRequest -Uri "https://github.com/bkerler/mtkclient/raw/v2.1.4.1/mtkclient/Windows/libusb32-1.0.dll" -OutFile $dll32 -UseBasicParsing } catch { }
    }
    Write-Host "mtkclient ready: $mtkDir"
}

# --- platform-tools (adb) ---
$ptDir = Join-Path $Tools "platform-tools"
if (-not (Test-Path (Join-Path $ptDir "adb.exe")) -or $Force) {
    $tmpRoot = Join-Path $env:TEMP ("pt_" + [guid]::NewGuid().ToString("N"))
    Get-Zip "https://dl.google.com/android/repository/platform-tools-latest-windows.zip" $null $tmpRoot
    if (Test-Path $ptDir) { Remove-Item $ptDir -Recurse -Force }
    Move-Item (Join-Path $tmpRoot "platform-tools") $ptDir
    Remove-Item $tmpRoot -Recurse -Force
    Write-Host "platform-tools ready: $ptDir"
}

# --- Magisk v26.1 APK (install on the device after root) ---
$apk = Join-Path $Tools "Magisk-v26.1.apk"
if (-not (Test-Path $apk) -or $Force) {
    Write-Host "downloading Magisk v26.1 apk"
    Invoke-WebRequest -Uri "https://github.com/topjohnwu/Magisk/releases/download/v26.1/Magisk-v26.1.apk" -OutFile $apk -UseBasicParsing
    Write-Host "Magisk apk -> $apk"
}

Write-Host ""
Write-Host "Tools ready. Python packages needed by mtkclient (run once):"
Write-Host "  python -m pip install pyusb pycryptodome pycryptodomex pyserial libusb-package capstone keystone-engine unicorn"
Write-Host "If BROM connection fails, also install UsbDk 1.0.22 (https://github.com/daynix/UsbDk/releases)."
Write-Host "For boot/system patching you also need WSL (Linux) with e2fsprogs: sudo apt-get install e2fsprogs"
