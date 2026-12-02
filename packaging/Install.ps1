#requires -Version 5.1
<#
.SYNOPSIS
    JazzAmbient v7.1 Windows 安装器（自包含，不需要 Inno Setup）。

.DESCRIPTION
    从安装包目录（本脚本所在目录）读取 app\ 负载，安装到指定目录：
      1. 检测 Python 3.10+（64 位）；
      2. 备份已有 data\，复制程序文件；
      3. 创建 --system-site-packages 虚拟环境（复用本机 torch 等大依赖）；
      4. 校验依赖，缺失时用 pip install -r requirements.txt 补齐；
      5. 生成 JazzAmbient.cmd 启动脚本；
      6. 创建开始菜单 + 桌面快捷方式；
      7. 写入 HKCU 卸载注册表项；
      8. 复制 Uninstall.ps1 到安装目录；
      9. 打印安装摘要。
    重复运行是幂等的。

.PARAMETER InstallDir
    安装目录，默认 $env:LOCALAPPDATA\JazzAmbient。

.PARAMETER NoModel
    跳过模型复制。若安装目录没有模型，会尝试用 JAZZAMB_MODEL_SOURCE 或
    F:\Audio\jazzamb-v3\models\midi-model-tv2o-medium 创建目录联接。

.PARAMETER PythonExe
    指定 Python 3.10+ 解释器路径（可选，默认自动检测）。

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File .\Install.ps1
    powershell -NoProfile -ExecutionPolicy Bypass -File .\Install.ps1 -InstallDir "D:\JazzAmbient"
#>
[CmdletBinding()]
param(
    [string]$InstallDir = (Join-Path $env:LOCALAPPDATA "JazzAmbient"),
    [switch]$NoModel,
    [string]$PythonExe = ""
)

$ErrorActionPreference = "Stop"
$scriptRoot = $PSScriptRoot
$appSource = Join-Path $scriptRoot "app"
# 开发期便利：直接运行 packaging\Install.ps1 时，回退到 Build.ps1 的 stage 目录
if (-not (Test-Path (Join-Path $appSource "serve.py"))) {
    $stageFallback = Join-Path (Split-Path -Parent $scriptRoot) "dist\stage\JazzAmbient"
    if (Test-Path (Join-Path $stageFallback "serve.py")) {
        $appSource = $stageFallback
    }
}
$requirementsPath = Join-Path $scriptRoot "requirements.txt"

function Write-Step {
    param([string]$Message)
    Write-Host ""
    Write-Host "=== $Message ===" -ForegroundColor Cyan
}

function Write-Info {
    param([string]$Message)
    Write-Host "  $Message"
}

function Get-TreeSizeBytes {
    param([string]$Path)
    if (-not (Test-Path $Path)) { return [int64]0 }
    $sum = (Get-ChildItem -Path $Path -Recurse -File -Force -ErrorAction SilentlyContinue |
            Measure-Object -Property Length -Sum).Sum
    if ($null -eq $sum) { return [int64]0 }
    return [int64]$sum
}

function Get-PythonInfo {
    param([string]$Exe)
    if ([string]::IsNullOrWhiteSpace($Exe)) { return $null }
    if (-not (Test-Path $Exe)) { return $null }
    try {
        $json = & $Exe -c "import sys,json; print(json.dumps({'major':sys.version_info[0],'minor':sys.version_info[1],'micro':sys.version_info[2],'bits':64 if sys.maxsize > 2**32 else 32,'exe':sys.executable}))" 2>$null
        if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace($json)) { return $null }
        $info = $json | ConvertFrom-Json
        if ($info.major -eq 3 -and $info.minor -ge 10 -and $info.bits -eq 64) { return $info }
    } catch { }
    return $null
}

