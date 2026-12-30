# LX04 无屏救砖 / 获取 root：一键流程（面向用户）
# 用法:  powershell -ExecutionPolicy Bypass -File scripts\run_all.ps1 [-Step all|backup|unlock|build|flash|restore|format]
# 每一步都会等待 BROM（拔线5秒->按住音量+->插线保持8~10秒->松开），
# 结束时设备关机：拔线5秒->不按键插回开机。
param(
    [ValidateSet("all","tools","backup","unlock","build","flash","restore","format")]
    [string]$Step = "all",
    [switch]$Check
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
$Py = if (Get-Command py -ErrorAction SilentlyContinue) { "py -3.12" } else { "python" }

function Run-Py([string]$script, [string[]]$extra = @()) {
    $args2 = @("scripts\$script", "--base", ".") + $extra
    Write-Host ">>> $Py $($args2 -join ' ')"
    & cmd /c "$Py $($args2 -join ' ')"
    if ($LASTEXITCODE -ne 0) { throw "$script failed (exit $LASTEXITCODE)" }
}

switch ($Step) {
  "tools"   { & "$PSScriptRoot\get_tools.ps1"; break }
  "backup"  { Run-Py "backup.py"; break }
  "unlock"  { Run-Py "unlock.py"; break }
  "build"   { Run-Py "build_patch.py"; break }
  "flash"   { Run-Py "flash_patch.py"; if ($Check) { break }; break }
  "format"  { Run-Py "format_userdata.py"; break }
  "restore" { Run-Py "restore_stock.py"; break }
  "all" {
      & "$PSScriptRoot\get_tools.ps1"
      Run-Py "backup.py"
      Run-Py "unlock.py"
      Run-Py "build_patch.py"
      Run-Py "flash_patch.py"
      Write-Host ""
      Write-Host "全部完成：拔线等 5 秒，不按任何键插回开机；然后运行 adb devices 验证。"
      Write-Host "若 /data 无法挂载（系统起不来/无 Wi-Fi），再执行: scripts\format_userdata.py"
      break
  }
}
