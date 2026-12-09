#requires -Version 5.1
<#
.SYNOPSIS
    JazzAmbient v7.1 Windows 安装包构建脚本。

.DESCRIPTION
    1. 在 dist\stage\JazzAmbient\ 生成完整的应用暂存目录；
    2. 组装安装包目录（app\ + Install.ps1 + Uninstall.ps1 + requirements.txt + README_INSTALL.md）；
    3. 打包为 dist\JazzAmbient-Setup-v7.1.zip，并打印 stage / zip 体积与耗时。

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File .\packaging\Build.ps1
    powershell -NoProfile -ExecutionPolicy Bypass -File .\packaging\Build.ps1 -SkipModel
#>
[CmdletBinding()]
param(
    [string]$Version = "7.1",
    [switch]$SkipModel
)

$ErrorActionPreference = "Stop"
$buildStart = Get-Date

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
    if (-not (Test-Path $Path)) { return 0 }
    $sum = (Get-ChildItem -Path $Path -Recurse -File -Force -ErrorAction SilentlyContinue |
            Measure-Object -Property Length -Sum).Sum
    if ($null -eq $sum) { return 0 }
    return [int64]$sum
}

function Format-Size {
    param([int64]$Bytes)
    if ($Bytes -ge 1GB) { return ("{0:N2} GB" -f ($Bytes / 1GB)) }
    if ($Bytes -ge 1MB) { return ("{0:N1} MB" -f ($Bytes / 1MB)) }
    return ("{0:N0} KB" -f ($Bytes / 1KB))
}

function Copy-Tree {
    <#
        用 robocopy 复制目录：/E 含子目录（含空目录），不删除目标端多余文件。
        排除项用 robocopy 通配符传入。
    #>
    param(
        [Parameter(Mandatory = $true)][string]$Source,
        [Parameter(Mandatory = $true)][string]$Destination,
        [string[]]$ExcludeDirs = @(),
        [string[]]$ExcludeFiles = @()
    )
    if (-not (Test-Path $Source)) {
        throw "复制源不存在: $Source"
    }
    New-Item -ItemType Directory -Path $Destination -Force | Out-Null
    $robocopyArgs = @(
        $Source, $Destination,
        "/E", "/R:1", "/W:1", "/NFL", "/NDL", "/NJH", "/NJS", "/NP"
    )
    if ($ExcludeDirs.Count -gt 0) {
        $robocopyArgs += "/XD"
        $robocopyArgs += $ExcludeDirs
    }
    if ($ExcludeFiles.Count -gt 0) {
        $robocopyArgs += "/XF"
        $robocopyArgs += $ExcludeFiles
    }
    & robocopy.exe @robocopyArgs | Out-Null
    $rc = $LASTEXITCODE
    if ($rc -ge 8) {
        throw "robocopy 失败（退出码 $rc）: $Source -> $Destination"
    }
    $global:LASTEXITCODE = 0
}

# ---------------------------------------------------------------------------
# 0. 路径与前置检查
# ---------------------------------------------------------------------------
$scriptRoot = $PSScriptRoot
$root = Split-Path -Parent $scriptRoot
$distDir = Join-Path $root "dist"
$stageRoot = Join-Path $distDir "stage"
$stageDir = Join-Path $stageRoot "JazzAmbient"
$packageDir = Join-Path $stageRoot "package"
$zipPath = Join-Path $distDir ("JazzAmbient-Setup-v" + $Version + ".zip")

Write-Step "JazzAmbient v$Version 安装包构建"
Write-Info "项目根目录 : $root"
Write-Info "暂存目录   : $stageDir"
Write-Info "输出 ZIP   : $zipPath"

$requiredFiles = @("serve.py", "motif_server.py", "studio.py", "run.py", "desktop_app.py", "trial_boot.py")
foreach ($name in $requiredFiles) {
    $full = Join-Path $root $name
    if (-not (Test-Path $full)) { throw "缺少必需源码文件: $full" }
}
foreach ($name in @("Install.ps1", "Uninstall.ps1", "requirements.txt", "README_INSTALL.md")) {
    $full = Join-Path $scriptRoot $name
    if (-not (Test-Path $full)) { throw "缺少打包文件: $full" }
}

if (-not (Test-Path $distDir)) { New-Item -ItemType Directory -Path $distDir -Force | Out-Null }
if (Test-Path $stageRoot) { Remove-Item -Path $stageRoot -Recurse -Force }
New-Item -ItemType Directory -Path $stageDir -Force | Out-Null

# ---------------------------------------------------------------------------
# 1. 复制源码
# ---------------------------------------------------------------------------
Write-Step "1/7 复制源码"
foreach ($name in $requiredFiles) {
    Copy-Item -Path (Join-Path $root $name) -Destination (Join-Path $stageDir $name) -Force
    Write-Info "$name"
}

Copy-Tree -Source (Join-Path $root "jazzamb") -Destination (Join-Path $stageDir "jazzamb") `
    -ExcludeDirs @("__pycache__") -ExcludeFiles @("*.pyc", "*.pyo")
Write-Info "jazzamb\"

Copy-Tree -Source (Join-Path $root "web") -Destination (Join-Path $stageDir "web") `
    -ExcludeDirs @("__pycache__", ".runtime", "m3-build") -ExcludeFiles @("*.pyc", "*.pyo")
