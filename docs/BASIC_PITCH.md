# Basic Pitch · 哼唱 → 动机（音频转写）

> 上游：[spotify/basic-pitch](https://github.com/spotify/basic-pitch)（Copyright 2022 Spotify AB，Apache-2.0）
> 版本：basic-pitch 0.4.0 · 实现：2026-12-26

## 为什么接它

JazzAmbient 的「演奏」屏原来有三种输入：旋律（钢琴键盘）、律动（鼓垫）、姿态（手机晃动）。
**basic-pitch 加了第四种「哼唱」**——不会弹琴也能参与：哼一段 / 选一段 3~10 秒的录音，
Basic Pitch 把音频听成音符 → 压成单声部主旋律 → 作为用户动机交给乐队。

- 音频全在本机处理（不上传云端）；模型是 230 KB 的 ONNX 文件，随 pip 包自带
- 首次转写（含模型加载）约 2 秒，之后 ~0.04 秒（模块级模型缓存）

## 依赖与安装

```
pip install basic-pitch==0.4.0
```

Windows + Python 3.10 走 ONNX Runtime（`onnxruntime==1.23.2`，装包自动带），不需要 TensorFlow。
`pip install basic-pitch` 还会带 `librosa / mir_eval / pretty_midi / scipy / scikit-learn / numba /
resampy / soxr / soundfile` 等（全部是新装，没有改动原有 numpy / scipy / torch）。
模型文件在 `basic_pitch/saved_models/icassp_2022/nmp.onnx`（`basic_pitch.ICASSP_2022_MODEL_PATH`）。

`packaging/requirements.txt` 已补进：`basic-pitch==0.4.0`、`onnxruntime==1.23.2`。

## 三层管线（`jazzamb/engine/audio_motif.py`）

```
audio file
  │  transcribe_notes(path, onset_threshold=.5, frame_threshold=.3,
  │                   minimum_note_length_ms=100)
  │   → basic_pitch.inference.predict → [{start, end, pitch, amplitude}, ...]   （多音、按 start 排序）
  ▼
melody_from_notes(notes, bpm=112, max_notes=16)
  │   · 音域收紧 48–88（C3–E6）；按 start 聚簇（≤0.08s 同组），每组取最高音（top voice）
  │   · 顶线候选 amplitude 相对门限 0.60×峰值（且 ≥0.10）→ 去泛音鬼影
  │   · 秒→拍：(start-first)*bpm/60，量化 0.25 拍（1/16），首音 start_beat=0
  │   · 输出结构 == motif_server current.json 的 melody 结构
  ▼
audio_to_melody(path, bpm=112, max_notes=16) -> {"ok", "note_count", "melody", "meta", "error"}
```

`melody` 字段：`notes[{pitch, velocity, start_beat, duration_beats, channel, source:"basic-pitch"}]`,
`pitch_sequence`, `intervals`, `rhythm`, `contour`, `note_count`, `bars`, `range`, `velocity_mean`。
`meta`: `engine:"basic_pitch"`, `model:"icassp_2022/nmp.onnx"`, `raw_note_count`, `duration_sec`,
`elapsed_sec`, `bpm`, `quantize:"1/16"`。

**懒导入**：`import jazzamb.engine.audio_motif` 0.03s，不会 import basic_pitch；真正调用才 import。
模型单例缓存 `_MODEL`（`basic_pitch.inference.Model`），`_MODEL_LOCK` 防并发重复加载。

CLI：`python -m jazzamb.engine.audio_motif path\to\audio.wav --bpm 112 --max-notes 16`

## 服务端接线

### `serve.py`：`POST /api/motif/from-audio`
- **multipart** 字段 `audio`（player 主路径）+ 可选 form `bpm`；或 JSON `{"path": "...", "bpm": 112}`
  （测试用，只允许 workspace 内文件）。
- 保存到 `data/audio_uploads/uav_<uuid8>.<ext>`（白名单 .wav/.mp3/.flac/.ogg/.m4a/.aiff/.aif，上限 20MB）。
- 调 `audio_to_melody` → `_motif_ws_send({"type": "audio_melody", "notes": [...]})` → 5401 MotifStore。
- 200 返回：`{"ok":true,"note_count":8,"pitch_sequence":[...],"intervals":[...],"contour":"arch",
  "bars":2,"bpm":112,"message":"已听出 8 个音"}`；失败 `{"ok":false,"error":"..."}` + 400/503。
- `/api/motif/status` 新增 `audio_available: bool`（basic-pitch 是否可用）。

### `motif_server.py`：新的 `audio_melody` 消息
- `MotifStore.handle`：`elif mtype == "audio_melody": self._audio_melody(msg)` → 末尾 `_touch()` 重建。
- `_audio_melody(msg)`：逐条归一化后 **整体替换** `self.melody_notes`（不是 append），
  `active_notes.clear()`，`input_mode = "melody"`。之后和键盘 melody 一样走 `commit` 快照。

## 播放器 UI（`web/templates/player.html`）

「演奏」屏 `#modeSeg` 第 4 个按钮 **哼唱**（`data-mode="audio"`）→ `#areaAudio`：
说明文字 + `<input type=file id=audioFile accept="audio/*,.wav,...">` + `开始识别`（`#btnAudioRecognize`）
+ `#audioResult`（aria-live）。点了之后 `FormData(audio, bpm) → POST /api/motif/from-audio`，
成功显示 `听出 8 个音 · C4 E4 G4 C5 …`、`state.hasContent=true`、`交给乐队` 可点。

## Demo（`docs/demo/`）

静态演示没有后端：`mock.js` 里加 `POST /api/motif/from-audio` 路由：
返回同一个 8 音样例（`pitch_sequence [60,64,67,72,71,67,64,60]`, `contour arch`, `bars 2`），
并把 `motif.notes` 替换成这 8 个音（与 motif_server 的 `_audio_melody` 同语义）。
样例数据在 `docs/demo/basic_pitch_demo.json`，样例音频 `docs/demo/audio/basic_pitch_demo.wav`。
`docs/demo/index.html` 由 `scripts/sync_player_demo.py` 从 `web/templates/player.html` 同步。

## 验收

| 脚本 | 结果 |
|---|---|
| `python scripts/verify_audio_motif.py` | 25/25 PASS —— 8 音旋律还原 8/8（LCS 100%，raw 11 → topline 8）；静音 / 空文件 / polyphonic top-line / 懒导入 |
| `python scripts/verify_audio_motif_wire.py` | 63/63 PASS —— MotifStore audio_melody 派生字段 / 整体替换 / commit 快照 / Flask 路由 test_client 真 multipart |
| `python scripts/verify_audio_demo.py` | demo mock 路由 / 样例数据 / 同步检查 |
| `python scripts/verify_motif_semantics.py` | 42/42 PASS（旧回归） |

实测：`data/segments/pipeline/seg_0107.wav`（3.6s 全乐队）→ 36 个音；第一次 25.7s 含模型加载，
之后 0.1~2s（模型缓存后 0.04s）。
已知限制：basic-pitch 自己不做「主旋律」判断；我们的 top-line 启发式（最高音/幅度门限）
在干净的单声部哼唱上最好用，和弦厚的混音只能取到顶层线作参考；`max_notes` 默认 16。
