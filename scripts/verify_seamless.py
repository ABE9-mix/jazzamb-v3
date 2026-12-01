# -*- coding: utf-8 -*-
"""ContinuousPlayback 验收：永不中断的版本化播放 / 小节线原子换版。

跑法：python scripts\\verify_seamless.py

合成两个版本（正弦，含 1.8s 自然衰减尾音）：
  version 1: bpm 108，220Hz，4 小节 + 尾音（nominal 8.889s / 全长 10.689s）
  version 2: bpm 143，660Hz，4 小节 + 尾音（nominal 6.713s / 全长  8.513s）

逐项验证：
  [1] 不中断        —— 200 块连续 mix(1024)，RMS 恒 > 0，无 >50ms 静音
  [2] 不混版本      —— 长窗 FFT：切换前只有 220Hz，切换后只有 660Hz（220 <-40dB）
                       外加过零率给出「220 残留」的时刻上界
  [3] 小节线切换    —— 实际切换采样点 = version1 的 bar_offsets[1]（独立测量偏差 <10ms）
  [4] 循环回绕      —— 播 1.5 倍全长，RMS 持续 > 0，相邻块 RMS 差 < 3dB
  [5] 异常鲁棒      —— stage 空 tracks / 全静音版本，commit 后不崩、继续播旧版
  [6] 位置连续性    —— 换版后 bar 立即回 1，wall_clock_sec 只增不减（附加）
  [7] 异常吞掉      —— mix 内部抛异常 → 同形状静音块 + 计数，随后自动恢复（附加）

测量说明（为什么不用窄带包络）
--------------------------------
220Hz 与 660Hz 相距 440Hz。短窗（≤256 采样）矩形窗对 440Hz 偏频的抑制只有 -10dB
量级，会把「纯 220」读成有 660 残留（假阳性）。因此：
  * 判**纯度**用长窗 + Hann + 补零 FFT（频域分辨足够，且不需要时间分辨）；
  * 判**时刻**用过零率（ZCR）—— 纯 220 时 200 采样窗内恰 2 次过零，纯 660 时 6 次，
    没有频率泄漏问题，时间分辨 = 窗长 4.5ms。
"""
from __future__ import annotations

import sys
import traceback

sys.path.insert(0, r"F:\Audio\jazzamb-v3")

try:  # Windows 控制台偶发 cp936，中文输出不要炸
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # noqa: BLE001
    pass

import numpy as np

from jazzamb.core.continuous_player import ContinuousPlayback, PlaybackVersion, bar_grid

SR = 44100
BLOCK = 1024
N_BLOCKS = 200
COMMIT_BLOCK = 60          # 第 60 块（61.4k 采样 / 1.39s）请求换版
FAILS = []


# --------------------------------------------------------------------------- #
# 工具
# --------------------------------------------------------------------------- #
def check(name: str, ok: bool, detail: str = "") -> bool:
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f"   {detail}" if detail else ""))
    if not ok:
        FAILS.append(name)
    return ok


def head() -> None:
    print("=" * 92)


def make_version(version_id: int, bpm: float, freq: float, bars: int = 4,
                 tail_sec: float = 1.8, sr: int = SR, head_amp: float = 0.28,
                 tail_ratio: float = 0.28) -> PlaybackVersion:
    """造一个版本：lead(正弦 220/660) + comp(0.55×同相位)，尾音自然衰减。"""
    bar_len = int(round(4 * 60.0 / bpm * sr))
    nominal = bar_len * bars
    tail = int(round(tail_sec * sr))
    total = nominal + tail
    t = np.arange(total, dtype=np.float64) / sr
    sig = head_amp * np.sin(2.0 * np.pi * freq * t)           # 相位全段连续
    u = np.arange(tail, dtype=np.float64) / max(1, tail)
    sig[nominal:] *= tail_ratio * (1.0 - u) ** 2              # 尾音：1.8s 自然衰减
    lead = np.repeat(sig[:, None], 2, axis=1).astype(np.float32)
    comp = (lead * 0.55).astype(np.float32)
    return PlaybackVersion.from_tracks(
        version_id, {"lead": lead, "comp": comp}, bpm, bars,
        params={"style": "synthetic", "bpm": bpm, "freq": freq},
        sr=sr, tail_sec=tail_sec, nominal_samples=nominal)


