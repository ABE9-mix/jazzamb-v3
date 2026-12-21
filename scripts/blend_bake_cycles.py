# -*- coding: utf-8 -*-
"""Blender Cycles 全光照多视角反投影烘焙（view-dependent lightmap, VDTM）+ 地面/背景。

背景 / 思路
-----------
`功放.blend` 里机身/旋钮/按键几乎全是金属（metallic=1、roughness≈0.33，由 256px 粗糙度贴图驱动），
世界光 strength=0，只有 4 盏面光（面光 / 面光.001 / 面光.002 / 面光.003）并且它们在整个 frame 1..96
持续运动（能量、位置、尺寸、扩散角、朝向都在变）；地面是 10x10 的黑色微反光平面 `平面`，被灯照出
一片柔光 + 机身投影。直接 `bpy.ops.object.bake(type='COMBINED')` 时 Cycles 的 glossy 以「视向 = 法线」
求值，金属面会得到比真实相机渲染亮 10~20 倍的结果，无法还原相机看到的金属反射，所以用 VDTM：

  1. 沿相机动画取关键帧，用 OptiX + OIDN 渲染 Cycles 目标画面（AgX，1920x1080 16:9）；
  2. 同帧用 1-sample 自发光数据材质渲染 (u, v, objectIndex) 数据通道（EXR，AOBake UV）；
  3. 把可见像素按 (u,v) 反投影写进各材质 UV 贴图（材质本色、4 盏面光的高光/阴影、灯光动画全部来自 Cycles 渲染）；
  4. 以 UV 岛为单位选「看得最清、且时间上最贴近该套件展示时段」的关键帧（岛内无接缝；岛间是 Smart UV 硬边）；
     没被本套件任何帧看到的岛从其它套件借用，剩下空洞用金字塔 pull-push 填补 + 外扩 margin；
  5. 烘多套贴图（每套覆盖 ~15 帧，展示中心 frame 见配置），运行时按逐帧 LUT 在相邻两套间混合，
     等效还原 1..96 的灯光动画与视角相关金属高光；
  6. 地面：临时用同材质的 `VDTM_Floor` 四边形（world x∈[FX0,FX1], y∈[FY0,FY1], z=0）替换 `平面` 参与
     Beauty 渲染，作为第 35 号「材质」一起反投影（含机身投影、灯池、反光），运行时装到 3D 地面 quad 上
     并做边缘 alpha 渐隐，叠在页面深色底上——还原源文件「模型被地面灯池托起」的氛围。

输入： data/blend/功放_ao.blend（blend_bake_ao.py 产物：焊接顶点 + AOBake UV 布局）
用法：
  "C:\\Program Files\\Blender Foundation\\Blender 5.2\\blender.exe" -b --factory-startup ^
      "F:\\Audio\\jazzamb-v3\\data\\blend\\功放_ao.blend" ^
      --python "F:\\Audio\\jazzamb-v3\\scripts\\blend_bake_cycles.py" -- --res 1920x1080 --samples 128
产物（docs/assets/models/bake/）：
  bake_index.json            套件列表 / 逐帧 slots + 权重 LUT / 材质→贴图+UV偏移+尺寸 / floor 描述
  bake_uv.bin                AO 布局的 UV 侧车（Float32，glTF 约定 v 向下）
  <set>/bake_<Mat>.jpg       各套机身贴图（AgX sRGB，RGB，JPEG q88）
  <set>/bake_Floor.jpg       各套地面/背景贴图（AgX sRGB）
原始关键帧渲染与数据通道留在 data/blend/vdtm_raw/，统计写 data/blend/vdtm_stats.json。
"""
import json
import math
import os
import shutil
import sys
import time
from pathlib import Path

import bpy
import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
AO_DIR = ROOT / "docs" / "assets" / "models" / "ao"
OUT_DIR = ROOT / "docs" / "assets" / "models" / "bake"
RAW_DIR = ROOT / "data" / "blend" / "vdtm_raw"
PREVIEW_DIR = ROOT / "data" / "blend" / "vdtm_preview"
STATS_JSON = ROOT / "data" / "blend" / "vdtm_stats.json"

# 机身贴图分辨率（UV 布局同 AO 轮，分辨率独立）
# 机身贴图分辨率（UV 布局同 AO 轮，分辨率独立；按 hero f1 / f72 / f96 三机位屏幕占比分级）
#   · 2048：顶面/前脸上带/下裙/旋钮/左右翼（三机位里画面占比最大的 5 块）
#   · 1024：下裙左右块、侧窗玻璃、面板铬条、显示窗
#   · 512 ：显示窗 7 枚按键 + 黄铜点缀；  · 256：底脚、背部两条（相机路径看不到）
SIZE_OVERRIDES = {
    "Material_17": 2048, "Material_18": 2048, "Material_19": 2048,
    "Material_4": 2048, "Material_11": 2048,
    "Material_6": 1024, "Material_13": 1024,
    "Material_5": 1024, "Material_12": 1024,
    "Material_20": 1024, "Material_21": 1024,
    "Material_22": 512, "Material_23": 512, "Material_24": 512, "Material_25": 512,
    "Material_26": 512, "Material_27": 512, "Material_28": 512,
    "Material_14": 512, "Material_33": 512,
    "Material_0": 256, "Material_1": 256, "Material_2": 256, "Material_3": 256,
    "Material_7": 256, "Material_8": 256, "Material_9": 256, "Material_10": 256,
    "Material_29": 256, "Material_30": 256, "Material_31": 256, "Material_32": 256,
    "Material_15": 256, "Material_16": 256,
    "Floor": 2048,
}

# 地面四边形（Blender world，Z-up；z=0 与 `平面` 同面）。运行时按 glTF (x, 0, -y) 重建。
FLOOR_RECT = (-4.0, 4.5, -3.5, 5.0)   # x0, x1, y0, y1
FLOOR_IDX = 35

