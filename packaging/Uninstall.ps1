#requires -Version 5.1
<#
.SYNOPSIS
    JazzAmbient v7.1 卸载器。

.DESCRIPTION
    1. 停止命令行包含安装目录（或 JazzAmbient 产品路径）的 Python 进程；
    2. 删除开始菜单 / 桌面快捷方式；
    3. 删除 HKCU 卸载注册表项；
    4. 删除安装目录：默认保留 data\，-Purge 全删。

.PARAMETER InstallDir
    安装目录，默认 $env:LOCALAPPDATA\JazzAmbient。

.PARAMETER KeepData
    显式保留 data\（默认行为，兼容参数）。

.PARAMETER Purge
    删除整个安装目录（包括 data\）。

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File .\Uninstall.ps1
    powershell -NoProfile -ExecutionPolicy Bypass -File .\Uninstall.ps1 -InstallDir "D:\JazzAmbient" -Purge
#>
[CmdletBinding()]
param(
    [string]$InstallDir = "",
    [switch]$KeepData,
    [switch]$Purge
)

$ErrorActionPreference = "Stop"

# 默认安装目录：脚本被复制到安装目录时，用脚本自身所在目录（支持自定义安装路径）；
# 否则回退到 %LOCALAPPDATA%\JazzAmbient。
if ([string]::IsNullOrWhiteSpace($InstallDir)) {
    if (-not [string]::IsNullOrWhiteSpace($PSScriptRoot) -and (Test-Path (Join-Path $PSScriptRoot "serve.py"))) {
        $InstallDir = $PSScriptRoot
    } else {
        $InstallDir = Join-Path $env:LOCALAPPDATA "JazzAmbient"
    }
}

function Write-Step {
    param([string]$Message)
    Write-Host ""
    Write-Host "=== $Message ===" -ForegroundColor Cyan
}

function Write-Info {
    param([string]$Message)
    Write-Host "  $Message"
}

