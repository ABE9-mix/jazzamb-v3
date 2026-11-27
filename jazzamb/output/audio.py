# -*- coding: utf-8 -*-
"""声卡输出：显式锁定 SteelSeries Sonar - Media，并保留可验证的降级路径。

选择规则：
1. 只考虑 max_output_channels >= 2 的输出设备；
2. 名称必须同时包含 "sonar" 和 "media"（不区分大小写）；
3. 优先 Windows DirectSound / MME（在 44.1kHz 下稳定），再试 WASAPI；
4. 逐个实际打开，第一个成功的设备就是实际绑定设备；
5. 全部失败才回退系统默认输出，并明确打印警告。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

import sounddevice as sd


@dataclass
class AudioOutput:
    """一个已解析（并可能已打开）的输出端点。"""

    name: str
    index: int
    hostapi: str
    samplerate: int
    channels: int
    blocksize: int
    fallback: bool = False
    opened: bool = False
    stream: Any = None
    candidates: List[Dict] = field(default_factory=list)

    @property
    def is_sonar_media(self) -> bool:
        n = self.name.lower()
        return "sonar" in n and "media" in n

    def close(self) -> None:
        stream = self.stream
        self.stream = None
        self.opened = False
        if stream is not None:
            try:
                stream.stop()
            except Exception:
                pass
            try:
                stream.close()
            except Exception:
                pass

    def __enter__(self) -> "AudioOutput":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()


def _hostapi_name(index: int) -> str:
    try:
        return str(sd.query_hostapis(index).get("name", ""))
    except Exception:
        return ""


def _preference(hostapi: str) -> int:
    low = hostapi.lower()
    if "directsound" in low:
        return 0
    if low == "mme" or low.endswith("mme"):
        return 1
    if "wasapi" in low:
        return 2
    if "wdm-ks" in low:
        return 3
    return 4


def list_output_devices() -> List[Dict]:
    """返回所有可输出设备的标准字典。"""
    devices = sd.query_devices()
    result: List[Dict] = []
    for index, dev in enumerate(devices):
        try:
            max_out = int(dev.get("max_output_channels", 0))
        except Exception:
            continue
        if max_out <= 0:
            continue
        host = _hostapi_name(int(dev.get("hostapi", -1)))
        result.append({
            "index": index,
            "name": str(dev.get("name", "")),
            "hostapi": host,
            "max_output_channels": max_out,
            "default_samplerate": float(dev.get("default_samplerate", 44100.0) or 44100.0),
        })
    return result


def find_sonar_media_outputs() -> List[Dict]:
    """按优先级返回名称同时含 Sonar 和 Media 的输出设备。"""
    matches = []
    for dev in list_output_devices():
        name_low = dev["name"].lower()
        if "sonar" in name_low and "media" in name_low and dev["max_output_channels"] >= 2:
            matches.append(dev)
    matches.sort(key=lambda d: (_preference(d["hostapi"]), d["index"]))
    return matches


def default_output_device() -> Dict:
    """返回系统默认输出设备（不参与 Sonar/Media 偏好匹配）。"""
    try:
        default_index = sd.default.device[1]
    except Exception:
        default_index = None
    if default_index is not None and int(default_index) >= 0:
        info = sd.query_devices(int(default_index))
        return {
            "index": int(default_index),
            "name": str(info.get("name", "default output")),
            "hostapi": _hostapi_name(int(info.get("hostapi", -1))),
            "max_output_channels": int(info.get("max_output_channels", 0)),
            "default_samplerate": float(info.get("default_samplerate", 44100.0) or 44100.0),
        }
    outputs = list_output_devices()
    if not outputs:
        raise RuntimeError("系统没有任何音频输出设备")
    return outputs[0]


def resolve_output_device(device: Optional[Any] = None) -> Dict:
    """只解析不打开。device 可为索引、名称子串，或 None。"""
    if device is not None:
        if isinstance(device, int):
            info = sd.query_devices(device)
            if int(info.get("max_output_channels", 0)) <= 0:
                raise ValueError(f"设备 {device} 没有输出通道")
            return {
                "index": int(device),
                "name": str(info.get("name", "")),
                "hostapi": _hostapi_name(int(info.get("hostapi", -1))),
                "max_output_channels": int(info.get("max_output_channels", 0)),
                "default_samplerate": float(info.get("default_samplerate", 44100.0) or 44100.0),
            }
        text = str(device).lower()
        for dev in list_output_devices():
            if text in dev["name"].lower():
                return dev
        raise ValueError(f"找不到名称包含 {device!r} 的输出设备")

    matches = find_sonar_media_outputs()
    if matches:
        return matches[0]
    # 回退：系统默认输出
    return default_output_device()


def _open_candidate(dev: Dict, samplerate: int, channels: int, blocksize: int,
                    dtype: str, callback: Optional[Callable], latency: str):
    stream = sd.OutputStream(
        device=int(dev["index"]),
        samplerate=int(samplerate),
        channels=int(channels),
        blocksize=int(blocksize),
        dtype=dtype,
        latency=latency,
        callback=callback,
    )
    stream.start()
    return stream


def open_output(samplerate: int = 44100, channels: int = 2, blocksize: int = 512,
                dtype: str = "float32", callback: Optional[Callable] = None,
                device: Optional[Any] = None, latency: str = "low",
                no_audio: bool = False, verbose: bool = True) -> AudioOutput:
    """显式打开输出设备。

    no_audio=True 时只做设备解析并打印自检信息，不真正打开声卡。
    """
    candidates: List[Dict] = []
    if device is not None:
        candidates = [resolve_output_device(device)]
    else:
        candidates = find_sonar_media_outputs()
        if not candidates:
            candidates = [resolve_output_device(None)]

    last_error: Optional[BaseException] = None
    chosen: Optional[Dict] = None
    stream = None

    if no_audio:
        chosen = candidates[0]
    else:
        for dev in candidates:
            try:
                stream = _open_candidate(dev, samplerate, channels, blocksize, dtype, callback, latency)
                chosen = dev
                break
            except BaseException as exc:
                last_error = exc
                continue
        if chosen is None:
            # 声卡列举存在但打不开：回退默认输出，保留警告
            fallback = default_output_device()
            print(f"[audio] WARNING: 目标设备打开失败（{last_error}），回退默认输出")
            try:
                stream = _open_candidate(fallback, samplerate, channels, blocksize, dtype, callback, latency)
                chosen = fallback
            except BaseException as exc:
                raise RuntimeError(f"未能打开任何音频输出设备: {exc}") from exc

    assert chosen is not None
    fallback = not ("sonar" in chosen["name"].lower() and "media" in chosen["name"].lower())
    out = AudioOutput(
        name=chosen["name"],
        index=int(chosen["index"]),
        hostapi=chosen.get("hostapi", ""),
        samplerate=int(samplerate),
        channels=int(channels),
        blocksize=int(blocksize),
        fallback=fallback,
        opened=bool(stream is not None),
        stream=stream,
        candidates=candidates,
    )
    if verbose:
        print(f"[audio] device: {out.name} ({out.index})")
        print(f"[audio] hostapi: {out.hostapi}; rate={out.samplerate}; block={out.blocksize}; opened={out.opened}")
        if fallback:
            print("[audio] WARNING: 实际设备名称不含 Sonar + Media，当前为回退设备")
        if no_audio:
            print("[audio] 模式: no-audio（仅解析设备，不打开音频流）")
    return out


def probe_output(device: Optional[Any] = None, samplerate: int = 44100,
                 channels: int = 2, blocksize: int = 512) -> AudioOutput:
    """短暂打开并关闭声卡，用于启动自检/验收。"""
    sink = open_output(samplerate=samplerate, channels=channels, blocksize=blocksize,
                       callback=_silent_callback, device=device, latency="low",
                       no_audio=False, verbose=True)
    sink.close()
    return sink


def _silent_callback(outdata, frames, time_info, status) -> None:
    outdata.fill(0.0)


__all__ = [
    "AudioOutput", "list_output_devices", "find_sonar_media_outputs",
    "default_output_device", "resolve_output_device", "open_output", "probe_output",
]
