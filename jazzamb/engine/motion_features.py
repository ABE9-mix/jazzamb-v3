# -*- coding: utf-8 -*-
"""运动轨迹特征提取与音乐参数映射。

输入是一段归一化触摸轨迹 ``(t_sec, x, y)``（x/y 在 -1..1，面板中心为 0）。
输出不是「手指位置 → 参数」的坐标映射，而是从整段运动里提取：
激烈程度、振荡频率、规律性、突变程度、覆盖范围，再据此决定节奏密度、
细分、律动稳定性、断奏/连奏与音域宽度。

设计要点：
- 纯 numpy，无外部状态，便于离线测试与实时窗口重复调用；
- 频率同时给过零率估计与 FFT 主峰；两者不一致时以 FFT 峰为准；
- 所有输出都落在 0..1（frequency 除外，单位 Hz），便于上层继续缩放。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Sequence, Tuple

import numpy as np


@dataclass
class MotionFeatures:
    vigor: float          # 激烈程度 0..1
    frequency: float      # 主振荡频率 Hz
    regularity: float     # 规律性 0..1（运动间隔是否稳定）
    jerk: float           # 突变程度（加速度导数）0..1
    coverage: float       # 轨迹覆盖范围 0..1
    samples: int
    window_sec: float
    # 调试用：两种频率估计值都保留，方便对比不同设备的采样差异。
    frequency_zcr: float = 0.0
    frequency_fft: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "vigor": round(float(self.vigor), 6),
            "frequency": round(float(self.frequency), 6),
            "regularity": round(float(self.regularity), 6),
            "jerk": round(float(self.jerk), 6),
            "coverage": round(float(self.coverage), 6),
            "samples": int(self.samples),
            "window_sec": round(float(self.window_sec), 6),
            "frequency_zcr": round(float(self.frequency_zcr), 6),
            "frequency_fft": round(float(self.frequency_fft), 6),
        }


def _clamp01(value: float) -> float:
    return float(max(0.0, min(1.0, float(value))))


def _clean_samples(samples: Sequence[Sequence[float]]) -> List[Tuple[float, float, float]]:
    cleaned: List[Tuple[float, float, float]] = []
    for item in samples or []:
        try:
            if len(item) < 3:
                continue
            t, x, y = float(item[0]), float(item[1]), float(item[2])
        except (TypeError, ValueError):
            continue
        if not (np.isfinite(t) and np.isfinite(x) and np.isfinite(y)):
            continue
        cleaned.append((t, max(-1.0, min(1.0, x)), max(-1.0, min(1.0, y))))
    cleaned.sort(key=lambda sample: sample[0])
    # 同一时间重复点只保留最后一个，避免 dt=0 污染速度/加速度。
    deduped: List[Tuple[float, float, float]] = []
    for sample in cleaned:
        if deduped and abs(sample[0] - deduped[-1][0]) < 1e-9:
            deduped[-1] = sample
        else:
            deduped.append(sample)
    return deduped


def _detrend(t: np.ndarray, values: np.ndarray) -> np.ndarray:
    """去掉线性趋势，避免整体倾斜被误判为振动。"""
    if len(values) < 3:
        return values - float(np.mean(values))
    design = np.vstack([t - float(np.mean(t)), np.ones_like(t)]).T
    try:
        slope, intercept = np.linalg.lstsq(design, values, rcond=None)[0]
        return values - (slope * t + intercept)
    except np.linalg.LinAlgError:
        return values - float(np.mean(values))


def _zero_crossing_frequency(values: np.ndarray, window_sec: float) -> float:
    if len(values) < 2 or window_sec <= 0:
        return 0.0
    signs = np.sign(values)
    # 忽略精确为 0 的样本，用相邻非零符号判断穿越。
    nz = signs[signs != 0]
    if len(nz) < 2:
        return 0.0
    crossings = int(np.count_nonzero(nz[1:] != nz[:-1]))
    return float((crossings / 2.0) / window_sec)


def _fft_frequency(t: np.ndarray, values: np.ndarray) -> float:
    """去均值 + Hann 窗 + FFT，返回主峰频率。"""
    if len(values) < 4:
        return 0.0
    dt_values = np.diff(t)
    dt_values = dt_values[dt_values > 0]
    if len(dt_values) == 0:
        return 0.0
    dt = float(np.median(dt_values))
    if dt <= 0:
        return 0.0
    duration = float(t[-1] - t[0])
    if duration <= 0:
        return 0.0
    n_uniform = max(8, int(round(duration / dt)) + 1)
    t_uniform = np.linspace(float(t[0]), float(t[-1]), n_uniform)
    signal = np.interp(t_uniform, t, values)
    signal = signal - float(np.mean(signal))
    if not np.any(np.abs(signal) > 1e-12):
        return 0.0
    window = np.hanning(len(signal))
    n_fft = max(1024, 1 << int(np.ceil(np.log2(max(8, len(signal)) * 8))))
    spectrum = np.abs(np.fft.rfft(signal * window, n=n_fft))
    freqs = np.fft.rfftfreq(n_fft, d=dt)
    band = freqs >= 0.15
    if not np.any(band):
        return 0.0
    candidates = np.where(band)[0]
    peak_idx = int(candidates[np.argmax(spectrum[candidates])])
    # 抛物线插值细化峰位。
    if 0 < peak_idx < len(spectrum) - 1:
        left, center, right = spectrum[peak_idx - 1], spectrum[peak_idx], spectrum[peak_idx + 1]
        denom = left - 2.0 * center + right
        if abs(denom) > 1e-12:
            delta = 0.5 * (left - right) / denom
            if abs(delta) <= 0.5:
                return float(max(0.0, (peak_idx + delta) * (freqs[1] - freqs[0])))
    return float(freqs[peak_idx])


def _peak_intervals(t: np.ndarray, speed: np.ndarray) -> np.ndarray:
    """速度局部峰值的到达时刻间隔；用简单三点极大值，不引入 scipy。"""
    if len(speed) < 3:
        return np.array([], dtype=float)
    peaks: List[float] = []
    for index in range(1, len(speed) - 1):
        if speed[index] >= speed[index - 1] and speed[index] > speed[index + 1]:
            # 抑制紧邻的重复峰（平台/抖动）
            if not peaks or t[index] - peaks[-1] > 1e-3:
                peaks.append(float(t[index]))
    if len(peaks) < 2:
        return np.array([], dtype=float)
    return np.diff(np.asarray(peaks, dtype=float))


def extract_features(samples: Sequence[Sequence[float]]) -> MotionFeatures:
    """从 ``[(t_sec, x, y), ...]`` 提取运动特征。

    ``samples`` 允许来自前端滑动窗口；函数内部会按时间排序、清理非法值。
    少于两个有效点时返回全 0 特征（samples/window 仍如实填写）。
    """
    data = _clean_samples(samples)
    if len(data) < 2:
        window = 0.0 if not data else max(0.0, data[-1][0] - data[0][0])
        return MotionFeatures(0.0, 0.0, 0.0, 0.0, 0.0, len(data), window)

    t = np.asarray([item[0] for item in data], dtype=float)
    xs = np.asarray([item[1] for item in data], dtype=float)
    ys = np.asarray([item[2] for item in data], dtype=float)
    window_sec = float(t[-1] - t[0])
    dt = np.diff(t)
    valid = dt > 1e-9
    if not np.any(valid):
        return MotionFeatures(0.0, 0.0, 0.0, 0.0, 0.0, len(data), max(0.0, window_sec))
    dt = dt[valid]
    dx = np.diff(xs)[valid]
    dy = np.diff(ys)[valid]
    speed = np.sqrt(dx * dx + dy * dy) / dt

    # ---- vigor：RMS + 峰值，用窗口 P90 做动态上界，兼顾不同人的尺度 ----
    rms = float(np.sqrt(np.mean(speed * speed))) if len(speed) else 0.0
    peak = float(np.max(speed)) if len(speed) else 0.0
    p90 = float(np.percentile(speed, 90)) if len(speed) else 0.0
    rms_den = max(3.0, p90 * 1.2)
    peak_den = max(4.0, p90 * 1.4)
    vigor = _clamp01(0.55 * min(1.0, rms / rms_den) + 0.45 * min(1.0, peak / peak_den))

    # ---- frequency：去趋势后的 x/y 分别估计，取两者的最大值 ----
    x_detrended = _detrend(t, xs)
    y_detrended = _detrend(t, ys)
    f_zcr = max(_zero_crossing_frequency(x_detrended, window_sec),
                _zero_crossing_frequency(y_detrended, window_sec))
    f_fft_x = _fft_frequency(t, x_detrended)
    f_fft_y = _fft_frequency(t, y_detrended)
    f_fft = max(f_fft_x, f_fft_y)
    # 两者不一致时取 FFT 峰（更稳）；FFT 无有效峰时退回过零率。
    frequency = f_fft if f_fft > 0 else f_zcr

    # ---- regularity：速度峰值间隔的标准差 / 均值 ----
    intervals = _peak_intervals(t, speed)
    if len(intervals) >= 2:
        mean_interval = float(np.mean(intervals))
        if mean_interval > 1e-9:
            regularity = _clamp01(1.0 - float(np.std(intervals)) / mean_interval)
        else:
            regularity = 0.0
    elif len(intervals) == 1:
        regularity = 0.75  # 只有一次转折不足以否定规律性
    else:
        regularity = 0.35 if len(speed) > 4 else 0.0

    # ---- jerk：速度变化率均值（标量）+ 加速度向量导数，兼顾直线突变与转向 ----
    if len(speed) >= 2:
        accel = np.abs(np.diff(speed) / dt[1:])
        jerk_raw = float(np.mean(accel)) if len(accel) else 0.0
    else:
        jerk_raw = 0.0
    vector_jerk_raw = 0.0
    vx = dx / dt
    vy = dy / dt
    if len(vx) >= 3:
        ax = np.diff(vx) / dt[1:]
        ay = np.diff(vy) / dt[1:]
        jx = np.diff(ax) / dt[2:]
        jy = np.diff(ay) / dt[2:]
        if len(jx):
            vector_jerk_raw = float(np.mean(np.sqrt(jx * jx + jy * jy)))
    jerk = _clamp01(0.5 * (jerk_raw / 260.0) + 0.5 * (vector_jerk_raw / 3000.0))

    # ---- coverage：轨迹包围盒面积 / 面板面积（x/y 各 -1..1，面积 4） ----
    span_x = float(np.max(xs) - np.min(xs))
    span_y = float(np.max(ys) - np.min(ys))
    coverage = _clamp01((span_x * span_y) / 4.0)

    return MotionFeatures(
        vigor=round(float(vigor), 6),
        frequency=round(float(frequency), 6),
        regularity=round(float(regularity), 6),
        jerk=round(float(jerk), 6),
        coverage=round(float(coverage), 6),
        samples=len(data),
        window_sec=round(float(window_sec), 6),
        frequency_zcr=round(float(f_zcr), 6),
        frequency_fft=round(float(f_fft), 6),
    )


def features_to_params(features: MotionFeatures) -> Dict[str, Any]:
    """把运动特征映射成生成参数；规则集中在同一处，便于调音。"""
    vigor = _clamp01(features.vigor)
    frequency = max(0.0, float(features.frequency))
    regularity = _clamp01(features.regularity)
    jerk = _clamp01(features.jerk)
    coverage = _clamp01(features.coverage)

    if frequency < 1.2:
        subdivision = "half_time"
    elif frequency < 3.0:
        subdivision = "eighth"
    elif frequency < 6.0:
        subdivision = "sixteenth"
    else:
        subdivision = "syncopated"

    return {
        "density": round(0.30 + 0.60 * vigor, 4),
        "tension": round(0.15 + 0.55 * vigor, 4),
        "subdivision": subdivision,
        "groove_stability": round(regularity, 4),
        "groove_style": "stable" if regularity >= 0.60 else "loose",
        "articulation": "short" if jerk >= 0.42 else "long",
        "register_span": round(coverage, 4),
        "frequency": round(frequency, 4),
        "vigor": round(vigor, 4),
        "jerk": round(jerk, 4),
    }


def motion_payload(features: MotionFeatures) -> Dict[str, Any]:
    """把特征 + 映射结果整理成 current.json 的 ``motion`` 结构。"""
    params = features_to_params(features)
    return {
        "vigor": round(float(features.vigor), 4),
        "frequency": round(float(features.frequency), 4),
        "regularity": round(float(features.regularity), 4),
        "jerk": round(float(features.jerk), 4),
        "coverage": round(float(features.coverage), 4),
        "samples": int(features.samples),
        "window_sec": round(float(features.window_sec), 3),
        "frequency_zcr": round(float(features.frequency_zcr), 4),
        "frequency_fft": round(float(features.frequency_fft), 4),
        "subdivision": params["subdivision"],
        "articulation": params["articulation"],
        "groove_stability": params["groove_stability"],
        "register_span": params["register_span"],
        "params": {"density": params["density"], "tension": params["tension"]},
    }


__all__ = ["MotionFeatures", "extract_features", "features_to_params", "motion_payload"]