# 6 套 × 每套 4~6 个关键帧；@ 后为「该套件在时间轴上的展示中心帧」（也是岛归属的时间先验中心）
DEFAULT_SETS = (
    "a@9:1,5,9,13,17,20;"
    "b@27:20,24,28,32,35;"
    "c@44:35,39,43,47,50,54;"
    "d@61:54,58,62,66,69;"
    "e@76:69,73,77,81,84;"
    "f@90:84,87,90,93,96"
)


def parse_args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    opts = {
        "sets": DEFAULT_SETS,
        "res": "2560x1440",
        "samples": 128,
        "quality": 86,
        "scale": 1.0,
        "crossfade": 5.0,      # 相邻两套件交叉淡入淡出的半宽（帧）
        "reuse": False,
        "sets_only": "",
        "render_only": False,
        "out": "",
        "raw": "",
        "floor": True,
    }
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--sets":
            opts["sets"] = argv[i + 1]; i += 2
        elif a == "--res":
            opts["res"] = argv[i + 1]; i += 2
        elif a == "--samples":
            opts["samples"] = int(argv[i + 1]); i += 2
        elif a == "--quality":
            opts["quality"] = int(argv[i + 1]); i += 2
        elif a == "--scale":
            opts["scale"] = float(argv[i + 1]); i += 2
        elif a == "--crossfade":
            opts["crossfade"] = float(argv[i + 1]); i += 2
        elif a == "--reuse":
            opts["reuse"] = True; i += 1
        elif a == "--sets-only":
            opts["sets_only"] = argv[i + 1]; i += 2
        elif a == "--render-only":
            opts["render_only"] = True; i += 1
        elif a == "--no-floor":
            opts["floor"] = False; i += 1
        elif a == "--out":
            opts["out"] = argv[i + 1]; i += 2
        elif a == "--raw":
            opts["raw"] = argv[i + 1]; i += 2
        else:
            i += 1
    return opts


def parse_sets(spec):
    out = []
    for part in spec.split(";"):
        part = part.strip()
        if not part:
            continue
        head, frames = part.split(":")
        fl = sorted(set(int(x) for x in frames.split(",") if x.strip()))
        if "@" in head:
            name, c = head.split("@")
            center = float(c)
        else:
            name, center = head, 0.5 * (fl[0] + fl[-1])
        out.append({"name": name.strip(), "frames": fl, "center": float(center)})
    out.sort(key=lambda s: s["center"])
    return out


def smoothstep(a, b, x):
    if b <= a:
        return 1.0 if x >= b else 0.0
    t = min(1.0, max(0.0, (x - a) / float(b - a)))
    return t * t * (3.0 - 2.0 * t)


def build_slots_lut(sets, nframes, half):
    """逐帧：活跃的至多 2 个套件放进 3 个采样槽 → slots[97][3], lut[97][3]。"""
    N = len(sets)
    centers = [s["center"] for s in sets]
    bounds = [sets[k]["frames"][-1] for k in range(N - 1)]   # 相邻套件共享的边界帧
    halves = []
    for k in range(N - 1):
        h = min(half, max(1.5, (centers[k + 1] - centers[k]) * 0.42))
        halves.append(h)
    lut = np.zeros((nframes + 1, 3), dtype=np.float32)
    slots = np.zeros((nframes + 1, 3), dtype=np.int32)
    for f in range(nframes + 1):
        ff = float(f)
        if ff <= centers[0]:
            w = {0: 1.0}
        elif ff >= centers[-1]:
            w = {N - 1: 1.0}
        else:
            k = 0
            for j in range(N - 1):
                if centers[j] <= ff <= centers[j + 1]:
                    k = j
                    break
            t = smoothstep(bounds[k] - halves[k], bounds[k] + halves[k], ff)
            w = {}
            if 1.0 - t > 1e-4:
                w[k] = 1.0 - t
            if t > 1e-4:
                w[k + 1] = w.get(k + 1, 0.0) + t
        idxs = sorted(w.keys(), key=lambda i: -w[i])
        if len(idxs) == 1:
            i0 = idxs[0]
            slots[f] = [i0, i0, i0]
            lut[f] = [1.0, 0.0, 0.0]
        else:
            i0, i1 = idxs[0], idxs[1]
            slots[f] = [i0, i1, i0]
            lut[f] = [w[i0], w[i1], 0.0]
    return slots, lut