$targetDir = [System.IO.Path]::GetFullPath($InstallDir).TrimEnd("\")
Write-Host "JazzAmbient v7.1 卸载程序" -ForegroundColor Cyan
Write-Host "----------------------------------------"
Write-Info "安装目录 : $targetDir"
if ($Purge) {
    Write-Info "模式     : -Purge（删除全部，包括 data\）"
} else {
    Write-Info "模式     : 默认保留 data\（加 -Purge 可全删）"
}

# ---------------------------------------------------------------------------
# 1. 停止安装目录相关的 Python 进程（绝不按进程名盲目杀）
# ---------------------------------------------------------------------------
Write-Step "1/5 停止 JazzAmbient 进程"
$killed = 0
$procs = Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='pythonw.exe'" -ErrorAction SilentlyContinue
foreach ($p in $procs) {
    $cmdline = [string]$p.CommandLine
    $exePath = [string]$p.ExecutablePath
    $hit = $false

    # (a) 命令行包含安装目录（最可靠）
    if (-not [string]::IsNullOrWhiteSpace($cmdline) -and
        $cmdline.IndexOf($targetDir, [System.StringComparison]::OrdinalIgnoreCase) -ge 0) {
        $hit = $true
    }
    # (b) 可执行文件位于安装目录内（venv）
    if (-not [string]::IsNullOrWhiteSpace($exePath) -and
        $exePath.StartsWith($targetDir, [System.StringComparison]::OrdinalIgnoreCase)) {
        $hit = $true
    }
    # (c) 命令行含 JazzAmbient\ 或 JazzAmbient.cmd（安装目录被移动后的兜底）
    if (-not [string]::IsNullOrWhiteSpace($cmdline) -and
        ($cmdline -match "JazzAmbient[\\/]" -or $cmdline -match "JazzAmbient\.cmd")) {
        $hit = $true
    }
    # (d) 命令行含 jazzamb（排除本机开发仓库 jazzamb-v3，避免误杀 5400/5401 的现有服务）
    if (-not [string]::IsNullOrWhiteSpace($cmdline) -and
        $cmdline -match "jazzamb" -and $cmdline -notmatch "jazzamb-v3") {
        $hit = $true
    }

    if ($hit -and $p.ProcessId -ne $PID) {
        try {
            Stop-Process -Id ([int]$p.ProcessId) -Force -ErrorAction Stop
            $killed++
            Write-Info ("已停止 PID=" + $p.ProcessId + " : " + $cmdline)
        } catch {
            Write-Warning ("停止 PID=" + $p.ProcessId + " 失败: " + $_.Exception.Message)
        }
    }
}
if ($killed -eq 0) {
    Write-Info "没有发现运行中的 JazzAmbient 进程"
} else {
    Start-Sleep -Milliseconds 800
    Write-Info ("共停止 " + $killed + " 个进程")
}

# ---------------------------------------------------------------------------
# 2. 删除快捷方式
# ---------------------------------------------------------------------------
Write-Step "2/5 删除快捷方式"
$startMenuLink = Join-Path (Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs") "JazzAmbient.lnk"
$desktopLink = Join-Path ([Environment]::GetFolderPath("Desktop")) "JazzAmbient.lnk"
foreach ($link in @($startMenuLink, $desktopLink)) {
    if (Test-Path $link) {
        Remove-Item -Path $link -Force
        Write-Info ("已删除: " + $link)
    } else {
        Write-Info ("不存在（跳过）: " + $link)
    }
}

# ---------------------------------------------------------------------------
# 3. 删除卸载注册表项
# ---------------------------------------------------------------------------
Write-Step "3/5 删除卸载注册表项"
$uninstallKey = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\JazzAmbient"
if (Test-Path $uninstallKey) {
    Remove-Item -Path $uninstallKey -Recurse -Force
    Write-Info ("已删除: " + $uninstallKey)
} else {
    Write-Info "注册表项不存在（跳过）"
}

# ---------------------------------------------------------------------------
# 4. 删除安装目录（默认保留 data\）
# ---------------------------------------------------------------------------
Write-Step "4/5 删除安装目录"
if (-not (Test-Path $targetDir)) {
    Write-Info "安装目录不存在（跳过）"
} elseif ($Purge) {
    Remove-Item -Path $targetDir -Recurse -Force
    Write-Info ("已删除: " + $targetDir)
} else {
    $dataDir = Join-Path $targetDir "data"
    if (Test-Path $dataDir) {
        $holdingDir = $targetDir + ".__data_keep__"
        if (Test-Path $holdingDir) { Remove-Item -Path $holdingDir -Recurse -Force }
        Move-Item -Path $dataDir -Destination $holdingDir
        Remove-Item -Path $targetDir -Recurse -Force
        New-Item -ItemType Directory -Path $targetDir -Force | Out-Null
        Move-Item -Path $holdingDir -Destination (Join-Path $targetDir "data")
        Write-Info ("已删除程序文件，保留用户数据: " + (Join-Path $targetDir "data"))
    } else {
        Remove-Item -Path $targetDir -Recurse -Force
        Write-Info ("已删除: " + $targetDir)
    }
}

# ---------------------------------------------------------------------------
# 5. 汇总
# ---------------------------------------------------------------------------
Write-Step "5/5 卸载完成"
Write-Host ""
Write-Host "卸载完成。" -ForegroundColor Green
Write-Host ("  安装目录存在 : " + (Test-Path $targetDir))
Write-Host ("  开始菜单快捷 : " + (Test-Path $startMenuLink))
Write-Host ("  桌面快捷     : " + (Test-Path $desktopLink))
Write-Host ("  注册表项存在 : " + (Test-Path $uninstallKey))
if (-not $Purge -and (Test-Path (Join-Path $targetDir "data"))) {
    Write-Host ("  用户数据保留 : " + (Join-Path $targetDir "data"))
}
Write-Host ""

exit 0