function Find-Python {
    $candidates = @()
    if (-not [string]::IsNullOrWhiteSpace($PythonExe)) { $candidates += $PythonExe }
    if (-not [string]::IsNullOrWhiteSpace($env:JAZZAMB_PYTHON)) { $candidates += $env:JAZZAMB_PYTHON }

    # 1) 注册表（HKCU / HKLM，按版本从高到低）
    foreach ($hive in @("HKCU:\Software\Python\PythonCore", "HKLM:\SOFTWARE\Python\PythonCore")) {
        foreach ($ver in @("3.13", "3.12", "3.11", "3.10")) {
            $installKey = Join-Path $hive $ver
            $installPathKey = Join-Path $installKey "InstallPath"
            if (Test-Path $installPathKey) {
                $props = Get-ItemProperty -Path $installPathKey -ErrorAction SilentlyContinue
                if ($null -ne $props) {
                    if ($props.PSObject.Properties.Name -contains "ExecutablePath" -and $props.ExecutablePath) {
                        $candidates += [string]$props.ExecutablePath
                    }
                    if ($props.PSObject.Properties.Name -contains "(default)" -and $props.'(default)') {
                        $candidates += (Join-Path ([string]$props.'(default)') "python.exe")
                    }
                }
            }
        }
    }

    # 2) py 启动器
    $pyCmd = Get-Command py.exe -ErrorAction SilentlyContinue
    if ($null -ne $pyCmd) {
        foreach ($ver in @("3.13", "3.12", "3.11", "3.10")) {
            try {
                $out = & $pyCmd.Source "-$ver" -c "import sys; print(sys.executable)" 2>$null
                if ($LASTEXITCODE -eq 0 -and -not [string]::IsNullOrWhiteSpace($out)) {
                    $candidates += ([string]$out).Trim()
                }
            } catch { }
        }
    }

    # 3) 常见安装位置
    foreach ($ver in @("Python313", "Python312", "Python311", "Python310")) {
        $candidates += (Join-Path (Join-Path $env:LOCALAPPDATA "Programs\Python") (Join-Path $ver "python.exe"))
    }
    $candidates += "C:\Python310\python.exe"
    $candidates += "C:\Python311\python.exe"
    $candidates += "C:\Python312\python.exe"
    $candidates += "C:\Python313\python.exe"

    # 4) PATH 里的 python（最后兜底）
    $cmd = Get-Command python.exe -ErrorAction SilentlyContinue
    if ($null -ne $cmd) { $candidates += [string]$cmd.Source }

    $seen = @{}
    foreach ($candidate in $candidates) {
        if ([string]::IsNullOrWhiteSpace($candidate)) { continue }
        $key = $candidate.ToLowerInvariant()
        if ($seen.ContainsKey($key)) { continue }
        $seen[$key] = $true
        $info = Get-PythonInfo -Exe $candidate
        if ($null -ne $info) { return $info }
    }
    return $null
}