# ============================================================================
# UV 岛 / 贴图标签图
# ============================================================================
def mesh_islands_and_labels(obj, size):
    """返回 dict: label(S,S int16, -1=空), islands(list of dict(normal, centroid, area, faces, texels))"""
    me = obj.data
    uvl = me.uv_layers["AOBake"].data
    npoly = len(me.polygons)
    uvs = np.empty((npoly, 3, 2), dtype=np.float64)
    vids = np.empty((npoly, 3), dtype=np.int32)
    for pi, p in enumerate(me.polygons):
        li = p.loop_indices
        if len(li) != 3:
            raise RuntimeError("non-triangle polygon in %s: %d" % (obj.name, len(li)))
        for k in range(3):
            uv = uvl[li[k]].uv
            uvs[pi, k, 0] = uv.x; uvs[pi, k, 1] = uv.y
            vids[pi, k] = me.loops[li[k]].vertex_index

    parent = np.arange(npoly, dtype=np.int32)

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    edge_map = {}
    for pi in range(npoly):
        for k in range(3):
            va = int(vids[pi, k]); vb = int(vids[pi, (k + 1) % 3])
            uva = uvs[pi, k]; uvb = uvs[pi, (k + 1) % 3]
            if va > vb:
                va, vb = vb, va; uva, uvb = uvb, uva
            key = (va, vb)
            prev = edge_map.get(key)
            if prev is None:
                edge_map[key] = (pi, uva, uvb)
            else:
                pj, uvc, uvd = prev
                if np.abs(uva - uvc).max() < 1e-4 and np.abs(uvb - uvd).max() < 1e-4:
                    union(pi, pj)
    roots = np.array([find(i) for i in range(npoly)], dtype=np.int32)
    uniq = {}
    face_isl = np.empty(npoly, dtype=np.int32)
    for pi, r in enumerate(roots):
        if r not in uniq:
            uniq[r] = len(uniq)
        face_isl[pi] = uniq[r]
    nisl = len(uniq)

    M = np.array(obj.matrix_world, dtype=np.float64)
    M3 = M[:3, :3]
    M3invT = np.linalg.inv(M3).T
    centers = np.empty((npoly, 3)); normals = np.empty((npoly, 3)); areas = np.empty(npoly)
    for pi, p in enumerate(me.polygons):
        c = M3 @ np.array(p.center) + M[:3, 3]
        n = M3invT @ np.array(p.normal)
        ln = np.linalg.norm(n)
        if ln > 1e-12:
            n = n / ln
        centers[pi] = c; normals[pi] = n
        areas[pi] = p.area * (abs(np.linalg.det(M3)) ** (2.0 / 3.0))

    isl_n = np.zeros((nisl, 3)); isl_c = np.zeros((nisl, 3)); isl_area = np.zeros(nisl)
    isl_nfaces = np.zeros(nisl, dtype=np.int32)
    for pi in range(npoly):
        i = face_isl[pi]
        isl_n[i] += normals[pi] * areas[pi]
        isl_c[i] += centers[pi] * areas[pi]
        isl_area[i] += areas[pi]
        isl_nfaces[i] += 1
    for i in range(nisl):
        ln = np.linalg.norm(isl_n[i])
        if ln > 1e-12:
            isl_n[i] /= ln
        isl_c[i] /= max(isl_area[i], 1e-12)

    label = np.full((size, size), -1, dtype=np.int16)
    X = uvs[:, :, 0] * size
    Y = (1.0 - uvs[:, :, 1]) * size
    for pi in range(npoly):
        x0, x1, x2 = X[pi]; y0, y1, y2 = Y[pi]
        minx = max(0, int(math.floor(min(x0, x1, x2) - 0.5)))
        maxx = min(size - 1, int(math.ceil(max(x0, x1, x2) + 0.5)))
        miny = max(0, int(math.floor(min(y0, y1, y2) - 0.5)))
        maxy = min(size - 1, int(math.ceil(max(y0, y1, y2) + 0.5)))
        if maxx < minx or maxy < miny:
            continue
        xs = np.arange(minx, maxx + 1, dtype=np.float64) + 0.5
        ys = np.arange(miny, maxy + 1, dtype=np.float64) + 0.5
        gx, gy = np.meshgrid(xs, ys)
        d = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2)
        if abs(d) < 1e-12:
            continue
        w0 = ((y1 - y2) * (gx - x2) + (x2 - x1) * (gy - y2)) / d
        w1 = ((y2 - y0) * (gx - x2) + (x0 - x2) * (gy - y2)) / d
        w2 = 1.0 - w0 - w1
        eps = 1e-6
        m = (w0 >= -eps) & (w1 >= -eps) & (w2 >= -eps)
        if m.any():
            sub = label[miny:maxy + 1, minx:maxx + 1]
            sub[m] = face_isl[pi]

    texels = np.bincount(label[label >= 0].astype(np.int64), minlength=nisl) if nisl else np.zeros(0, dtype=np.int64)
    islands = []
    for i in range(nisl):
        islands.append({
            "normal": isl_n[i].tolist(), "centroid": isl_c[i].tolist(),
            "area": float(isl_area[i]), "faces": int(isl_nfaces[i]), "texels": int(texels[i]),
        })
    return {"size": size, "label": label, "islands": islands, "nisl": nisl}


# ============================================================================
# Cycles 渲染
# ============================================================================
def setup_cycles(scene, samples):
    scene.render.engine = "CYCLES"
    scene.cycles.samples = samples
    scene.cycles.use_adaptive_sampling = True
    scene.cycles.adaptive_threshold = 0.01
    scene.cycles.use_denoising = True
    try:
        scene.cycles.denoiser = "OPENIMAGEDENOISE"
    except Exception:
        pass
    prefs = bpy.context.preferences.addons["cycles"].preferences
    for dt in ("OPTIX", "CUDA"):
        try:
            prefs.compute_device_type = dt
            prefs.refresh_devices()
            devs = list(prefs.devices)
            if not any(d.type == dt for d in devs):
                continue
            for d in devs:
                d.use = (d.type == dt)
            scene.cycles.device = "GPU"
            print("VDTM_CYCLES|GPU|%s|%s" % (dt, [d.name for d in devs if d.use]))
            return dt
        except Exception as e:  # noqa: BLE001
            print("VDTM_CYCLES|gpu_fail|%s|%r" % (dt, e))
    scene.cycles.device = "CPU"
    print("VDTM_CYCLES|CPU|fallback")
    return "CPU"