def fft_amp(x: np.ndarray, sr: int, freq: float) -> tuple[float, float]:
    """Hann + 8× 补零 FFT，返回 (freq 处幅值, 谱峰频率)。"""
    if len(x) < 64:
        return 0.0, 0.0
    w = np.hanning(len(x))
    n = 1
    while n < len(x) * 8:
        n <<= 1
    sp = np.abs(np.fft.rfft(x * w, n=n))
    sp[0] = 0.0
    k = int(round(freq * n / sr))
    lo, hi = max(0, k - 2), min(len(sp), k + 3)
    amp = float(sp[lo:hi].max())
    peak = float(np.argmax(sp) * sr / n)
    return amp, peak


def zcr_track(x: np.ndarray, sr: int = SR, win: int = 200) -> tuple[np.ndarray, np.ndarray]:
    """逐采样滑窗过零率 → 瞬时主频估计（220→220.5Hz，660→661.5Hz）。"""
    s = np.signbit(x)
    d = (s[1:] != s[:-1]).astype(np.int32)
    cs = np.concatenate(([0], np.cumsum(d)))
    starts = np.arange(0, max(0, len(x) - win))
    counts = cs[starts + win] - cs[starts]
    freq = counts * float(sr) / (2.0 * win)
    return freq, starts + win // 2


def block_rms(audio: np.ndarray, block: int = BLOCK) -> np.ndarray:
    n = len(audio) // block
    if n == 0:
        return np.zeros(0)
    b = audio[:n * block].reshape(n, block, -1).mean(axis=2)
    return np.sqrt(np.mean(b ** 2, axis=1))


def longest_silence(audio: np.ndarray, thresh: float = 1e-6) -> int:
    silent = np.all(np.abs(audio) < thresh, axis=1)
    if not silent.any():
        return 0
    idx = np.flatnonzero(np.diff(np.concatenate(([0], silent.astype(np.int8), [0]))))
    runs = idx[1::2] - idx[0::2]
    return int(runs.max()) if len(runs) else 0


def longest_dip(audio: np.ndarray, thresh: float) -> int:
    """最长「电平塌陷」游程：所有通道 |x| < thresh 的连续采样数。

    纯正弦每个周期本来就有 ~3 个采样贴着过零点；真正的空档（例如
    「先淡出到 0 再淡入」的 V 形）会给出几百个采样，一眼区分。
    """
    return longest_silence(audio, thresh)


def moving_rms(mono: np.ndarray, win: int, hop: int) -> tuple[np.ndarray, np.ndarray]:
    p = np.concatenate(([0.0], np.cumsum(mono.astype(np.float64) ** 2)))
    starts = np.arange(0, max(0, len(mono) - win), hop)
    return np.sqrt((p[starts + win] - p[starts]) / win), starts + win // 2


def dbfs(ratio: float) -> float:
    return 20.0 * np.log10(max(ratio, 1e-12))