Write-Info "web\（不含 .runtime 历史状态）"

$scriptsDest = Join-Path $stageDir "scripts"
New-Item -ItemType Directory -Path $scriptsDest -Force | Out-Null
$verifyScripts = Get-ChildItem -Path (Join-Path $root "scripts") -Filter "verify_*.py" -File -ErrorAction SilentlyContinue
foreach ($item in $verifyScripts) {
    Copy-Item -Path $item.FullName -Destination (Join-Path $scriptsDest $item.Name) -Force
}
Write-Info ("scripts\（仅 verify_*.py，共 " + $verifyScripts.Count + " 个，便于用户自检）")

# midi-model 推理源码（transformer_backend.py 会从 tools\midi-model-src\midi-model-main 导入）
$midiSrc = Join-Path $root "tools\midi-model-src\midi-model-main"
if (-not (Test-Path $midiSrc)) {
    throw "缺少 midi-model 推理源码: $midiSrc"
}
Copy-Tree -Source $midiSrc -Destination (Join-Path $stageDir "tools\midi-model-src\midi-model-main") `
    -ExcludeDirs @("__pycache__") -ExcludeFiles @("*.pyc", "*.pyo", "*.ipynb")
Write-Info "tools\midi-model-src\midi-model-main\（模型推理必需）"

# ---------------------------------------------------------------------------
# 2. 复制模型权重（446MB）
# ---------------------------------------------------------------------------
Write-Step "2/7 复制模型权重"
$modelSrc = Join-Path $root "models\midi-model-tv2o-medium"
$modelDest = Join-Path $stageDir "models\midi-model-tv2o-medium"
if ($SkipModel) {
    Write-Info "-SkipModel 已指定：跳过模型复制"
} else {
    if (-not (Test-Path (Join-Path $modelSrc "model.safetensors"))) {
        throw "缺少模型权重: $(Join-Path $modelSrc 'model.safetensors')"
    }
    Copy-Tree -Source $modelSrc -Destination $modelDest
    $modelBytes = Get-TreeSizeBytes -Path $modelDest
    Write-Info ("models\midi-model-tv2o-medium\ : " + (Format-Size $modelBytes))
}

# ---------------------------------------------------------------------------
# 3. 复制 SoundFont 与 FluidSynth
# ---------------------------------------------------------------------------
Write-Step "3/7 复制 SoundFont 与 FluidSynth"
$soundfontSrc = "F:\Audio\jazz-prototype\soundfonts\GeneralUser-GS.sf2"
$soundfontDest = Join-Path $stageDir "soundfonts"
if (Test-Path $soundfontSrc) {
    New-Item -ItemType Directory -Path $soundfontDest -Force | Out-Null
    Copy-Item -Path $soundfontSrc -Destination (Join-Path $soundfontDest "GeneralUser-GS.sf2") -Force
    Write-Info ("soundfonts\GeneralUser-GS.sf2 : " + (Format-Size (Get-Item $soundfontSrc).Length))
} else {
    Write-Warning "SoundFont 不存在，已跳过: $soundfontSrc"
    Write-Info "soundfonts\ : 跳过（源文件不存在）"
}

$fluidSrc = "F:\Audio\jazz-prototype\tools\fluidsynth\bin"
$fluidDest = Join-Path $stageDir "tools\fluidsynth"
if (-not (Test-Path (Join-Path $fluidSrc "fluidsynth.exe"))) {
    throw "缺少 FluidSynth: $(Join-Path $fluidSrc 'fluidsynth.exe')"
}
Copy-Tree -Source $fluidSrc -Destination $fluidDest -ExcludeFiles @("*.pdb")
$fluidBytes = Get-TreeSizeBytes -Path $fluidDest
Write-Info ("tools\fluidsynth\ : " + (Format-Size $fluidBytes))

# ---------------------------------------------------------------------------
# 4. 创建 data 目录骨架（不携带 3.5GB 历史产物）
# ---------------------------------------------------------------------------
Write-Step "4/7 创建 data 目录骨架"
$dataDirs = @("data\cache\stems", "data\motifs", "data\segments")
foreach ($rel in $dataDirs) {
    $dir = Join-Path $stageDir $rel
    New-Item -ItemType Directory -Path $dir -Force | Out-Null
    [System.IO.File]::WriteAllText((Join-Path $dir ".gitkeep"), "")
    Write-Info "$rel\（空目录 + .gitkeep）"
}

# ---------------------------------------------------------------------------
# 5. 写 VERSION.txt
# ---------------------------------------------------------------------------
Write-Step "5/7 写 VERSION.txt"
$gitCommit = "unknown"
$gitBranch = "unknown"
try {
    $gitCommit = (& git.exe -C $root rev-parse HEAD 2>$null | Select-Object -First 1)
    if ([string]::IsNullOrWhiteSpace($gitCommit)) { $gitCommit = "unknown" } else { $gitCommit = $gitCommit.Trim() }
    $gitBranch = (& git.exe -C $root rev-parse --abbrev-ref HEAD 2>$null | Select-Object -First 1)
    if ([string]::IsNullOrWhiteSpace($gitBranch)) { $gitBranch = "unknown" } else { $gitBranch = $gitBranch.Trim() }
} catch {
    $gitCommit = "unknown"
    $gitBranch = "unknown"
}
$buildTime = Get-Date -Format "yyyy-MM-dd HH:mm:ss zzz"
$pythonVersion = "unknown"
try {
    $pythonVersion = (& python.exe --version 2>&1 | Select-Object -First 1)
} catch { }
$versionText = @(
    "JazzAmbient 合成引擎",
    "版本: v$Version",
    "构建时间: $buildTime",
    "Git commit: $gitCommit",
    "Git branch: $gitBranch",
    "构建机 Python: $pythonVersion"
) -join [Environment]::NewLine
Set-Content -Path (Join-Path $stageDir "VERSION.txt") -Value $versionText -Encoding UTF8
Write-Info "VERSION.txt : v$Version / $gitCommit"

# ---------------------------------------------------------------------------
# 6. 组装 package 并压缩
# ---------------------------------------------------------------------------
Write-Step "6/7 组装安装包并压缩"
$stageBytes = Get-TreeSizeBytes -Path $stageDir
Write-Info ("stage 体积: " + (Format-Size $stageBytes) + " (" + $stageBytes + " bytes)")
if ($stageBytes -gt 2GB) {
    Write-Warning "stage 超过 2GB，Compress-Archive 可能失败，自动改用 tar -a -c -f"
}

if (Test-Path $packageDir) { Remove-Item -Path $packageDir -Recurse -Force }
New-Item -ItemType Directory -Path $packageDir -Force | Out-Null

$movedToPackage = $false
$zipSw = [System.Diagnostics.Stopwatch]::StartNew()
try {
    Move-Item -Path $stageDir -Destination (Join-Path $packageDir "app")
    $movedToPackage = $true
    foreach ($name in @("Install.ps1", "Uninstall.ps1", "requirements.txt", "README_INSTALL.md")) {
        Copy-Item -Path (Join-Path $scriptRoot $name) -Destination (Join-Path $packageDir $name) -Force
    }

    if (Test-Path $zipPath) { Remove-Item -Path $zipPath -Force }
    $useTar = ($stageBytes -gt 2GB)
    if (-not $useTar) {
        try {
            Compress-Archive -Path (Join-Path $packageDir "*") -DestinationPath $zipPath -CompressionLevel Optimal -Force
        } catch {
            Write-Warning ("Compress-Archive 失败：" + $_.Exception.Message + "，改用 tar")
            $useTar = $true
        }
    }
    if ($useTar) {
        & tar.exe -a -c -f $zipPath -C $packageDir .
        if ($LASTEXITCODE -ne 0) { throw "tar 打包失败（退出码 $LASTEXITCODE）" }
    }
} finally {
    $zipSw.Stop()
    if ($movedToPackage -and (Test-Path (Join-Path $packageDir "app")) -and -not (Test-Path $stageDir)) {
        Move-Item -Path (Join-Path $packageDir "app") -Destination $stageDir
    }
}

if (-not (Test-Path $zipPath)) { throw "ZIP 未生成: $zipPath" }
$zipBytes = (Get-Item $zipPath).Length
Write-Info ("ZIP 体积  : " + (Format-Size $zipBytes) + " (" + $zipBytes + " bytes)")

# ---------------------------------------------------------------------------
# 7. 汇总
# ---------------------------------------------------------------------------
Write-Step "7/7 构建完成"
$totalElapsed = (Get-Date) - $buildStart
$stageElapsed = $zipSw.Elapsed
Write-Host ""
Write-Host "构建成功!" -ForegroundColor Green
Write-Host ("  版本        : v" + $Version)
Write-Host ("  Stage 目录  : " + $stageDir)
Write-Host ("  Stage 体积  : " + (Format-Size $stageBytes) + " (" + $stageBytes + " bytes)")
Write-Host ("  ZIP 文件    : " + $zipPath)
Write-Host ("  ZIP 体积    : " + (Format-Size $zipBytes) + " (" + $zipBytes + " bytes)")
Write-Host ("  压缩耗时    : " + ("{0:mm\:ss\.fff}" -f $stageElapsed))
Write-Host ("  总耗时      : " + ("{0:mm\:ss\.fff}" -f $totalElapsed))
Write-Host ""
Write-Host "Stage 顶层内容:" -ForegroundColor Cyan
Get-ChildItem -Path $stageDir -Force | Sort-Object Name | ForEach-Object {
    if ($_.PSIsContainer) {
        $size = Get-TreeSizeBytes -Path $_.FullName
        Write-Host ("  [DIR]  " + $_.Name.PadRight(14) + (Format-Size $size))
    } else {
        Write-Host ("  [FILE] " + $_.Name.PadRight(14) + (Format-Size $_.Length))
    }
}

exit 0