def build_data_material():
    mat = bpy.data.materials.get("_VDTM_Data") or bpy.data.materials.new("_VDTM_Data")
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    outn = nt.nodes.new("ShaderNodeOutputMaterial")
    em = nt.nodes.new("ShaderNodeEmission")
    uvn = nt.nodes.new("ShaderNodeUVMap"); uvn.uv_map = "AOBake"
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    oi = nt.nodes.new("ShaderNodeObjectInfo")
    div = nt.nodes.new("ShaderNodeMath"); div.operation = 'DIVIDE'; div.inputs[1].default_value = 255.0
    comb = nt.nodes.new("ShaderNodeCombineXYZ")
    nt.links.new(uvn.outputs["UV"], sep.inputs[0])
    nt.links.new(sep.outputs[0], comb.inputs["X"]); nt.links.new(sep.outputs[1], comb.inputs["Y"])
    nt.links.new(oi.outputs["Object Index"], div.inputs[0]); nt.links.new(div.outputs[0], comb.inputs["Z"])
    nt.links.new(comb.outputs[0], em.inputs["Color"])
    em.inputs["Strength"].default_value = 1.0
    nt.links.new(em.outputs[0], outn.inputs["Surface"])
    return mat


def build_floor_mesh(rect):
    """创建 VDTM_Floor 四边形（2 三角），AOBake UV 映射到 rect，材质用源文件的 `材质`。"""
    x0, x1, y0, y1 = rect
    old = bpy.data.objects.get("VDTM_Floor")
    if old is not None:
        bpy.data.objects.remove(old, do_unlink=True)
    me = bpy.data.meshes.new("VDTM_FloorMesh")
    verts = [(x0, y0, 0.0), (x1, y0, 0.0), (x1, y1, 0.0), (x0, y1, 0.0)]
    faces = [(0, 1, 2), (0, 2, 3)]   # 法线 +Z
    me.from_pydata(verts, [], faces)
    me.update()
    uv = me.uv_layers.new(name="AOBake")
    uco = [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)]
    for poly in me.polygons:
        for li, vi in zip(poly.loop_indices, poly.vertices):
            uv.data[li].uv = uco[vi]
    ob = bpy.data.objects.new("VDTM_Floor", me)
    bpy.context.scene.collection.objects.link(ob)
    gm = bpy.data.materials.get("材质")
    if gm is not None:
        me.materials.append(gm)
    return ob


def load_exr_pixels(path):
    img = bpy.data.images.load(str(path), check_existing=False)
    w, h = img.size
    ch = img.channels
    arr = np.empty(w * h * ch, dtype=np.float32)
    img.pixels.foreach_get(arr)
    bpy.data.images.remove(img)
    return arr.reshape(h, w, ch)[::-1, :, :3].copy()


def render_keyframe(scene, k, res_x, res_y, samples, beauty_path, reuse):
    scene.frame_set(k)
    cam_pos = np.array(scene.camera.matrix_world.translation, dtype=np.float64)
    tb = 0.0
    if not (reuse and beauty_path.exists()):
        scene.render.resolution_x = res_x; scene.render.resolution_y = res_y; scene.render.resolution_percentage = 100
        scene.cycles.samples = samples
        scene.cycles.use_adaptive_sampling = True
        scene.cycles.use_denoising = True
        scene.cycles.max_bounces = 12
        scene.cycles.filter_width = 1.5
        scene.render.film_transparent = False
        scene.view_settings.view_transform = "AgX"
        scene.view_settings.look = "None"
        scene.view_settings.exposure = 0.0
        scene.view_settings.gamma = 1.0
        scene.render.image_settings.file_format = "PNG"
        scene.render.image_settings.color_mode = "RGB"
        scene.render.image_settings.color_depth = "8"
        scene.render.filepath = str(beauty_path)
        t0 = time.time()
        bpy.ops.render.render(write_still=True)
        tb = time.time() - t0
    return cam_pos, tb


def render_data_pass(scene, k, res_x, res_y, data_path, data_mat, keep_mats, objs_all, reuse):
    if reuse and data_path.exists():
        return 0.0
    scene.frame_set(k)
    for o in objs_all:
        o.data.materials[0] = data_mat
    scene.render.resolution_x = res_x; scene.render.resolution_y = res_y; scene.render.resolution_percentage = 100
    scene.cycles.samples = 1
    scene.cycles.use_adaptive_sampling = False
    scene.cycles.use_denoising = False
    scene.cycles.max_bounces = 0
    scene.cycles.filter_width = 0.01
    scene.render.image_settings.file_format = "OPEN_EXR"
    scene.render.image_settings.color_mode = "RGB"
    scene.render.image_settings.color_depth = "32"
    scene.render.filepath = str(data_path)
    t0 = time.time()
    bpy.ops.render.render(write_still=True)
    td = time.time() - t0
    for o in objs_all:
        o.data.materials[0] = keep_mats[o.name]
    return td


# ============================================================================
# 金字塔 pull-push 填补（处理大面积空洞，O(S^2)）
# ============================================================================
def dilate_mask(mask, iters):
    """二值掩码 4 邻域膨胀 iters 次。"""
    m = mask.copy()
    for _ in range(iters):
        p = np.pad(m, 1, mode="constant", constant_values=False)
        m = m | p[:-2, 1:-1] | p[2:, 1:-1] | p[1:-1, :-2] | p[1:-1, 2:]
    return m


def dilate1(mask):
    p = np.pad(mask, 1, mode="constant", constant_values=False)
    return mask | p[:-2, 1:-1] | p[2:, 1:-1] | p[1:-1, :-2] | p[1:-1, 2:]


def upsample2(F):
    """2x 双线性上采样（Billinear，比最近邻 repeat 平滑；支持任意通道数）。"""
    h, w, ch = F.shape
    P = np.pad(F, ((1, 1), (1, 1), (0, 0)), mode="edge")
    a = P[1:-1, 1:-1]; b = P[1:-1, 2:]; c = P[2:, 1:-1]; d = P[2:, 2:]
    out = np.empty((h * 2, w * 2, ch), dtype=np.float32)
    out[0::2, 0::2] = a
    out[0::2, 1::2] = 0.5 * (a + b)
    out[1::2, 0::2] = 0.5 * (a + c)
    out[1::2, 1::2] = 0.25 * (a + b + c + d)
    return out