# --------------------------------------------------------------------------- #
def main() -> int:
    head()
    print("ContinuousPlayback 验收：永不中断的版本化播放（synth 220Hz@108bpm vs 660Hz@143bpm）")
    head()
    v1 = make_version(1, bpm=108.0, freq=220.0)
    v2 = make_version(2, bpm=143.0, freq=660.0)
    for v in (v1, v2):
        s = v.summary()
        print(f"  v{s['version_id']}: bpm={s['bpm']:<6} 小节={s['total_bars']} "
              f"nominal={s['nominal_sec']:.3f}s 全长={s['length_sec']:.3f}s tail={s['tail_sec']}s "
              f"roles={','.join(s['roles'])} bar_offsets[:2]={v.bar_offsets[:2]} usable={s['usable']}")
    expected_switch = v1.bar_offsets[1]
    xfade = int(round(0.005 * SR))
    print(f"  预期换版点：v1 bar_offsets[1] = {expected_switch} 采样 "
          f"= {expected_switch / SR * 1000:.1f}ms = 第 {expected_switch / BLOCK:.2f} 块")
    print(f"  crossfade = {xfade} 采样 = 5.00ms")

    # ================= 共享会话：[1][2][3][6] =================
    print()
    head()
    print(f"[共享会话] {N_BLOCKS} 块 × {BLOCK} 帧 = {N_BLOCKS * BLOCK / SR:.3f}s；"
          f"第 {COMMIT_BLOCK} 块 stage+commit v2")
    head()
    play = ContinuousPlayback(sr=SR, crossfade_ms=5.0)
    print(f"  stage(v1)={play.stage(v1)}  commit_at_next_bar()={play.commit_at_next_bar()}"
          f"（无旧版 → 立即起播）")

    blocks, snaps = [], []
    for i in range(N_BLOCKS):
        if i == COMMIT_BLOCK:
            p = play.position()
            print(f"  第 {i} 块（{p['pos_sec']:.3f}s, bar {p['bar']}）："
                  f"stage(v2)={play.stage(v2)} commit={play.commit_at_next_bar()}")
        blocks.append(play.mix(BLOCK))
        snaps.append((i, play.position()["version_id"], play.position()["bar"],
                      play.position()["pos_sec"], play.position()["wall_clock_sec"]))
    audio = np.concatenate(blocks, axis=0)
    st = play.status()
    print(f"  会话状态：switches={st['switch_count']} errors={st['error_count']} "
          f"silent_blocks={st['silent_blocks']} refused={st['refused_commits']} "
          f"wall={st['wall_clock_sec']:.3f}s peak={st['peak']}")
    print(f"  last_switch={st['last_switch']}")

    # ---- [1] 不中断 ----
    print("\n[1] 不中断（连续 200 块 × 1024 帧）")
    rms = block_rms(audio)
    silent_run = longest_silence(audio)
    mean_rms = float(rms.mean())
    print(f"  块数={len(rms)}  最小块 RMS={rms.min():.6f}（{dbfs(rms.min() / mean_rms):+.2f}dB vs 均值）"
          f"  最大={rms.max():.6f}  零能量块={int((rms <= 1e-9).sum())}")
    print(f"  最长连续静音={silent_run} 采样 = {silent_run / SR * 1000:.2f}ms（阈值 1e-6）")
    print(f"  前 5ms：x[0].max={float(np.max(np.abs(audio[0]))):.8f}（淡入起点应≈0），"
          f"x[{xfade - 1}].max={float(np.max(np.abs(audio[xfade - 1]))):.6f}（淡入结束）")
    check("全程无零能量块", int((rms <= 1e-9).sum()) == 0, f"blocks={len(rms)}")
    check("全程 RMS > 0", float(rms.min()) > 1e-6, f"min={rms.min():.6f}")
    check("无任何静音块 > 50ms", silent_run <= int(0.050 * SR),
          f"最长 {silent_run / SR * 1000:.2f}ms ≤ 50ms")
    check("mix 未报错且未出静音兜底块", st["error_count"] == 0 and st["silent_blocks"] == 0,
          f"errors={st['error_count']} silent_blocks={st['silent_blocks']}")

    # 换版处「空档」专项：等功率交叉若写成「先淡出、再淡入」，这里会抓到 5ms 的 V 形
    mono0 = audio.mean(axis=1)
    peak_abs = float(np.max(np.abs(audio)))
    dip = longest_dip(audio, 0.01 * peak_abs)
    st_rms, st_pos = moving_rms(mono0, 1024, 64)
    keep = st_pos > xfade + 700
    med = float(np.median(st_rms[keep]))
    worst_i = int(np.argmin(np.where(keep, st_rms, 9.9)))
    print(f"  1%-峰值电平塌陷游程={dip} 采样 = {dip / SR * 1000:.2f}ms"
          f"（纯正弦本身 ~3 采样/周期，真正的空档会是数百采样）")
    print(f"  23ms 滑窗 RMS：最低 {float(st_rms[worst_i]):.6f} @{st_pos[worst_i]} 采样"
          f"（换版点 {expected_switch}），中位 {med:.6f}，比值 "
          f"{dbfs(float(st_rms[worst_i]) / med):+.2f}dB")
    check("无 > 0.5ms 的电平塌陷（抓 V 形空档）", dip <= int(0.0005 * SR),
          f"{dip / SR * 1000:.2f}ms ≤ 0.50ms")
    check("滑窗 RMS 最低 ≥ 0.85×中位（电平全程稳）", float(st_rms[worst_i]) >= 0.85 * med,
          f"{dbfs(float(st_rms[worst_i]) / med):+.2f}dB ≥ -1.41dB")

    # ---- [2] 不混版本 ----
    print("\n[2] 不混版本（切换前只有 220Hz、切换后只有 660Hz）")
    mono = audio.mean(axis=1)
    pre_seg = mono[int(0.10 * SR):expected_switch - int(0.10 * SR)]
    post_seg = mono[expected_switch + xfade:expected_switch + xfade + 4096]
    a220_pre, peak_pre = fft_amp(pre_seg, SR, 220.0)
    a660_pre, _ = fft_amp(pre_seg, SR, 660.0)
    a660_post, peak_post = fft_amp(post_seg, SR, 660.0)
    a220_post, _ = fft_amp(post_seg, SR, 220.0)
    r_pre = dbfs(a660_pre / max(a220_pre, 1e-20))
    r_post = dbfs(a220_post / max(a660_post, 1e-20))
    print(f"  切换前 0.10s~{expected_switch / SR - 0.10:.2f}s（{len(pre_seg)} 采样）"
          f"谱峰={peak_pre:.1f}Hz  660/220 = {r_pre:.1f}dB")
    print(f"  切换后 {expected_switch + xfade}~{expected_switch + xfade + 4096} 采样"
          f"（紧贴淡出结束）谱峰={peak_post:.1f}Hz  220/660 = {r_post:.1f}dB")

    zf, zc = zcr_track(mono, SR, win=200)
    zstart = zc - 100
    bad = np.flatnonzero(zf < 550.0)              # 仍带 220 特征的窗
    last_bad = int(zc[bad.max()]) if len(bad) else 0
    residue = max(0, last_bad + 100 - expected_switch)
    pure_after = np.flatnonzero((zc > expected_switch) & (zf > 550.0))
    clean_at = int(zstart[pure_after[0]]) if len(pure_after) else -1
    # 硬断言：**完全落在淡出之后**的每个 200 采样窗都必须读出 660 特征
    fully_after = zstart >= expected_switch + xfade
    min_after = float(zf[fully_after].min()) if fully_after.any() else 0.0
    print(f"  过零率（200 采样窗/4.5ms）：220 段 ≈{np.median(zf[zf < 400]):.0f}Hz，"
          f"660 段 ≈{np.median(zf[zf > 600]):.0f}Hz")
    print(f"  220 特征最后一个窗中心={last_bad}，首个 660 主导窗起点={clean_at}"
          f"（换版 {clean_at - expected_switch:+d} 采样 = "
          f"{(clean_at - expected_switch) / SR * 1000:+.2f}ms）")
    print(f"  淡出结束后（起点 ≥ {expected_switch + xfade}）的 "
          f"{int(fully_after.sum())} 个窗：最低瞬时主频 {min_after:.0f}Hz")
    check("切换前只有 220Hz（660 无预混）", r_pre < -40.0, f"{r_pre:.1f}dB < -40dB")
    check("切换后只有 660Hz（220 无残留）", r_post < -40.0, f"{r_post:.1f}dB < -40dB")
    check("220 残留 ≤ crossfade + 测量窗", 0 <= residue <= xfade + 200,
          f"{residue} 采样 = {residue / SR * 1000:.2f}ms ≤ {(xfade + 200) / SR * 1000:.2f}ms")
    check("淡出结束后无任何 220Hz 特征（逐窗硬断言）", min_after > 550.0,
          f"最低 {min_after:.0f}Hz > 550Hz")

    # ---- [3] 小节线切换 ----
    print("\n[3] 小节线切换（切换采样点必须落在 v1 的 bar_offsets 上，误差 < 10ms）")
    sw = st["last_switch"]
    cross = np.flatnonzero(zf > 440.0)            # 瞬时主频跨过 220/660 中点
    cross = cross[cross > int(0.2 * SR)]
    detected = int(zc[cross[0]]) if len(cross) else -1
    mid = expected_switch + xfade // 2            # 等功率交叉中点（测量期望）
    print(f"  播放器记录：seq={sw['seq']} global_sample={sw['global_sample']} "
          f"old_bar={sw['old_bar']} old_pos={sw['old_pos']} "
          f"v{sw['old_version']}->v{sw['new_version']} bpm={sw['new_bpm']}")
    print(f"  独立测量（过零率跨 440Hz 的窗中心）={detected}，"
          f"预期换版点 {expected_switch}（等功率中点 {mid}）")
    print(f"  偏差：{detected - expected_switch:+d} 采样 = "
          f"{(detected - expected_switch) / SR * 1000:+.2f}ms（窗长 200 = ±2.27ms 固有模糊）")
    print(f"  v1 bar_offsets={v1.bar_offsets}  v2 bar_offsets={v2.bar_offsets}"
          f"（bpm 108→143，小节长度 {v1.bar_offsets[1]}→{v2.bar_offsets[1]} 采样）")
    check("切换采样点 = v1 小节线（精确相等）", sw["global_sample"] == expected_switch,
          f"{sw['global_sample']} == {expected_switch}")
    check("独立测量偏差 < 10ms", abs(detected - expected_switch) <= int(0.010 * SR),
          f"{abs(detected - expected_switch) / SR * 1000:.2f}ms ≤ 10ms")
    check("整段会话只发生 1 次换版", st["switch_count"] == 1, f"switches={st['switch_count']}")
    check("旧版位置正好在边界（old_pos == 边界采样）", sw["old_pos"] == expected_switch,
          f"old_pos={sw['old_pos']}")

    # ---- [6] 位置连续性 ----
    print("\n[6] 位置连续性（换版后 bar 立刻回 1；wall_clock_sec 只增不减）")
    after = [s for s in snaps if s[1] == 2]
    first_after = after[0] if after else (0, 0, 0, 0.0, 0.0)
    walls = [s[4] for s in snaps]
    monotonic = all(b >= a for a, b in zip(walls, walls[1:]))
    print(f"  换版后第 1 块：index={first_after[0]} version=v{first_after[1]} "
          f"bar={first_after[2]} pos_sec={first_after[3]:.4f}s wall={first_after[4]:.4f}s")
    print(f"  会话末尾：bar={snaps[-1][2]} pos_sec={snaps[-1][3]:.3f}s "
          f"wall={snaps[-1][4]:.3f}s（理论 {N_BLOCKS * BLOCK / SR:.3f}s）")
    print(f"  wall_clock 采样（每 40 块）：{[round(s[4], 3) for s in snaps[::40]]}"
          f" → {snaps[-1][4]:.3f}")
    check("换版后 bar 立即回 1", first_after[2] == 1, f"bar={first_after[2]}")
    check("换版后 pos_sec 从 0 附近开始（未重置到中途偏移）", 0.0 <= first_after[3] < 0.05,
          f"pos_sec={first_after[3]:.4f}s")
    check("wall_clock_sec 单调不减", monotonic, f"{walls[0]:.3f} → {walls[-1]:.3f}")
    check("wall_clock_sec 覆盖整段真实时长", abs(snaps[-1][4] - N_BLOCKS * BLOCK / SR) < 0.01,
          f"{snaps[-1][4]:.3f}s vs {N_BLOCKS * BLOCK / SR:.3f}s")

    # ---- [4] 循环回绕 ----
    print()
    head()
    print("[4] 循环回绕（v1 播 1.5 倍全长，检查无塌陷 / 无跳变）")
    head()
    lp = ContinuousPlayback(sr=SR, crossfade_ms=5.0)
    lp.stage(v1)
    lp.commit_at_next_bar()
    n_blk = int(np.ceil(1.5 * v1.length / BLOCK))
    lb = [lp.mix(BLOCK) for _ in range(n_blk)]
    la = np.concatenate(lb, axis=0)
    lr = block_rms(la)
    lpos, lst = lp.position(), lp.status()
    diffs = [abs(dbfs(b / a)) for a, b in zip(lr, lr[1:]) if a > 1e-9 and b > 1e-9]
    max_diff = max(diffs) if diffs else 999.0
    worst = int(np.argmax(diffs)) + 1 if diffs else -1
    print(f"  播放 {len(la)} 采样 = {len(la) / SR:.2f}s / v1 全长 {v1.length / SR:.2f}s "
          f"= {len(la) / v1.length:.2f} 倍；nominal={v1.nominal_samples} 采样 "
          f"({v1.nominal_sec:.3f}s)")
    print(f"  回绕 loop={lpos['loop']} 次，末尾 pos_sec={lpos['pos_sec']}s（< nominal）")
    print(f"  块 RMS：min={lr.min():.6f} max={lr.max():.6f} 零能量块={int((lr <= 1e-9).sum())}")
    print(f"  相邻块 RMS 最大差 {max_diff:.3f}dB @第 {worst} 块"
          f"（回绕点 ≈ 第 {v1.nominal_samples / BLOCK:.1f} 块；尾音重叠设计性 +{dbfs(1 + 0.28):.1f}dB）")
    print(f"  errors={lst['error_count']} silent_blocks={lst['silent_blocks']} "
          f"switch_count={lst['switch_count']}")
    check("回绕后仍有声（RMS 恒 > 0，无零能量块）",
          float(lr.min()) > 1e-6 and int((lr <= 1e-9).sum()) == 0,
          f"min_rms={float(lr.min()):.6f}")
    check("确实回绕过（loop >= 1）", lpos["loop"] >= 1, f"loop={lpos['loop']}")
    check("相邻块 RMS 差异 < 3dB（无跳变）", max_diff < 3.0, f"max={max_diff:.3f}dB < 3dB")
    check("回绕期间无静音 / 无异常", lst["silent_blocks"] == 0 and lst["error_count"] == 0,
          f"silent={lst['silent_blocks']} errors={lst['error_count']}")

    # ---- [5] 异常鲁棒：空 tracks ----
    print()
    head()
    print("[5] 异常鲁棒（stage 空 tracks / 全静音版本 → commit 后不崩、继续播旧版）")
    head()
    p5 = ContinuousPlayback(sr=SR, crossfade_ms=5.0)
    p5.stage(v1)
    p5.commit_at_next_bar()
    [p5.mix(BLOCK) for _ in range(30)]
    before = p5.position()
    empty_only = PlaybackVersion(version_id=99, params={"style": "empty", "bpm": 120},
                                 tracks={}, bar_offsets=[], total_bars=4)
    grid120 = bar_grid(120, 4)
    empty_zero = PlaybackVersion(
        version_id=100, params={"style": "zero", "bpm": 120},
        tracks={"lead": np.zeros((grid120[1] * 4 + 79380, 2), dtype=np.float32)},
        bar_offsets=grid120, total_bars=4)
    s1 = p5.stage(empty_only)
    c1 = p5.commit_at_next_bar()
    s2 = p5.stage(empty_zero)
    c2 = p5.commit_at_next_bar()
    after_blocks = [p5.mix(BLOCK) for _ in range(40)]
    tail_audio = np.concatenate(after_blocks, axis=0)
    after, st5 = p5.position(), p5.status()
    print(f"  空 tracks   ：usable={empty_only.usable}（{empty_only.reason}）stage={s1} commit={c1}")
    print(f"  全静音轨    ：usable={empty_zero.usable}（{empty_zero.reason}）stage={s2} commit={c2}")
    print(f"  换版前 v{before['version_id']} bar={before['bar']} pos={before['pos_sec']}s → "
          f"之后 v{after['version_id']} bar={after['bar']} pos={after['pos_sec']}s")
    print(f"  后续 40 块 RMS={float(np.sqrt(np.mean(tail_audio ** 2))):.6f}  "
          f"errors={st5['error_count']} refused={st5['refused_commits']} "
          f"switches={st5['switch_count']} silent={st5['silent_blocks']}")
    check("stage 空版本不抛异常", s1 and s2, f"stage={s1}/{s2}")
    check("commit 空版本被拒收（返回 False）", (not c1) and (not c2), f"commit={c1}/{c2}")
    check("拒收计数 = 2", st5["refused_commits"] == 2, f"refused={st5['refused_commits']}")
    check("仍播旧版：version_id 不变、零换版",
          after["version_id"] == before["version_id"] and st5["switch_count"] == 0,
          f"v{after['version_id']} switches={st5['switch_count']}")
    check("拒收后继续有声（无断流）",
          float(np.sqrt(np.mean(tail_audio ** 2))) > 1e-6 and st5["silent_blocks"] == 0,
          f"rms={float(np.sqrt(np.mean(tail_audio ** 2))):.6f}")

    # ---- [7] 异常吞掉 ----
    print("\n[7] 异常吞掉（mix 内部故障 → 同形状静音块 + 计数，随后恢复；附加项）")

    class _BoomTracks(dict):
        def items(self):  # noqa: D401 - 故意抛异常，模拟损坏版本
            raise RuntimeError("注入故障：tracks 读取失败")

    p7 = ContinuousPlayback(sr=SR, crossfade_ms=5.0)
    p7.stage(v1)
    p7.commit_at_next_bar()
    good = np.concatenate([p7.mix(BLOCK) for _ in range(10)], axis=0)
    saved = p7._active.tracks
    p7._active.tracks = _BoomTracks()
    bad = [p7.mix(BLOCK) for _ in range(3)]
    p7._active.tracks = saved
    good2 = np.concatenate([p7.mix(BLOCK) for _ in range(10)], axis=0)
    st7 = p7.status()
    shapes_ok = all(b.shape == (BLOCK, 2) and b.dtype == np.float32 for b in bad)
    bad_rms = max(float(np.sqrt(np.mean(b ** 2))) for b in bad)
    r_good = float(np.sqrt(np.mean(good ** 2)))
    r_good2 = float(np.sqrt(np.mean(good2 ** 2)))
    print(f"  故障块形状=(1024,2)/float32：{shapes_ok}；故障块最大 RMS={bad_rms:.8f}（应为 0）")
    print(f"  error_count={st7['error_count']}  last_error={st7['last_error'][:64]!r}")
    print(f"  恢复后 RMS={r_good2:.6f}（故障前 {r_good:.6f}）")
    check("故障块返回同形状静音且不抛异常", shapes_ok and bad_rms < 1e-9, f"rms={bad_rms:.2e}")
    check("错误计数已累加", st7["error_count"] >= 3, f"errors={st7['error_count']}")
    check("故障解除后自动恢复有声", r_good2 > 1e-6, f"rms={r_good2:.6f}")

    # ---- 汇总 ----
    print()
    head()
    if FAILS:
        print(f"结果：{len(FAILS)} 项 FAIL")
        for f in FAILS:
            print(f"  - {f}")
    else:
        print("结果：全部 PASS —— 不中断 / 不混版本 / 小节线切换 / 循环回绕 / 异常鲁棒 / 位置连续")
    head()
    return 1 if FAILS else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:  # noqa: BLE001 - 让异常打在屏幕上而不是只给退出码
        traceback.print_exc()
        sys.exit(2)
