# JazzAmbient v7.1 安装说明

JazzAmbient 是一个本地运行的爵士氛围音乐合成引擎：内置 446MB MIDI 生成模型、FluidSynth 音源与 30MB SoundFont，启动后在浏览器里打开 WebUI 即可试听和调参。

## 一、系统要求

| 项目 | 要求 |
| --- | --- |
| 操作系统 | Windows 10 / 11，64 位 |
| Python | **3.10 或更高版本（64 位）**，建议 Python 3.10.11 |
| 内存 | 至少 8 GB（模型推理建议 16 GB） |
| 磁盘 | 安装目录至少 **2 GB**（含 446MB 模型）；运行时缓存另计 |
| 声卡 | 任意 Windows 可用输出设备；没有声卡也能用 `--no-audio` 空跑 |
| 浏览器 | Chrome / Edge / Firefox 等现代浏览器 |

安装器会创建 `--system-site-packages` 虚拟环境，优先复用本机已安装的 PyTorch 等大依赖；只有缺失时才通过 pip 安装 `requirements.txt`。

## 二、安装步骤

1. 把 `JazzAmbient-Setup-v7.1.zip` 解压到任意目录（例如 `D:\Downloads\JazzAmbient-Setup-v7.1`）。
2. 进入解压后的目录，右键 `Install.ps1` → **使用 PowerShell 运行**。
   如果系统阻止脚本，打开 PowerShell 执行：
   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File .\Install.ps1
   ```
3. 安装器会自动完成：
   - 检测 Python 3.10+（64 位）；
   - 复制程序、模型、SoundFont、FluidSynth 到安装目录；
   - 创建虚拟环境并校验依赖；
   - 创建开始菜单和桌面快捷方式；
   - 写入 Windows「应用和功能」卸载项。
4. 安装完成后按提示双击快捷方式启动。

默认安装目录：`%LOCALAPPDATA%\JazzAmbient`（例如 `C:\Users\你的用户名\AppData\Local\JazzAmbient`）。

自定义目录：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\Install.ps1 -InstallDir "D:\JazzAmbient"
```

跳过模型复制（本机已有模型，用目录联接引用）：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\Install.ps1 -NoModel
```

> `-NoModel` 会优先使用环境变量 `JAZZAMB_MODEL_SOURCE` 指向的模型目录，否则尝试 `F:\Audio\jazzamb-v3\models\midi-model-tv2o-medium`。正式分发请使用完整安装包（含模型）。

## 三、启动方式

- **方式一**：双击桌面「JazzAmbient」快捷方式，或开始菜单 → JazzAmbient。
- **方式二**：双击安装目录下的 `JazzAmbient.cmd`。
- 启动后浏览器打开：<http://127.0.0.1:5400>

`JazzAmbient.cmd` 默认调用 `studio.py --anchor none`，同时启动：
- 5400：合成引擎 + WebUI；
- 5401：手机动机输入服务（手机浏览器访问 `http://电脑IP:5401/mobile`）。

临时端口 / 无声卡测试（不占用默认 5400）：

```powershell
"C:\Users\你的用户名\AppData\Local\JazzAmbient\JazzAmbient.cmd" --port 5498 --no-audio
```

此时打开 <http://127.0.0.1:5498>；`--no-audio` 用等速空泵代替声卡输出，适合远程验证。

## 四、卸载方式

- **方式一**：Windows 设置 → 应用 → 已安装的应用 → 搜索「JazzAmbient」→ 卸载。
- **方式二**：PowerShell 执行：
  ```powershell
  powershell -NoProfile -ExecutionPolicy Bypass -File "$env:LOCALAPPDATA\JazzAmbient\Uninstall.ps1"
  ```
- 默认**保留** `data\`（用户动机、缓存、生成片段等）；要彻底删除：
  ```powershell
  powershell -NoProfile -ExecutionPolicy Bypass -File "$env:LOCALAPPDATA\JazzAmbient\Uninstall.ps1" -Purge
  ```
- 卸载器只停止命令行包含安装目录（或 JazzAmbient 产品路径）的 Python 进程，不会按进程名误杀其他 Python 程序。

## 五、常见问题

### 1. 端口 5400 / 5401 被占用

说明已经有一份 JazzAmbient 在运行，或者别的程序占用了端口。先查占用：

```powershell
Get-NetTCPConnection -LocalPort 5400,5401 -State Listen | Select-Object LocalPort,OwningProcess
Get-CimInstance Win32_Process -Filter "ProcessId=<PID>" | Select-Object ProcessId,CommandLine
```

确认是旧 JazzAmbient 后，用安装目录的 `studio.py --stop` 或任务管理器结束它；不要盲目结束其他 Python 进程。
也可以临时换端口验证：

```powershell
JazzAmbient.cmd --port 5498 --no-audio
```

### 2. 没有声音 / 选错声卡

- 确认 Windows 默认播放设备正确，且未被其他独占模式程序占用。
- 启动日志会打印实际使用的输出设备；可在 WebUI 的机架面板检查各通道 gain / mute。
- 无声卡或远程桌面环境，用 `--no-audio` 先验证引擎与 WebUI 是否正常。

### 3. 模型路径 / 模型缺失

- 完整安装包的模型位于：`<安装目录>\models\midi-model-tv2o-medium\model.safetensors`（约 446MB）。
- 启动日志出现 `模型加载` 相关错误时，检查该文件是否存在、大小是否正确。
- 使用 `-NoModel` 安装时，可用目录联接指向已有模型：
  ```powershell
  New-Item -ItemType Junction -Path "$env:LOCALAPPDATA\JazzAmbient\models\midi-model-tv2o-medium" -Target "D:\models\midi-model-tv2o-medium"
  ```
- 也可设置环境变量 `JAZZAMB_MODEL_SOURCE` 后重新运行 `Install.ps1 -NoModel`。

### 4. 依赖安装失败

安装器会先复用系统 Python 的 site-packages。若 pip 安装失败，检查网络/代理，或手动执行：

```powershell
& "$env:LOCALAPPDATA\JazzAmbient\.venv\Scripts\python.exe" -m pip install -r "$env:LOCALAPPDATA\JazzAmbient\requirements.txt"
```

### 5. 首次启动较慢

首次启动需要加载 446MB 模型并预渲染整曲 stem（约 10~20 秒模型加载，整曲生成可能 1~2 分钟，视 CPU/GPU 而定）。之后会命中 `data\cache\stems` 缓存，启动明显加快。

### 6. 数据与升级

重复运行 `Install.ps1` 即为升级安装：程序文件覆盖更新，`data\` 会先备份为 `data_backup_<时间戳>` 再保留原数据，快捷方式和注册表项不会重复创建。

## 六、安装包内容

```
JazzAmbient-Setup-v7.1.zip
├─ app\                         # 应用负载
│  ├─ serve.py / motif_server.py / studio.py / run.py
│  ├─ jazzamb\ / web\ / scripts\（verify_* 自检脚本）
│  ├─ models\midi-model-tv2o-medium\   # 446MB 模型
│  ├─ soundfonts\GeneralUser-GS.sf2    # 约 30MB
│  ├─ tools\fluidsynth\                # FluidSynth 及 DLL
│  ├─ data\                            # 空目录骨架（cache/stems、motifs、segments）
│  └─ VERSION.txt
├─ Install.ps1
├─ Uninstall.ps1
├─ requirements.txt
└─ README_INSTALL.md
```