function Stop-InstalledProcesses {
    param([string]$TargetDir)
    $normalized = [System.IO.Path]::GetFullPath($TargetDir).TrimEnd("\")
    $killed = 0
    $procs = Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='pythonw.exe'" -ErrorAction SilentlyContinue
    foreach ($p in $procs) {
        $cmdline = [string]$p.CommandLine
        $exePath = [string]$p.ExecutablePath
        $hit = $false
        if (-not [string]::IsNullOrWhiteSpace($cmdline) -and
            $cmdline.IndexOf($normalized, [System.StringComparison]::OrdinalIgnoreCase) -ge 0) {
            $hit = $true
        }
        if (-not [string]::IsNullOrWhiteSpace($exePath) -and
            $exePath.StartsWith($normalized, [System.StringComparison]::OrdinalIgnoreCase)) {
            $hit = $true
        }
        if ($hit -and $p.ProcessId -ne $PID) {
            try {
                Stop-Process -Id ([int]$p.ProcessId) -Force -ErrorAction Stop
                $killed++
                Write-Info ("已停止占用安装目录的进程 PID=" + $p.ProcessId)
            } catch { }
        }
    }
    if ($killed -eq 0) { Write-Info "没有发现占用安装目录的 Python 进程" }
}

function New-AppShortcut {
    param(
        [string]$LinkPath,
        [string]$TargetPath,
        [string]$WorkingDirectory
    )
    $parent = Split-Path -Parent $LinkPath
    if (-not (Test-Path $parent)) { New-Item -ItemType Directory -Path $parent -Force | Out-Null }
    $shell = New-Object -ComObject WScript.Shell
    try {
        $shortcut = $shell.CreateShortcut($LinkPath)
        $shortcut.TargetPath = $TargetPath
        $shortcut.WorkingDirectory = $WorkingDirectory
        $shortcut.Description = "JazzAmbient 合成引擎"
        $shortcut.IconLocation = "$env:SystemRoot\System32\shell32.dll,138"
        $shortcut.Save()
    } finally {
        [void][System.Runtime.InteropServices.Marshal]::ReleaseComObject($shell)
    }
}

# ---------------------------------------------------------------------------
# 0. 检查安装包与目标路径
# ---------------------------------------------------------------------------
Write-Host "JazzAmbient v7.1 安装程序" -ForegroundColor Cyan
Write-Host "----------------------------------------"

if (-not (Test-Path $appSource)) {
    throw "安装包不完整：缺少 app 目录（$appSource）。请先运行 Build.ps1 生成安装包。"
}
if (-not (Test-Path (Join-Path $appSource "serve.py"))) {
    throw "安装包不完整：app\serve.py 不存在。"
}
if (-not (Test-Path $requirementsPath)) {
    throw "安装包不完整：requirements.txt 不存在。"
}

$InstallDir = [System.IO.Path]::GetFullPath($InstallDir).TrimEnd("\")
Write-Info "安装目录 : $InstallDir"
Write-Info "安装包源 : $appSource"

# ---------------------------------------------------------------------------
# 1. 检测 Python 3.10+
# ---------------------------------------------------------------------------
Write-Step "1/9 检测 Python 3.10+（64 位）"
$pythonInfo = Find-Python
if ($null -eq $pythonInfo) {
    Write-Host ""
    Write-Host "错误：未找到 Python 3.10 或更高版本（64 位）。" -ForegroundColor Red
    Write-Host "请先安装 Python 3.10+（建议 3.10.11 64 位）：" -ForegroundColor Yellow
    Write-Host "  https://www.python.org/downloads/windows/" -ForegroundColor Yellow
    Write-Host "安装时请勾选 Add Python to PATH，然后重新运行本安装器。" -ForegroundColor Yellow
    exit 1
}
$pythonExePath = [string]$pythonInfo.exe
Write-Info ("Python : " + $pythonExePath)
Write-Info ("版本   : " + $pythonInfo.major + "." + $pythonInfo.minor + "." + $pythonInfo.micro + " (64-bit)")

# ---------------------------------------------------------------------------
# 2. 备份已有 data 并复制程序文件
# ---------------------------------------------------------------------------
Write-Step "2/9 复制程序文件"
if (Test-Path $InstallDir) {
    Write-Info "目标目录已存在，按升级方式安装"
    Stop-InstalledProcesses -TargetDir $InstallDir
    $dataDir = Join-Path $InstallDir "data"
    if (Test-Path $dataDir) {
        $userDataFiles = @(Get-ChildItem -Path $dataDir -Recurse -File -Force -ErrorAction SilentlyContinue |
                            Where-Object { $_.Name -ne ".gitkeep" })
        if ($userDataFiles.Count -gt 0) {
            $stamp = Get-Date -Format "yyyyMMdd_HHmmss"
            $backupDir = Join-Path $InstallDir ("data_backup_" + $stamp)
            Write-Info ("备份 data\ -> " + $backupDir)
            Copy-Item -Path $dataDir -Destination $backupDir -Recurse -Force
        } else {
            Write-Info "data\ 为空（仅骨架），无需备份"
        }
    }
} else {
    New-Item -ItemType Directory -Path $InstallDir -Force | Out-Null
}

$robocopyArgs = @(
    $appSource, $InstallDir,
    "/E", "/R:1", "/W:1", "/NFL", "/NDL", "/NJH", "/NJS", "/NP"
)
if ($NoModel) {
    $robocopyArgs += "/XD"
    $robocopyArgs += (Join-Path $appSource "models")
}
& robocopy.exe @robocopyArgs | Out-Null
$rc = $LASTEXITCODE
if ($rc -ge 8) {
    throw "复制程序文件失败（robocopy 退出码 $rc）"
}
$global:LASTEXITCODE = 0
Write-Info "程序文件复制完成"

if ($NoModel) {
    Write-Info "-NoModel：跳过模型复制"
    $modelDir = Join-Path $InstallDir "models\midi-model-tv2o-medium"
    if (-not (Test-Path (Join-Path $modelDir "model.safetensors"))) {
        $modelCandidates = @()
        if (-not [string]::IsNullOrWhiteSpace($env:JAZZAMB_MODEL_SOURCE)) { $modelCandidates += $env:JAZZAMB_MODEL_SOURCE }
        $modelCandidates += "F:\Audio\jazzamb-v3\models\midi-model-tv2o-medium"
        $foundModel = $null
        foreach ($mc in $modelCandidates) {
            if (Test-Path (Join-Path $mc "model.safetensors")) { $foundModel = $mc; break }
        }
        if ($null -ne $foundModel -and -not (Test-Path $modelDir)) {
            New-Item -ItemType Directory -Path (Split-Path -Parent $modelDir) -Force | Out-Null
            New-Item -ItemType Junction -Path $modelDir -Target $foundModel | Out-Null
            Write-Info ("已创建模型目录联接: " + $modelDir + " -> " + $foundModel)
        } elseif ($null -eq $foundModel) {
            Write-Warning "未找到可用模型，启动时需要手动放置 models\midi-model-tv2o-medium\model.safetensors"
        }
    }
} else {
    $modelFile = Join-Path $InstallDir "models\midi-model-tv2o-medium\model.safetensors"
    if (-not (Test-Path $modelFile)) { throw "模型复制失败：$modelFile 不存在" }
    Write-Info ("模型已安装 : " + [math]::Round((Get-Item $modelFile).Length / 1MB, 1) + " MB")
}

# ---------------------------------------------------------------------------
# 3. 创建虚拟环境（--system-site-packages）
# ---------------------------------------------------------------------------
Write-Step "3/9 创建虚拟环境（--system-site-packages）"
$venvDir = Join-Path $InstallDir ".venv"
$venvPython = Join-Path $venvDir "Scripts\python.exe"
$venvUsable = Test-Path $venvPython
if ($venvUsable) {
    $cfg = Join-Path $venvDir "pyvenv.cfg"
    if (Test-Path $cfg) {
        $cfgText = Get-Content -Path $cfg -Raw
        if ($cfgText -notmatch "include-system-site-packages\s*=\s*true") {
            Write-Info "已有 venv 未启用 system-site-packages，重建"
            $venvUsable = $false
        }
    }
}
if (-not $venvUsable) {
    if (Test-Path $venvDir) { Remove-Item -Path $venvDir -Recurse -Force }
    & $pythonExePath -m venv --system-site-packages $venvDir
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path $venvPython)) {
        throw "创建虚拟环境失败（python -m venv 退出码 $LASTEXITCODE）"
    }
    Write-Info "虚拟环境已创建"
} else {
    Write-Info "虚拟环境已存在，直接复用"
}
Write-Info ("venv Python: " + $venvPython)

