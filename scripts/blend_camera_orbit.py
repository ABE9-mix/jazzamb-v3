# -*- coding: utf-8 -*-
"""重做 功放 的相机动画：绕产品中心 (0, 0, 0.1) 的平滑轨道弧线（解析式逐帧写 key）。

旧路径问题（data/blend/功放.blend 原 `摄像机动作`，frame 1..96）：
  · 速度双峰：f1→f29 加速到 0.061/帧，f45 掉到 0.030，f69 又到 0.051，f96 归零（中途掉速，像两段）；
  · 水平半径 3.70→3.59→3.40→2.65→2.20、方位角 0°→9.8°(f24)→27.8°(f48)→31.8°(f72)→33.1°(f96)：
    前半段快速甩头，后半段几乎只在拉近+抬高，不是圆弧绕行。

新路径（u = (f-1)/95 ∈ [0,1]）：
  · 时间曲线  s(u) = smootherstep(u) = 6u⁵ − 15u⁴ + 10u³     （C2，两端速度/加速度为 0，单峰）
  · 方位角    θ(u) = θ_end · s(u)                              （绕中心连续增加，θ_end = 37°）
  · 水平半径  r(u) = r0 + (r1 − r0) · s(u)^a                   （r0=3.7029 → r1=2.202，a≈3.16，缓慢收拢）
  · 高度      h(u) = h0 + (h1 − h0) · s(u)^b                   （h0=0.6687 → h1=1.978，b≈5.92，平滑抬升）
  · 机位      P(u) = C + ( r·sinθ, −r·cosθ, h )，C = (0, 0, 0.1)
  · 注视点    T(u) 按 smootherstep 分段经过 T1 → T72 → T96（三个关键姿态沿用旧机位的视线轴点），
              相机恒定注视 T(u)、无滚转 → 旋转由位置+注视点解析得到，C2 平滑。
关键姿态（对照旧机位）：
  f1   (0, −3.703, 0.769)  完全一致（hero 正面平视）
  f72  新 (1.392, −2.254, 1.443) ≈ 旧 (1.395, −2.252, 1.443)（3/4 俯视）
  f96  新 (1.325, −1.759, 2.078) ≈ 旧 (1.202, −1.845, 2.078)（方位多绕 4°，半径/高度一致，特写构图接近）

用法：
  blender -b --factory-startup data/blend/功放.blend --python scripts/blend_camera_orbit.py -- \
      --apply "data/blend/功放.blend,data/blend/功放_ao.blend" --out data/blend/camera_orbit.json
（首次修改 功放.blend 前会先备份成 data/blend/功放_pre_orbit.blend）
"""
import json
import math
import os
import shutil
import stat
import sys
from pathlib import Path

import bpy
from mathutils import Matrix, Quaternion, Vector

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = ROOT / "data" / "blend" / "camera_orbit.json"

# ---------------- 轨道参数 ----------------
CENTER = (0.0, 0.0, 0.1)
R0, R1 = 3.7029, 2.202          # 水平半径：f1 / f96（=旧 f96 半径）
H0, H1 = 0.6687, 1.978          # 相对中心高度：f1 / f96（=旧 f96 高度）
THETA_END = 37.0                # 总方位角（度，绕 +Z 从正面 -Y 转向 +X）
R72, H72 = 2.649, 1.343         # 旧 f72 的水平半径 / 高度（作为曲线形状锚点）
# 注视点（旧机位视线轴上的点，P + fwd * |P-C|；保持三个关键姿态的取景）
T1 = (0.0, 0.014, 0.184)
T72 = (-0.306, -0.261, 0.042)
T96 = (-0.249, -0.460, -0.099)
F0, F1 = 1, 96


def smoothstep5(u):
    u = max(0.0, min(1.0, u))
    return 6.0 * u ** 5 - 15.0 * u ** 4 + 10.0 * u ** 3


U72 = (72 - F0) / float(F1 - F0)
S72 = smoothstep5(U72)
A_R = math.log((R0 - R72) / (R0 - R1)) / math.log(S72)      # ≈ 3.157
B_H = math.log((H72 - H0) / (H1 - H0)) / math.log(S72)      # ≈ 5.923


def _mix3(a, b, t):
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t)


def orbit_pose(f):
    """返回 (P, fwd, T, r, theta_deg, h, s)。"""
    u = max(0.0, min(1.0, (f - F0) / float(F1 - F0)))
    s = smoothstep5(u)
    th = math.radians(THETA_END * s)
    r = R0 + (R1 - R0) * (s ** A_R)
    h = H0 + (H1 - H0) * (s ** B_H)
    P = (CENTER[0] + r * math.sin(th), CENTER[1] - r * math.cos(th), CENTER[2] + h)
    w1 = smoothstep5(u / U72)
    w2 = smoothstep5((u - U72) / (1.0 - U72))
    T = _mix3(_mix3(T1, T72, w1), T96, w2)
    d = (T[0] - P[0], T[1] - P[1], T[2] - P[2])
    n = math.sqrt(d[0] ** 2 + d[1] ** 2 + d[2] ** 2)
    fwd = (d[0] / n, d[1] / n, d[2] / n)
    return P, fwd, T, r, math.degrees(th), h, s