def smooth_field(mask, min_size=48):
    """二值掩码 → 平滑的 0..1 标量场（块平均下采样到 min_size 再双线性上采样，尺度 ≈ S/min_size 像素）。"""
    F = mask.astype(np.float32)[..., None]
    levels = [F]
    while F.shape[0] > min_size:
        h, wd = F.shape[0], F.shape[1]
        h2, w2 = (h + 1) // 2, (wd + 1) // 2
        cp = np.zeros((h2 * 2, w2 * 2, 1), dtype=np.float32); cp[:h, :wd] = F
        cnt = np.zeros((h2 * 2, w2 * 2, 1), dtype=np.float32); cnt[:h, :wd] = 1.0
        F = cp.reshape(h2, 2, w2, 2, 1).sum(axis=(1, 3)) / np.maximum(cnt.reshape(h2, 2, w2, 2, 1).sum(axis=(1, 3)), 1e-6)
        levels.append(F)
    for l in range(len(levels) - 2, -1, -1):
        h, wd = levels[l].shape[0], levels[l].shape[1]
        up = upsample2(F)[:h, :wd]
        F = up
    return F[..., 0]


def pyr_fill(img, filled, target):
    """用 filled 像素（跨层平均 + 双线性上采样）填补 target 中的未填像素，返回新 img（float32）。"""
    C = [np.where(filled[..., None], img, 0.0).astype(np.float32)]
    W = [filled.astype(np.float32)]
    while C[-1].shape[0] > 2:
        c = C[-1]; w = W[-1]
        h, wd = c.shape[0], c.shape[1]
        h2, w2 = (h + 1) // 2, (wd + 1) // 2
        cp = np.zeros((h2 * 2, w2 * 2, 3), dtype=np.float32); cp[:h, :wd] = c
        wp = np.zeros((h2 * 2, w2 * 2), dtype=np.float32); wp[:h, :wd] = w
        C.append(cp.reshape(h2, 2, w2, 2, 3).sum(axis=(1, 3)))
        W.append(wp.reshape(h2, 2, w2, 2).sum(axis=(1, 3)))
    F = C[-1] / np.maximum(W[-1][..., None], 1e-9)
    for l in range(len(C) - 2, -1, -1):
        h, wd = C[l].shape[0], C[l].shape[1]
        up = upsample2(F)[:h, :wd]
        ok = W[l] > 1e-6
        F = np.where(ok[..., None], C[l] / np.maximum(W[l][..., None], 1e-9), up)
    out = img.copy()
    out[target] = F[target]
    return out


