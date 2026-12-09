# -*- coding: utf-8 -*-
"""webdemo 在线化修正：MP3 输出、默认 32 小节、隔离用户动机、Header ASCII。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\webdemo\server.py")
s = p.read_text(encoding="utf-8")

# 1) 启动时隔离用户动机（服务器上没有"用户动机"这回事）
s = s.replace(
    'ROOT = Path(__file__).resolve().parents[1]',
    'ROOT = Path(__file__).resolve().parents[1]\n'
    '# 在线服务不读本机用户动机，避免演示结果被本地素材污染\n'
    'os.environ.setdefault("JAZZAMB_MOTIF_FILE", str(Path(__file__).parent / ".no_motif.json"))'
)

# 2) X-Meta 用 ASCII 转义，避免 latin-1 header 编码错误
s = s.replace('"X-Meta": json.dumps(meta, ensure_ascii=False)', '"X-Meta": json.dumps(meta, ensure_ascii=True)')

# 3) MP3 编码（有 ffmpeg 就用，没有就回退 WAV）
s = s.replace(
    'def generate(params: MusicalParams, bars: int = 72) -> Tuple[bytes, dict]:',
    '''def _to_mp3(wav_bytes: bytes, bitrate: str = "128k") -> bytes:
    """WAV → MP3（通过 ffmpeg 管道）。失败则抛异常，由调用方回退 WAV。"""
    import shutil
    import subprocess

    exe = os.environ.get("FFMPEG_EXE") or shutil.which("ffmpeg")
    if not exe:
        raise RuntimeError("ffmpeg not found")
    proc = subprocess.run(
        [exe, "-hide_banner", "-loglevel", "error", "-i", "pipe:0",
         "-codec:a", "libmp3lame", "-b:a", bitrate, "-f", "mp3", "pipe:1"],
        input=wav_bytes, capture_output=True, timeout=120,
    )
    if proc.returncode != 0 or not proc.stdout:
        raise RuntimeError(proc.stderr.decode("utf-8", "ignore")[:200])
    return proc.stdout


def generate(params: MusicalParams, bars: int = 72) -> Tuple[bytes, dict]:'''
)

# 4) 默认 32 小节
s = s.replace('    bars = int(payload.get("bars") or 72)', '    bars = int(payload.get("bars") or 32)')

# 5) 返回时编码 MP3
old_ret = '''        return Response(wav, mimetype="audio/wav",
                        headers={"X-Cache": "MISS", "X-Gen-Ms": str(meta["gen_ms"]),
                                 "X-Meta": json.dumps(meta, ensure_ascii=True)})'''
new_ret = '''        body, fmt = wav, "wav"
        if (payload.get("format") or "mp3").lower() != "wav":
            try:
                body = _to_mp3(wav)
                fmt = "mp3"
            except Exception as exc:
                print(f"[demo] MP3 编码失败，回退 WAV: {exc}", flush=True)
        meta["format"] = fmt
        meta["bytes"] = len(body)
        return Response(body, mimetype="audio/mpeg" if fmt == "mp3" else "audio/wav",
                        headers={"X-Cache": "MISS", "X-Gen-Ms": str(meta["gen_ms"]),
                                 "X-Format": fmt,
                                 "X-Meta": json.dumps(meta, ensure_ascii=True)})'''
assert old_ret in s
s = s.replace(old_ret, new_ret, 1)

# 6) 缓存也要按格式区分：key 加 format
s = s.replace('    key = f"{_key(params)}|{bars}"', '    fmt_req = (payload.get("format") or "mp3").lower()\n    key = f"{_key(params)}|{bars}|{fmt_req}"')

p.write_text(s, encoding="utf-8")
print("webdemo 在线化修正完成")