def euler_from_forward(fwd):
    """Blender 相机（-Z 前向，+Y 上，无滚转）在 XYZ 欧拉下的 (rx, 0, rz)。"""
    fx, fy, fz = fwd
    rx = math.acos(max(-1.0, min(1.0, -fz)))
    sr = math.sin(rx)
    rz = math.atan2(-fx, fy) if sr > 1e-9 else 0.0
    return rx, 0.0, rz


def blender_to_gltf(pos, euler):
    """Blender world (Z-up) → glTF/three world (Y-up)：M_g = C · M_b，C = Rx(-90°)。"""
    Rb = Matrix.Rotation(euler[2], 3, 'Z') @ Matrix.Rotation(euler[0], 3, 'X')
    C = Matrix.Rotation(-math.pi / 2.0, 3, 'X')
    Rg = C @ Rb
    q = Rg.to_quaternion()   # (w, x, y, z)
    return (pos[0], pos[2], -pos[1]), (q.x, q.y, q.z, q.w)


def fcurves_of(action):
    out = []
    try:
        for layer in action.layers:
            for strip in layer.strips:
                for cb in strip.channelbags:
                    out.extend(list(cb.fcurves))
    except Exception:
        pass
    if not out:
        try:
            out = list(action.fcurves)
        except Exception:
            pass
    return out


def apply_to_blend(path, backup=None):
    path = Path(path)
    if backup is not None:
        bpath = Path(backup)
        if not bpath.exists():
            shutil.copy2(path, bpath)
            print("CAM_BACKUP|%s" % bpath)
    cam = bpy.data.objects.get("摄像机") or bpy.context.scene.camera
    if cam is None:
        raise RuntimeError("no camera in %s" % path)
    # 清掉旧动画（旧 action 名为 `摄像机动作`，替换成同名新 action）
    cam.animation_data_clear()
    for act in list(bpy.data.actions):
        if act.name.startswith("摄像机动作"):
            bpy.data.actions.remove(act)
    cam.rotation_mode = 'XYZ'
    act = bpy.data.actions.new("摄像机动作")
    cam.animation_data_create()
    cam.animation_data.action = act
    for f in range(F0, F1 + 1):
        P, fwd, T, r, th, h, s = orbit_pose(f)
        rx, ry, rz = euler_from_forward(fwd)
        cam.location = P
        cam.rotation_euler = (rx, ry, rz)
        cam.keyframe_insert(data_path="location", frame=f)
        cam.keyframe_insert(data_path="rotation_euler", frame=f)
    # 曲线插值：逐帧 key + BEZIER/AUTO_CLAMPED（密集采样自解析 C2 曲线，无过冲）
    nfc = 0
    for fc in fcurves_of(act):
        nfc += 1
        for kp in fc.keyframe_points:
            kp.interpolation = 'BEZIER'
            kp.handle_left_type = 'AUTO_CLAMPED'
            kp.handle_right_type = 'AUTO_CLAMPED'
        fc.update()
    print("CAM_APPLIED|%s|cam=%s|fcurves=%d|keys=%d" % (path.name, cam.name, nfc, (F1 - F0 + 1) * 6))
    # 写回
    try:
        os.chmod(path, os.stat(path).st_mode | stat.S_IWRITE)
    except Exception:
        pass
    bpy.context.preferences.filepaths.save_version = 0
    bpy.ops.wm.save_as_mainfile(filepath=str(path), check_existing=False)
    return cam


def make_js_literal(frames_tbl):
    """生成 amp-anim-entry.js 里 ORBIT_CAM 的数组字面量（四元数做符号连续化，避免 slerp 走远路）。"""
    rows = []
    prev = None
    for fr in frames_tbl:
        p = fr["pos_g"]; q = list(fr["quat_g"])
        if prev is not None:
            dot = sum(q[i] * prev[i] for i in range(4))
            if dot < 0.0:
                q = [-v for v in q]
        prev = q
        rows.append("  %.5f, %.5f, %.5f, %.6f, %.6f, %.6f, %.6f" % (p[0], p[1], p[2], q[0], q[1], q[2], q[3]))
    return "const ORBIT_CAM = [\n" + ",\n".join(rows) + "\n];"