# ============================================================================
# 主流程
# ============================================================================
def main():
    opts = parse_args()
    t_all = time.time()
    scene = bpy.context.scene
    global OUT_DIR, RAW_DIR, PREVIEW_DIR, STATS_JSON
    if opts["out"]:
        OUT_DIR = Path(opts["out"]).resolve()
        PREVIEW_DIR = OUT_DIR.parent / (OUT_DIR.name + "_preview")
        STATS_JSON = OUT_DIR.parent / (OUT_DIR.name + "_stats.json")
    if opts["raw"]:
        RAW_DIR = Path(opts["raw"]).resolve()
    res_x, res_y = [int(v) for v in opts["res"].lower().split("x")]
    sets = parse_sets(opts["sets"])
    all_frames = sorted({f for s in sets for f in s["frames"]})

    for d in (OUT_DIR, RAW_DIR, PREVIEW_DIR):
        d.mkdir(parents=True, exist_ok=True)

    ao_manifest = json.loads((AO_DIR / "ao_index.json").read_text(encoding="utf-8"))
    ao_mats = ao_manifest["materials"]

    objs = [o for o in bpy.data.objects if o.type == "MESH" and not o.name.startswith("平面")
            and not o.name.startswith("VDTM_Floor") and o.data.materials and o.data.materials[0].name in ao_mats]

    def matkey(o):
        mn = o.data.materials[0].name
        return int(mn.split("_")[1]) if "_" in mn and mn.split("_")[1].isdigit() else 999
    objs.sort(key=matkey)
    mat_names = [o.data.materials[0].name for o in objs]
    mat_to_obj = {o.data.materials[0].name: o for o in objs}
    idx_to_mat = {i + 1: mn for i, mn in enumerate(mat_names)}
    for i, mn in enumerate(mat_names, start=1):
        mat_to_obj[mn].pass_index = i

    # 地面：隐藏原 `平面`，加入 VDTM_Floor（同材质/同高度），作为第 35 号「材质」
    ground = bpy.data.objects.get("平面")
    if ground is not None:
        ground.pass_index = 0
        ground.hide_render = True
    floor_obj = None
    if opts["floor"]:
        floor_obj = build_floor_mesh(FLOOR_RECT)
        floor_obj.pass_index = FLOOR_IDX
        idx_to_mat[FLOOR_IDX] = "Floor"
        mat_to_obj["Floor"] = floor_obj
        mat_names.append("Floor")

    sizes = {}
    for mn in mat_names:
        base = SIZE_OVERRIDES[mn] if mn in SIZE_OVERRIDES else ao_mats[mn]["size"]
        s = int(round(base * opts["scale"]))
        s = max(64, 2 ** int(round(math.log2(max(64, s)))))
        sizes[mn] = s

    print("VDTM_SETUP|mats=%d|res=%dx%d|samples=%d|frames=%s|floor=%s" % (
        len(mat_names), res_x, res_y, opts["samples"], all_frames, FLOOR_RECT if floor_obj else None))

    # ---------- 1) 几何：UV 岛 + 标签图 ----------
    t0 = time.time()
    geo = {}
    for mn in mat_names:
        geo[mn] = mesh_islands_and_labels(mat_to_obj[mn], sizes[mn])
    print("VDTM_GEOM|%.1fs|islands=%s" % (time.time() - t0, {mn: geo[mn]["nisl"] for mn in mat_names[:3]}))

    # ---------- 2) 渲染关键帧（beauty + data） ----------
    setup_cycles(scene, opts["samples"])
    data_mat = build_data_material()
    objs_all = objs + ([floor_obj] if floor_obj is not None else [])
    keep_mats = {o.name: o.data.materials[0] for o in objs_all}

    cam_pos = {}
    for k in all_frames:
        bp = RAW_DIR / ("beauty_f%03d.png" % k)
        dp = RAW_DIR / ("data_f%03d.exr" % k)
        cpos, tb = render_keyframe(scene, k, res_x, res_y, opts["samples"], bp, opts["reuse"])
        cam_pos[k] = cpos
        td = render_data_pass(scene, k, res_x, res_y, dp, data_mat, keep_mats, objs_all, opts["reuse"])
        print("VDTM_RENDER|f%03d|beauty=%.2fs|data=%.2fs|cam=%s" % (k, tb, td, np.round(cpos, 3).tolist()))
    if opts["render_only"]:
        print("VDTM_RENDER_ONLY_DONE")
        return

    # ---------- 3) 读数据通道 → 每帧每材质像素记录 ----------
    t0 = time.time()
    recs = {}; facing = {}
    for k in all_frames:
        beauty = np.asarray(Image.open(RAW_DIR / ("beauty_f%03d.png" % k)).convert("RGB"), dtype=np.float32) / 255.0
        data = load_exr_pixels(RAW_DIR / ("data_f%03d.exr" % k))
        u_all = data[..., 0]; v_all = data[..., 1]
        idx = np.rint(data[..., 2] * 255.0).astype(np.int32)
        H, W = idx.shape
        valid = idx > 0
        pad = np.pad(idx, 2, mode="edge")
        same = np.ones_like(valid)
        for dy in range(5):
            for dx in range(5):
                if dy == 2 and dx == 2:
                    continue
                same &= (pad[dy:dy + H, dx:dx + W] == idx)
        valid &= same
        recs[k] = {}; facing[k] = {}
        for iv, mn in idx_to_mat.items():
            m = valid & (idx == iv)
            g = geo[mn]; S = g["size"]
            n_arr = np.array([it["normal"] for it in g["islands"]], dtype=np.float64)
            c_arr = np.array([it["centroid"] for it in g["islands"]], dtype=np.float64)
            g["islands_n"] = n_arr; g["islands_c"] = c_arr
            vdir = cam_pos[k][None, :] - c_arr
            vdir /= np.maximum(np.linalg.norm(vdir, axis=1, keepdims=True), 1e-9)
            facing[k][mn] = np.clip((n_arr * vdir).sum(axis=1), 0.0, 1.0).astype(np.float32)
            if not m.any():
                recs[k][mn] = None
                continue
            tx = np.clip((u_all[m] * S).astype(np.int32), 0, S - 1)
            ty = np.clip(((1.0 - v_all[m]) * S).astype(np.int32), 0, S - 1)
            isl = g["label"][ty, tx].astype(np.int32)
            keep = isl >= 0
            recs[k][mn] = {"tx": tx[keep], "ty": ty[keep], "isl": isl[keep],
                           "rgb": beauty[m][keep].astype(np.float32), "n": int(keep.sum())}
    print("VDTM_EXTRACT|%.1fs" % (time.time() - t0))

    # ---------- 4) 每套贴图：岛归属（含时间先验）→ 累积 ----------
    if opts["sets_only"]:
        only = set(x.strip() for x in opts["sets_only"].split(",") if x.strip())
        sets = [s for s in sets if s["name"] in only]

    all_results = []
    for si, st in enumerate(sets):
        sname = st["name"]; frames = st["frames"]; center = st["center"]
        t0 = time.time()
        sigma = max(3.5, (frames[-1] - frames[0] + 1) / 3.2)
        prior = np.array([math.exp(-((f - center) / sigma) ** 2) for f in frames], dtype=np.float64)
        owners = {}; owner_txt = {}
        for mn in mat_names:
            g = geo[mn]; nisl = g["nisl"]
            scores = np.zeros((len(frames), nisl), dtype=np.float64)
            for ki, k in enumerate(frames):
                r = recs[k][mn]
                if r is None or r["n"] == 0:
                    continue
                cnt = np.bincount(r["isl"], minlength=nisl).astype(np.float64)
                scores[ki] = cnt * (facing[k][mn].astype(np.float64) ** 2) * prior[ki]
            owner = np.argmax(scores, axis=0)
            best = scores.max(axis=0)
            owner[best < 1.0] = -1
            owners[mn] = owner
            owner_txt[mn] = {str(frames[int(v)]): int((owner == v).sum()) for v in np.unique(owner) if v >= 0}

        img_sum = {}; img_hits = {}
        for mn in mat_names:
            S = geo[mn]["size"]
            img_sum[mn] = np.zeros((S * S, 3), dtype=np.float64)
            img_hits[mn] = np.zeros(S * S, dtype=np.float64)
        for ki, k in enumerate(frames):
            for mn in mat_names:
                r = recs[k][mn]
                if r is None or r["n"] == 0:
                    continue
                S = geo[mn]["size"]
                if mn == "Floor":
                    # 地面：本套所有帧都参与（按 时间先验 × 视向 加权），取并集覆盖，避免只靠单帧露出的边缘裁切
                    wgt = float(prior[ki] * (0.12 + facing[k][mn][0]))
                    tf = (r["ty"] * S + r["tx"]).astype(np.int64)
                    rgb = r["rgb"]
                    for c in range(3):
                        img_sum[mn][:, c] += np.bincount(tf, weights=rgb[:, c] * wgt, minlength=S * S)
                    img_hits[mn] += np.bincount(tf, weights=np.full(len(tf), wgt, dtype=np.float64), minlength=S * S)
                    continue
                keep = owners[mn][r["isl"]] == ki
                if not keep.any():
                    continue
                tf = (r["ty"][keep] * S + r["tx"][keep]).astype(np.int64)
                rgb = r["rgb"][keep]
                for c in range(3):
                    img_sum[mn][:, c] += np.bincount(tf, weights=rgb[:, c], minlength=S * S)
                img_hits[mn] += np.bincount(tf, minlength=S * S)

        imgs = {}; filled = {}; isl_has = {}; raw_seen = {}
        for mn in mat_names:
            g = geo[mn]; S = g["size"]; nisl = g["nisl"]
            hits = img_hits[mn].reshape(S, S)
            img = np.zeros((S, S, 3), dtype=np.float32)
            has = hits > 0
            img[has] = (img_sum[mn].reshape(S, S, 3)[has] / hits[has][:, None]).astype(np.float32)
            lab = g["label"]
            if nisl:
                labf = lab.reshape(-1)
                lmask = labf >= 0
                lab_has = np.bincount(labf[lmask], weights=has.reshape(-1)[lmask], minlength=nisl)
                ih = lab_has > 0.5
            else:
                ih = np.zeros(0, dtype=bool)
            imgs[mn] = img; filled[mn] = has.copy(); isl_has[mn] = ih; raw_seen[mn] = has.copy()
        all_results.append({"name": sname, "imgs": imgs, "filled": filled, "isl_has": isl_has,
                            "raw_seen": raw_seen, "owners": owner_txt})
        print("VDTM_SET|%s|accum %.1fs|owners=%s" % (sname, time.time() - t0,
              {k: v for k, v in owner_txt.items() if k in ("Material_17", "Material_11", "Material_19", "Floor")}))

    # ---------- 5) 跨套件补齐 + 空洞填补 + 保存 ----------
    for si, st in enumerate(sets):
        sname = st["name"]
        sdir = OUT_DIR / sname
        sdir.mkdir(parents=True, exist_ok=True)
        t0 = time.time()
        res = all_results[si]
        for mn in mat_names:
            g = geo[mn]; S = g["size"]; nisl = g["nisl"]
            label = g["label"]
            img = res["imgs"][mn]
            fills = res["filled"][mn]
            ih = res["isl_has"][mn]

            if mn == "Floor":
                # 地面：没被本套任何帧看到的区域，先借其它套同样被真实看到的像素；再在已见区域外扩 18px 内做局部金字塔填补；
                # 其余真正不可见（镜头外 / 地平线以上）的远处地面 → 纯黑（源文件世界光为 0，远景地面本就是黑的）
                hole = ~fills
                if hole.any():
                    # 平滑外推（不跨套件借像素：各套灯光状态不同，借来的灯池会在别的帧错位）：
                    # 以本套已见像素做双线性金字塔填补，再用平滑标量场衰减（越远离已见区域越暗，最终归黑），
                    # 被机身挡住的脚印、镜头外/竖屏多露出的远地面都是连续渐变，没有阶梯/锯齿边界。
                    extrap = pyr_fill(img, fills, hole)
                    field = smooth_field(fills, min_size=40)
                    lo, hi = 0.04, 0.42
                    tt = np.clip((field - lo) / (hi - lo), 0.0, 1.0)
                    fade = (tt * tt * (3.0 - 2.0 * tt)).astype(np.float32)
                    img[hole] = extrap[hole] * fade[hole][:, None]
                    fills = np.ones_like(fills)
                out_arr = np.clip(img * 255.0 + 0.5, 0, 255).astype(np.uint8)
                jpg = sdir / ("bake_%s.jpg" % mn)
                Image.fromarray(out_arr, "RGB").save(jpg, "JPEG", quality=opts["quality"], optimize=True, subsampling=0)
                res["imgs"][mn] = img; res["filled"][mn] = fills
                continue

            # 跨套件借用本套完全没看到的岛
            if nisl and (~ih).any():
                for sj, other in enumerate(all_results):
                    if sj == si:
                        continue
                    take = (~ih) & other["isl_has"][mn]
                    if not take.any():
                        continue
                    sel = np.isin(label, np.nonzero(take)[0]) & other["filled"][mn] & ~fills
                    if sel.any():
                        img[sel] = other["imgs"][mn][sel]
                        fills[sel] = True
                    ih = ih | take
            if nisl and (~ih).any():
                mean_col = img[fills].mean(axis=0) if fills.any() else np.array([0.008, 0.008, 0.009], dtype=np.float32)
                sel = np.isin(label, np.nonzero(~ih)[0])
                img[sel] = mean_col
                fills[sel] = True
                ih = np.ones(nisl, dtype=bool)
            # 岛内空洞：金字塔填补
            cand = (~fills) & (label >= 0)
            if cand.any():
                img = pyr_fill(img, fills, cand)
                fills = fills | cand
            # 全图外扩 margin（给滤波/mipmap）
            margin = 6 if S >= 512 else (4 if S >= 256 else 3)
            for _ in range(margin):
                if fills.all():
                    break
                acc = np.zeros((S, S, 3), dtype=np.float32); cnt = np.zeros((S, S), dtype=np.float32)
                for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                    ys0, ys1 = max(0, dy), min(S, S + dy); xs0, xs1 = max(0, dx), min(S, S + dx)
                    yd0, yd1 = max(0, -dy), min(S, S - dy); xd0, xd1 = max(0, -dx), min(S, S - dx)
                    sf = np.zeros((S, S), dtype=bool); sf[yd0:yd1, xd0:xd1] = fills[ys0:ys1, xs0:xs1]
                    si_img = np.zeros((S, S, 3), dtype=np.float32); si_img[yd0:yd1, xd0:xd1] = img[ys0:ys1, xs0:xs1]
                    acc += si_img * sf[..., None]; cnt += sf
                newly = (~fills) & (cnt > 0)
                if not newly.any():
                    break
                img[newly] = acc[newly] / cnt[newly][:, None]
                fills[newly] = True
            out_arr = np.clip(img * 255.0 + 0.5, 0, 255).astype(np.uint8)
            jpg = sdir / ("bake_%s.jpg" % mn)
            Image.fromarray(out_arr, "RGB").save(jpg, "JPEG", quality=opts["quality"], optimize=True, subsampling=0)
            res["imgs"][mn] = img; res["filled"][mn] = fills; res["isl_has"][mn] = ih
        make_preview_sheet(sdir, [m for m in mat_names if m != "Floor"])
        print("VDTM_SET|%s|saved %.1fs" % (sname, time.time() - t0))

    if opts["sets_only"]:
        print("VDTM_PARTIAL|sets_only=%s -> manifest not rewritten" % opts["sets_only"])
        return

    # ---------- 6) manifest + uv 侧车 + stats ----------
    shutil.copyfile(AO_DIR / "ao_uv.bin", OUT_DIR / "bake_uv.bin")
    slots, lut = build_slots_lut(sets, 96, opts["crossfade"])
    manifest = {
        "version": 2,
        "generator": "scripts/blend_bake_cycles.py",
        "source": "data/blend/功放.blend",
        "glb": "docs/assets/models/amp_anim.glb",
        "method": "VDTM: Cycles AgX renders (4 area lights + floor + all specular) reprojected to bake UV layout per island",
        "renderRes": [res_x, res_y],
        "colorSpace": "srgb-display (AgX), load with colorSpace=SRGBColorSpace, flipY=false",
        "uvBin": "bake_uv.bin",
        "uvConvention": "gltf-uv (u right, v down), per-vertex in GLB vertex order; use with texture.channel=1 / flipY=false",
        "sets": [{"name": s["name"], "frames": s["frames"], "center": s["center"], "dir": s["name"]} for s in sets],
        "slots": slots.tolist(),
        "lut": [[round(float(v), 4) for v in lut[f]] for f in range(97)],
        "materials": {},
        "floor": None,
    }
    if floor_obj is not None:
        manifest["floor"] = {
            "rect": list(FLOOR_RECT), "size": sizes["Floor"],
            "tex": {s["name"]: "%s/bake_Floor.jpg" % s["name"] for s in sets},
            "alphaFade": 0.16,
        }
    for mn in [m for m in mat_names if m != "Floor"]:
        manifest["materials"][mn] = {
            "size": sizes[mn],
            "uvOffset": ao_mats[mn]["uvOffset"],
            "count": ao_mats[mn]["count"],
            "mesh": ao_mats[mn]["mesh"],
            "object": ao_mats[mn]["object"],
            "tex": {s["name"]: "%s/bake_%s.jpg" % (s["name"], mn) for s in sets},
        }
    total_bytes = sum(f.stat().st_size for f in OUT_DIR.rglob("*") if f.is_file())
    manifest["totalBytes"] = int(total_bytes)

    # 相机路径（scripts/blend_camera_orbit.py 生成的解析轨道；运行时 amp-anim-entry.js 内嵌同一张表，覆盖 GLB 旧相机动画）
    cam_json = ROOT / "data" / "blend" / "camera_orbit.json"
    if cam_json.exists():
        cj = json.loads(cam_json.read_text(encoding="utf-8"))
        k = []
        for fr in cj.get("frames", []):
            k.append([round(v, 5) for v in fr["pos_g"]] + [round(v, 6) for v in fr["quat_g"]])
        manifest["camera"] = {
            "format": "[px,py,pz,qx,qy,qz,qw] x 96 (frame 1..96), glTF/three world, camera -Z forward +Y up",
            "fovY": cj.get("params", {}).get("fovY16x9Deg", 22.9),
            "params": cj.get("params", {}),
            "k": k,
        }
    (OUT_DIR / "bake_index.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")

    stats = {
        "opts": opts, "totalSeconds": round(time.time() - t_all, 1), "totalBytes": int(total_bytes),
        "slots_lut_sample": {str(f): [slots[f].tolist(), [round(float(v), 3) for v in lut[f]]] for f in (1, 12, 24, 36, 48, 60, 72, 84, 96)},
        "sets": [{"name": r["name"], "owners": r["owners"]} for r in all_results],
        "sizes": sizes,
    }
    STATS_JSON.write_text(json.dumps(stats, ensure_ascii=False, indent=1), encoding="utf-8")
    print("VDTM_DONE|sets=%s|dir=%.1fKB|total=%.1fs" % ([s["name"] for s in sets], total_bytes / 1024.0, time.time() - t_all))


def make_preview_sheet(sdir, mat_names):
    cols = 6; cell = 256
    rows = (len(mat_names) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * cell, rows * cell), (56, 56, 60))
    dr = ImageDraw.Draw(sheet)
    for i, mn in enumerate(mat_names):
        p = sdir / ("bake_%s.jpg" % mn)
        if not p.exists():
            continue
        im = Image.open(p).convert("RGB").resize((cell, cell), Image.LANCZOS)
        x, y = (i % cols) * cell, (i // cols) * cell
        sheet.paste(im, (x, y))
        dr.rectangle([x, y, x + cell - 1, y + cell - 1], outline=(90, 90, 96))
        dr.text((x + 6, y + 6), mn, fill=(255, 220, 120))
    sheet.save(PREVIEW_DIR / ("sheet_%s.jpg" % sdir.name), "JPEG", quality=88)


if __name__ == "__main__":
    main()