# ---------------------------------------------------------------------------
# 4. 校验依赖
# ---------------------------------------------------------------------------
Write-Step "4/9 校验依赖"
$importCheck = "import torch, flask, sounddevice, pretty_midi, safetensors, websockets; print('OK')"
& $venvPython -c $importCheck 2>$null | Out-Null
$depsOk = ($LASTEXITCODE -eq 0)
if (-not $depsOk) {
    Write-Info "依赖不完整，执行 pip install -r requirements.txt ..."
    & $venvPython -m pip install --disable-pip-version-check -r $requirementsPath
    if ($LASTEXITCODE -ne 0) {
        throw "pip install 失败（退出码 $LASTEXITCODE）。请检查网络或手动安装 requirements.txt。"
    }
    & $venvPython -c $importCheck 2>$null | Out-Null
    $depsOk = ($LASTEXITCODE -eq 0)
}
if (-not $depsOk) {
    throw "依赖校验失败：torch / flask / sounddevice / pretty_midi / safetensors / websockets 未能全部导入。"
}
Write-Info "依赖校验通过：torch, flask, sounddevice, pretty_midi, safetensors, websockets"

# ---------------------------------------------------------------------------
# 5. 写 JazzAmbient.cmd
# ---------------------------------------------------------------------------
Write-Step "5/9 生成启动脚本 JazzAmbient.cmd"
$cmdPath = Join-Path $InstallDir "JazzAmbient.cmd"
$cmdLines = @(
    "@echo off",
    "setlocal",
    "set ""ROOT=%~dp0""",
    "set ""PYTHONIOENCODING=utf-8""",
    "set ""PYTHONUTF8=1""",
    "set ""FLUIDSYNTH_EXE=%ROOT%tools\fluidsynth\fluidsynth.exe""",
    "set ""JAZZAMB_SOUNDFONT=%ROOT%soundfonts\GeneralUser-GS.sf2""",
    "set ""PY=%ROOT%.venv\Scripts\python.exe""",
    "if not exist ""%PY%"" set ""PY=python""",
    "cd /d ""%ROOT%""",
    "if ""%~1""=="""" (",
    "    ""%PY%"" ""%ROOT%studio.py"" --anchor none",
    ") else (",
    "    ""%PY%"" ""%ROOT%serve.py"" %*",
    ")",
    "endlocal"
)
$cmdText = ($cmdLines -join "`r`n") + "`r`n"
[System.IO.File]::WriteAllText($cmdPath, $cmdText, [System.Text.Encoding]::ASCII)
Write-Info "已生成: $cmdPath"

# 复制卸载脚本 / 依赖清单 / 说明文档到安装目录
foreach ($name in @("Uninstall.ps1", "requirements.txt", "README_INSTALL.md")) {
    $src = Join-Path $scriptRoot $name
    if (Test-Path $src) {
        Copy-Item -Path $src -Destination (Join-Path $InstallDir $name) -Force
    }
}
if (-not (Test-Path (Join-Path $InstallDir "Uninstall.ps1"))) {
    throw "安装包不完整：缺少 Uninstall.ps1"
}
Write-Info "Uninstall.ps1 / requirements.txt / README_INSTALL.md 已复制"

# ---------------------------------------------------------------------------
# 6. 创建快捷方式
# ---------------------------------------------------------------------------
Write-Step "6/9 创建开始菜单与桌面快捷方式"
$startMenuDir = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs"
$startMenuLink = Join-Path $startMenuDir "JazzAmbient.lnk"
$desktopDir = [Environment]::GetFolderPath("Desktop")
$desktopLink = Join-Path $desktopDir "JazzAmbient.lnk"
New-AppShortcut -LinkPath $startMenuLink -TargetPath $cmdPath -WorkingDirectory $InstallDir
New-AppShortcut -LinkPath $desktopLink -TargetPath $cmdPath -WorkingDirectory $InstallDir
Write-Info ("开始菜单: " + $startMenuLink)
Write-Info ("桌面    : " + $desktopLink)

# ---------------------------------------------------------------------------
# 7. 写卸载注册表项
# ---------------------------------------------------------------------------
Write-Step "7/9 写入卸载注册表项"
$uninstallKey = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\JazzAmbient"
if (-not (Test-Path $uninstallKey)) { New-Item -Path $uninstallKey -Force | Out-Null }
$estimatedKb = [int][math]::Ceiling((Get-TreeSizeBytes -Path $InstallDir) / 1KB)
Set-ItemProperty -Path $uninstallKey -Name "DisplayName" -Value "JazzAmbient 合成引擎" -Force
Set-ItemProperty -Path $uninstallKey -Name "DisplayVersion" -Value "7.1" -Force
Set-ItemProperty -Path $uninstallKey -Name "Publisher" -Value "JazzAmbient" -Force
Set-ItemProperty -Path $uninstallKey -Name "InstallLocation" -Value $InstallDir -Force
Set-ItemProperty -Path $uninstallKey -Name "UninstallString" -Value ('powershell.exe -NoProfile -ExecutionPolicy Bypass -File "' + (Join-Path $InstallDir "Uninstall.ps1") + '"') -Force
Set-ItemProperty -Path $uninstallKey -Name "DisplayIcon" -Value "$env:SystemRoot\System32\shell32.dll,138" -Force
New-ItemProperty -Path $uninstallKey -Name "EstimatedSize" -Value $estimatedKb -PropertyType DWord -Force | Out-Null
New-ItemProperty -Path $uninstallKey -Name "NoModify" -Value 1 -PropertyType DWord -Force | Out-Null
New-ItemProperty -Path $uninstallKey -Name "NoRepair" -Value 1 -PropertyType DWord -Force | Out-Null
Write-Info "已写入: $uninstallKey"

# ---------------------------------------------------------------------------
# 8. 安装摘要
# ---------------------------------------------------------------------------
Write-Step "8/9 安装摘要"
$installBytes = Get-TreeSizeBytes -Path $InstallDir
Write-Host ""
Write-Host "安装完成!" -ForegroundColor Green
Write-Host ("  安装目录   : " + $InstallDir)
Write-Host ("  占用空间   : " + [math]::Round($installBytes / 1MB, 1) + " MB")
Write-Host ("  Python     : " + $pythonExePath + " (" + $pythonInfo.major + "." + $pythonInfo.minor + "." + $pythonInfo.micro + ")")
Write-Host ("  启动脚本   : " + $cmdPath)
Write-Host ("  开始菜单   : " + $startMenuLink)
Write-Host ("  桌面快捷   : " + $desktopLink)
Write-Host ("  卸载注册表 : " + $uninstallKey)
Write-Host ""
Write-Host "启动方式：" -ForegroundColor Cyan
Write-Host "  1. 双击桌面/开始菜单的 JazzAmbient 快捷方式；"
Write-Host "  2. 或双击安装目录下的 JazzAmbient.cmd；"
Write-Host "  3. 浏览器打开 http://127.0.0.1:5400（默认端口）。"
Write-Host ""
Write-Host "临时端口测试（不占用默认 5400）：" -ForegroundColor Cyan
Write-Host ('  "' + $cmdPath + '" --port 5498 --no-audio')
Write-Host ""
Write-Host "卸载方式：" -ForegroundColor Cyan
Write-Host ('  powershell -ExecutionPolicy Bypass -File "' + (Join-Path $InstallDir "Uninstall.ps1") + '"')
Write-Host ""

# ---------------------------------------------------------------------------
# 9. 完成
# ---------------------------------------------------------------------------
Write-Step "9/9 完成"
exit 0