def splice_js(entry_path, frames_tbl):
    entry_path = Path(entry_path)
    src = entry_path.read_text(encoding="utf-8")
    a = src.index("/* ORBIT_CAM_BEGIN */")
    b = src.index("/* ORBIT_CAM_END */")
    block = "/* ORBIT_CAM_BEGIN */\n" + make_js_literal(frames_tbl) + "\n/* ORBIT_CAM_END */"
    out = src[:a] + block + src[b + len("/* ORBIT_CAM_END */"):]
    entry_path.write_text(out, encoding="utf-8")
    print("CAM_JS_SPLICED|%s" % entry_path)


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    out_json = DEFAULT_OUT
    applies = []
    do_apply = False
    splice_path = None
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--out":
            out_json = Path(argv[i + 1]); i += 2
        elif a == "--apply":
            applies = [Path(p.strip()) for p in argv[i + 1].split(",") if p.strip()]; do_apply = True; i += 2
        elif a == "--apply-current":
            do_apply = True; i += 1
        elif a == "--splice-js":
            splice_path = Path(argv[i + 1]); i += 2
        else:
            i += 1

    # ---------- 诊断：新旧路径对比 ----------
    frames_tbl = []
    P = []
    for f in range(F0, F1 + 1):
        P_, fwd, T, r, th, h, s = orbit_pose(f)
        rx, ry, rz = euler_from_forward(fwd)
        pg, qg = blender_to_gltf(P_, (rx, ry, rz))
        yaw = math.degrees(math.atan2(fwd[0], fwd[1]))
        pitch = math.degrees(math.asin(max(-1.0, min(1.0, -fwd[2]))))
        frames_tbl.append({
            "f": f, "pos_b": [round(v, 5) for v in P_], "euler_b": [round(rx, 6), 0.0, round(rz, 6)],
            "pos_g": [round(v, 5) for v in pg], "quat_g": [round(v, 7) for v in qg],
            "look_b": [round(v, 5) for v in T], "r": round(r, 4), "theta": round(th, 3), "h": round(h, 4),
            "yaw": round(yaw, 2), "pitch": round(pitch, 2), "s": round(s, 5),
        })
        P.append(P_)
    sp = [math.dist(P[i], P[i + 1]) for i in range(F1 - F0)]
    mx = max(sp); pk = sp.index(mx) + 1
    up_ok = all(sp[i + 1] >= sp[i] - 1e-9 for i in range(pk - 2))
    def_ok = all(sp[i + 1] <= sp[i] + 1e-9 for i in range(pk - 1, len(sp) - 1))
    d2 = [math.dist(P[i + 2], P[i + 1]) - (math.dist(P[i + 1], P[i])) for i in range(len(sp) - 1)]

    print("CAM_PARAMS|r0=%.4f r1=%.4f h0=%.4f h1=%.4f theta_end=%.2fdeg a_R=%.4f b_H=%.4f" % (
        R0, R1, H0, H1, THETA_END, A_R, B_H))
    print("CAM_SPEED|peak=%.4f@f%d|monotonic_up=%s|monotonic_down=%s|max_accel=%.5f|min_accel=%.5f" % (
        mx, pk, up_ok, def_ok, max(d2), min(d2)))
    print("CAM_SPEED_PER_FRAME|" + " ".join("%d:%.4f" % (i + 1, sp[i]) for i in range(len(sp))))
    print("CAM_KEYS|" + " | ".join(
        "f%03d pos=(%.3f,%.3f,%.3f) r=%.3f th=%.2f h=%.3f yaw=%.2f pitch=%.2f" % (
            fr["f"], fr["pos_b"][0], fr["pos_b"][1], fr["pos_b"][2], fr["r"], fr["theta"], fr["h"], fr["yaw"], fr["pitch"])
        for fr in frames_tbl if fr["f"] in (1, 12, 24, 36, 48, 60, 72, 84, 96)))

    # 旧 f1 校验：glTF 空间应与原 GLB 相机节点一致 [0, 0.7687, 3.7029] / quat [-0.0779, 0, 0, 0.99696]
    pg1, qg1 = blender_to_gltf((0.0, -3.7029, 0.7687), (1.4148, 0.0, 0.0))
    print("CAM_GLTF_CHECK_OLD_F1|pos_g=(%.4f,%.4f,%.4f)|quat_g=(%.4f,%.4f,%.4f,%.4f)  [expect ~ (0,0.7687,3.7029) / (-0.0779,0,0,0.9970)]" % (
        pg1[0], pg1[1], pg1[2], qg1[0], qg1[1], qg1[2], qg1[3]))

    data = {
        "params": {"center": list(CENTER), "r0": R0, "r1": R1, "h0": H0, "h1": H1, "thetaEndDeg": THETA_END,
                   "aR": A_R, "bH": B_H, "r72": R72, "h72": H72, "T1": list(T1), "T72": list(T72), "T96": list(T96),
                   "fovY16x9Deg": 22.9, "frames": [F0, F1]},
        "frames": frames_tbl,
    }
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    print("CAM_JSON|%s|frames=%d" % (out_json, len(frames_tbl)))
    if splice_path is not None:
        splice_js(splice_path, frames_tbl)

    if do_apply:
        targets = applies if applies else [Path(bpy.data.filepath)]
        for t in targets:
            backup = None
            if t.name == "功放.blend":
                backup = t.parent / "功放_pre_orbit.blend"
            apply_to_blend(t, backup)


if __name__ == "__main__":
    main()
