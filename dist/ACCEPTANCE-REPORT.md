# JazzAmbient v7.1 安装包验收报告

生成时间：2026-12-02 18:25（Asia/Shanghai）
项目目录：`F:\Audio\jazzamb-v3`

## 1. 构建结果

- 暂存目录：`dist\stage\JazzAmbient`
- 暂存体积：**487.2 MB（510,892,169 字节）**
- 安装包：`dist\JazzAmbient-Setup-v7.1.zip`
- ZIP 体积：**374.4 MB（392,567,840 字节）**
- ZIP SHA256：`2C8F21748410F282AC9BDD16D314F5914719BC4477C6D50BDA3F610997C4B5A9`
- 压缩耗时：00:12.224（最终构建）
- 总耗时：00:13.013

暂存目录顶层：

```
data\ jazzamb\ models\ scripts\ soundfonts\ tools\ web\
serve.py motif_server.py studio.py run.py VERSION.txt
```

模型：`models\midi-model-tv2o-medium\model.safetensors` 446.0 MB
SoundFont：`soundfonts\GeneralUser-GS.sf2` 30.8 MB
FluidSynth：`tools\fluidsynth\` 8.9 MB
`data\`：仅 `cache\stems`、`motifs`、`segments` 三个空目录 + `.gitkeep`

## 2. 安装验证（%TEMP%\ja-install-test）

- Python：`C:\Users\ABE9\AppData\Local\Programs\Python\Python310\python.exe`（3.10.6，64-bit）
- 安装占用：505.4 MB
- 顶层：`.venv`、`data`、`jazzamb`、`models`、`scripts`、`soundfonts`、`tools`、`web`、`serve.py`、`motif_server.py`、`studio.py`、`run.py`、`JazzAmbient.cmd`、`Uninstall.ps1`、`requirements.txt`、`README_INSTALL.md`、`VERSION.txt`
- 模型文件存在：`models\midi-model-tv2o-medium\model.safetensors`（446 MB）
- 开始菜单快捷方式：`C:\Users\ABE9\AppData\Roaming\Microsoft\Windows\Start Menu\Programs\JazzAmbient.lnk` ✔
- 桌面快捷方式：`C:\Users\ABE9\OneDrive\桌面\JazzAmbient.lnk` ✔
- 注册表：`HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\JazzAmbient` ✔
- venv `pyvenv.cfg`：`include-system-site-packages = true`
- 依赖导入：`torch 2.14.1+cu130`、`flask 3.1.3`、`sounddevice 0.5.6`、`pretty_midi 0.2.11.post0`、`safetensors 0.8.0`、`websockets 16.1.1`，全部 OK

## 3. 启动验证（临时端口 5498）

- 启动命令：`%TEMP%\ja-install-test\JazzAmbient.cmd --port 5498 --no-audio`
- 健康检查：`{"app":"jazzamb-webui","ok":true,"version":"3.0.0"}`
- 就绪耗时：约 **25–28 秒**（含模型加载 + 23 个 stem 首次生成）
- 引擎日志：`voice_sources: transformer 23/23 (100.0%)`
- 最后一次监听 PID：12328，已用 `taskkill /PID 12328 /F /T` 关闭，5498 端口已释放

## 4. 卸载验证

- 已分别验证：安装目录内 `Uninstall.ps1` 不传 `-InstallDir`（模拟注册表调用）与 `-InstallDir ... -Purge` 两种调用
- 安装目录存在：False
- 开始菜单快捷方式存在：False
- 桌面快捷方式存在：False
- 注册表项存在：False
- 另外验证默认保留模式：`Uninstall.ps1` 不传 `-Purge` 时程序文件删除、`data\` 及用户文件保留

## 5. 现有服务保护

全程未触碰 5400/5401：

| 端口 | 初始 PID | 最终 PID | 状态 |
| --- | --- | --- | --- |
| 5400 | 23636 | 23636 | `/api/health` OK |
| 5401 | 19252 | 19252 | 监听正常 |

`git diff -- serve.py motif_server.py studio.py run.py jazzamb web` 为空，源码零修改。

## 6. 补充说明

- `tools\midi-model-src\midi-model-main` 已随包携带：`jazzamb\engine\transformer_backend.py` 会从此目录 `import midi_model`，缺少会导致模型无法加载（原任务清单未列出，但属于运行时必需）。
- `requirements.txt` 在任务指定 7 个包之外补充了 `peft / transformers / tqdm / Pillow`：midi-model 源码直接 import 这些包，干净机器上缺一不可。
- `-NoModel` 已验证：可创建指向 `F:\Audio\jazzamb-v3\models\midi-model-tv2o-medium` 的目录联接，安装占用 59.4 MB，依赖校验通过。
