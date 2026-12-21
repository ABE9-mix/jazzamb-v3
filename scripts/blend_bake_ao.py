# -*- coding: utf-8 -*-
"""Blender Cycles AO 烘焙：把 Juke 功放（功放.blend）逐材质烘出 AO 贴图 + 专用 UV 侧车数据。

用法：
    "C:\\Program Files\\Blender Foundation\\Blender 5.2\\blender.exe" -b --factory-startup ^
        "F:\\Audio\\jazzamb-v3\\data\\blend\\功放.blend" ^
        --python "F:\\Audio\\jazzamb-v3\\scripts\\blend_bake_ao.py" -- --distance 0.10 --samples 48

产物（默认在 docs/assets/models/ao/）：
    ao_Material_XX.jpg      每个材质一张 AO 贴图（灰度；按表面积分 128/256/512/1024，JPEG q88）
                            保存前做一次对比度曲线：out = floor + (1-floor) * in^gamma
                            （默认 gamma=1.8, floor=0.04：压深缝隙/根部中间调，同时把死黑抬到 0.04，
                             配合 aoMapIntensity=1.0 不会出现负遮蔽或纯黑死缝）
    ao_uv.bin               所有材质的新 UV（AO 布局）拼接成的 Float32 数组，glTF 顶点顺序、v 向下
    ao_index.json           材质名 → 贴图 / UV 偏移 / 尺寸 的清单

为什么需要侧车 UV：
    原 GLB 的 TEXCOORD_0 是带重叠、越界的投影 UV（body 面积 1.86 > 1），无法用于 AO 烘焙；
    且 GLB 三角形是 3 顶点/面的独立顶点（index 为 0..N-1），Blender loop i 与 GLB 顶点 i 一一对应，
    所以这里在 Blender 里对每个 mesh 焊接顶点 → Smart UV Project 生成新 UV 布局 → 烘焙 AO，
    再把新 UV 按 loop 顺序写进侧车，运行时挂成 uv1，aoMap.channel = 1 使用，不动原 UV / 不动 GLB。
"""
import json
import math
import os
import struct
import sys
import time
from pathlib import Path

import bpy
import bmesh
import numpy as np
from PIL import Image, ImageDraw

# ----------------------------------------------------------------------------
# 参数
# ----------------------------------------------------------------------------
ROOT = Path(__file__).resolve().parent.parent
DEFAULT_BLEND = ROOT / "data" / "blend" / "功放.blend"
DEFAULT_GLB = ROOT / "docs" / "assets" / "models" / "amp_anim.glb"
DEFAULT_OUT = ROOT / "docs" / "assets" / "models" / "ao"
RAW_DIR = ROOT / "data" / "blend" / "ao_raw"
PREVIEW_DIR = ROOT / "data" / "blend" / "ao_preview"
STATS_JSON = ROOT / "data" / "blend" / "ao_bake_stats.json"
SAVED_BLEND = ROOT / "data" / "blend" / "功放_ao.blend"

SKIP_OBJECT_RE = ("平面", "plane", "ground")
SKIP_MATERIAL_RE = ("材质", "material")

# 分辨率策略：按世界空间表面积（Blender 单位，整机约 1.07 x 0.77 x 0.19）
SIZE_OVERRIDES = {
    "Material_19": 1024,   # 主旋钮（frame 72/96 特写）
    "Material_20": 512,    # 面板铬条
    "Material_21": 512,    # 显示窗玻璃
    "Material_14": 512,    # 黄铜点缀
    "Material_33": 512,
}


def pick_size(area):
    if area >= 0.50:
        return 1024
    if area >= 0.05:
        return 512
    if area >= 0.012:
        return 256
    return 128


def parse_args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    opts = {
        "distance": 0.10,      # world.light_settings.distance（AO 射线距离；整机高约 0.19）
        "samples": 48,
        "angle": 66.0,         # Smart UV Project 角度阈值（度）
        "quality": 88,         # JPEG 质量
        "gamma": 1.8,          # 写 JPG 前的对比度曲线指数（>1 压深缝隙中间调）
        "floor": 0.04,         # AO 下限（避免 0 值导致 aoMapIntensity 无法上探 / 死黑）
        "only": None,          # 逗号分隔的 Material_XX，只烘这些（调试）
        "skip_bake": False,    # 只重导 UV / 重写清单（复用已有 jpg）
    }
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--distance":
            opts["distance"] = float(argv[i + 1]); i += 2
        elif a == "--samples":
            opts["samples"] = int(argv[i + 1]); i += 2
        elif a == "--angle":
            opts["angle"] = float(argv[i + 1]); i += 2
        elif a == "--quality":
            opts["quality"] = int(argv[i + 1]); i += 2
        elif a == "--gamma":
            opts["gamma"] = float(argv[i + 1]); i += 2
        elif a == "--floor":
            opts["floor"] = float(argv[i + 1]); i += 2
        elif a == "--only":
            opts["only"] = [s.strip() for s in argv[i + 1].split(",") if s.strip()]; i += 2
        elif a == "--skip-bake":
            opts["skip_bake"] = True; i += 1
        else:
            i += 1
    return opts


# ----------------------------------------------------------------------------
# GLB 解析（只读）：用于校验 Blender loop ↔ GLB 顶点 一一对应
# ----------------------------------------------------------------------------
def load_glb(path):
    data = Path(path).read_bytes()
    if data[:4] != b"glTF":
        raise RuntimeError("not a GLB: %s" % path)
    off = 12
    clen, _ = struct.unpack_from("<I4s", data, off); off += 8
    j = json.loads(data[off:off + clen]); off += clen
    blen, _ = struct.unpack_from("<I4s", data, off); off += 8
    bin_ = data[off:off + blen]
    acc, bvs = j["accessors"], j["bufferViews"]

    def read(idx, dtype, n):
        a = acc[idx]; bv = bvs[a["bufferView"]]
        start = bv.get("byteOffset", 0) + a.get("byteOffset", 0)
        return np.frombuffer(bin_, dtype=dtype, count=a["count"] * n, offset=start).reshape(a["count"], n)

    out = {}
    for m in j["meshes"]:
        pr = m["primitives"][0]
        at = pr["attributes"]
        mat = j["materials"][pr["material"]]["name"]
        out[mat] = {
            "mesh_name": m["name"],
            "pos": read(at["POSITION"], "<f4", 3).astype(np.float64),
            "uv": read(at["TEXCOORD_0"], "<f4", 2).astype(np.float64),
        }
    return out


# ----------------------------------------------------------------------------
# Cycles
# ----------------------------------------------------------------------------
def setup_cycles(scene, samples):
    scene.render.engine = "CYCLES"
    scene.cycles.samples = samples
    scene.cycles.use_denoising = False
    scene.cycles.use_adaptive_sampling = False
    scene.render.bake.target = "IMAGE_TEXTURES"
    scene.render.bake.use_selected_to_active = False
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
            print("AO_CYCLES|device=GPU|%s|%s" % (dt, [d.name for d in devs if d.use]))
            return dt
        except Exception as e:  # noqa: BLE001
            print("AO_CYCLES|gpu_fail|%s|%r" % (dt, e))
    scene.cycles.device = "CPU"
    print("AO_CYCLES|device=CPU|fallback")
    return "CPU"


# ----------------------------------------------------------------------------
# 单 mesh：焊接 → 新 UV → 烘 AO
# ----------------------------------------------------------------------------
def mesh_world_area(obj):
    me = obj.data
    me.calc_loop_triangles()
    area = 0.0
    for lt in me.loop_triangles:
        area += lt.area
    s = obj.matrix_world.to_scale()
    return area * abs(s.x * s.y)


def prep_mesh(obj, angle_deg, size):
    """焊接重合顶点（保留 loop 顺序）、统一平面着色、新建 AOBake 层并 Smart UV Project。"""
    me = obj.data
    nloops0 = len(me.loops)
    before = np.array([(me.vertices[l.vertex_index].co.x,
                        me.vertices[l.vertex_index].co.y,
                        me.vertices[l.vertex_index].co.z) for l in me.loops], dtype=np.float64)

    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj

    bm = bmesh.new()
    bm.from_mesh(me)
    nv0 = len(bm.verts)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-5)
    nv1 = len(bm.verts)
    bm.to_mesh(me)
    bm.free()
    me.update()

    after = np.array([(me.vertices[l.vertex_index].co.x,
                       me.vertices[l.vertex_index].co.y,
                       me.vertices[l.vertex_index].co.z) for l in me.loops], dtype=np.float64)
    if len(me.loops) != nloops0 or np.abs(before - after).max() > 1e-6:
        raise RuntimeError("welding changed loop order on %s" % obj.name)

    # 原模型是硬边（三角形各自独立顶点）；焊接后保持平面着色
    me.polygons.foreach_set("use_smooth", [False] * len(me.polygons))

    if "UVMap" in me.uv_layers:
        me.uv_layers["UVMap"].active_render = False
    if "AOBake" in me.uv_layers:
        me.uv_layers.remove(me.uv_layers["AOBake"])
    uv = me.uv_layers.new(name="AOBake")
    me.uv_layers.active = uv

    island_margin = max(0.025, 16.0 / float(size))
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(angle_limit=math.radians(angle_deg),
                             island_margin=island_margin,
                             area_weight=0.0,
                             correct_aspect=True,
                             scale_to_bounds=False)
    bpy.ops.object.mode_set(mode="OBJECT")
    me.uv_layers["AOBake"].active_render = True
    me.update()
    return nv0, nv1, island_margin


def bake_material(scene, obj, mat, size, margin, samples, distance, png_path):
    me = obj.data
    scene.world.light_settings.distance = distance
    scene.cycles.samples = samples

    img_name = "AOBake_" + mat.name
    old = bpy.data.images.get(img_name)
    if old:
        bpy.data.images.remove(old)
    img = bpy.data.images.new(img_name, size, size, alpha=False, float_buffer=False)
    img.colorspace_settings.name = "Non-Color"

    nt = mat.node_tree
    node = nt.nodes.get("AOBakeNode")
    if node is None:
        node = nt.nodes.new("ShaderNodeTexImage")
        node.name = "AOBakeNode"
    node.image = img
    node.select = True
    nt.nodes.active = node

    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    t0 = time.time()
    res = bpy.ops.object.bake(type="AO", margin=margin, margin_type="EXTEND",
                              use_clear=True, uv_layer="AOBake", target="IMAGE_TEXTURES")
    dt = time.time() - t0
    if "FINISHED" not in res:
        raise RuntimeError("bake failed on %s: %r" % (mat.name, res))

    png_path = Path(png_path)
    png_path.parent.mkdir(parents=True, exist_ok=True)
    img.filepath_raw = str(png_path)
    img.file_format = "PNG"
    img.save()

    px = np.array(img.pixels[:], dtype=np.float32).reshape(size * size, 4)[:, :3]
    red = px[:, 0]
    cov = red > 0.001
    mapped = red[cov] if cov.any() else np.zeros(1, dtype=np.float32)
    stats = {
        "mean": float(mapped.mean()),
        "p05": float(np.percentile(mapped, 5)),
        "p50": float(np.percentile(mapped, 50)),
        "p95": float(np.percentile(mapped, 95)),
        "coverage": float(cov.mean()),
        "seconds": round(dt, 2),
    }
    return stats


def png_to_jpg(png_path, jpg_path, quality, gamma=1.0, floor=0.0):
    """原始线性 AO（Non-Color PNG）→ 对比度曲线 → 灰度 JPEG。"""
    png_path = Path(png_path); jpg_path = Path(jpg_path)
    jpg_path.parent.mkdir(parents=True, exist_ok=True)
    im = Image.open(png_path).convert("L")
    if abs(gamma - 1.0) > 1e-6 or floor > 0.0:
        a = np.asarray(im, dtype=np.float32) / 255.0
        a = floor + (1.0 - floor) * np.power(np.clip(a, 0.0, 1.0), gamma)
        im = Image.fromarray(np.clip(a * 255.0 + 0.5, 0, 255).astype(np.uint8), "L")
    im.save(jpg_path, "JPEG", quality=quality, optimize=True, progressive=False, subsampling=0)
    return jpg_path.stat().st_size


# ----------------------------------------------------------------------------
# 主流程
# ----------------------------------------------------------------------------
def main():
    opts = parse_args()
    scene = bpy.context.scene
    glb = load_glb(DEFAULT_GLB)
    device = setup_cycles(scene, opts["samples"])

    for d in (DEFAULT_OUT, RAW_DIR, PREVIEW_DIR):
        d.mkdir(parents=True, exist_ok=True)

    objs = []
    for o in bpy.data.objects:
        if o.type != "MESH":
            continue
        nm = (o.name or "").strip()
        if any(nm.lower() == s for s in SKIP_OBJECT_RE):
            continue
        mat = o.data.materials[0] if o.data.materials else None
        if mat is None:
            continue
        mname = (mat.name or "").strip()
        if any(mname.lower() == s for s in SKIP_MATERIAL_RE):
            continue
        objs.append((mname, o))
    objs.sort(key=lambda t: t[0])

    manifest_mats = {}
    uv_chunks = []
    uv_offset = 0  # in floats
    stats_all = {}
    t_start = time.time()

    for mname, obj in objs:
        if opts["only"] and mname not in opts["only"]:
            continue
        mat = obj.data.materials[0]
        entry = glb.get(mname)
        if entry is None:
            raise RuntimeError("material %s not found in GLB" % mname)
        area = mesh_world_area(obj)
        size = SIZE_OVERRIDES.get(mname, pick_size(area))
        margin = max(4, int(round(size / 96.0)))

        nv0, nv1, island_margin = prep_mesh(obj, opts["angle"], size)
        me = obj.data
        nloops = len(me.loops)
        if nloops != len(entry["pos"]):
            raise RuntimeError("loop count mismatch %s: %d vs %d" % (mname, nloops, len(entry["pos"])))

        # 校验原 UVMap / 顶点位置与 GLB 顶点顺序完全一致（GLB = (x, z, -y)，UV = (u, 1-v)）
        co = np.array([(me.vertices[l.vertex_index].co.x,
                        me.vertices[l.vertex_index].co.y,
                        me.vertices[l.vertex_index].co.z) for l in me.loops], dtype=np.float64)
        pos_b = np.stack([co[:, 0], co[:, 2], -co[:, 1]], axis=1)
        uv_b = np.array([(me.uv_layers["UVMap"].data[l.index].uv.x,
                          me.uv_layers["UVMap"].data[l.index].uv.y) for l in me.loops], dtype=np.float64)
        uv_gl = np.stack([uv_b[:, 0], 1.0 - uv_b[:, 1]], axis=1)
        perr = float(np.abs(pos_b - entry["pos"]).max())
        uverr = float(np.abs(uv_gl - entry["uv"]).max())
        if perr > 1e-5 or uverr > 1e-5:
            raise RuntimeError("loop<->GLB mismatch on %s: pos_err=%.6f uv_err=%.6f" % (mname, perr, uverr))

        png_path = RAW_DIR / ("ao_%s.png" % mname)
        jpg_path = DEFAULT_OUT / ("ao_%s.jpg" % mname)
        if opts["skip_bake"] and jpg_path.exists():
            st = {"mean": 0, "p05": 0, "p50": 0, "p95": 0, "coverage": 0, "seconds": 0}
            jpg_bytes = jpg_path.stat().st_size
        else:
            st = bake_material(scene, obj, mat, size, margin, opts["samples"], opts["distance"], png_path)
            jpg_bytes = png_to_jpg(png_path, jpg_path, opts["quality"], opts["gamma"], opts["floor"])

        # 新 UV（AOBake 层）→ u, 1-v（glTF 约定，配合 texture.flipY=false）
        uv_new = np.array([(me.uv_layers["AOBake"].data[l.index].uv.x,
                            1.0 - me.uv_layers["AOBake"].data[l.index].uv.y) for l in me.loops], dtype="<f4")
        uv_chunks.append(uv_new.reshape(-1))
        manifest_mats[mname] = {
            "tex": jpg_path.name,
            "mesh": entry["mesh_name"],
            "object": obj.name,
            "size": size,
            "uvOffset": uv_offset,       # 以 float 计
            "count": int(nloops),        # 顶点数（GLB 顶点顺序）
            "area": round(area, 4),
            "jpgBytes": jpg_bytes,
        }
        uv_offset += uv_new.size
        stats_all[mname] = dict(st, size=size, margin=margin, islandMargin=round(island_margin, 4),
                                jpgBytes=jpg_bytes, welded=[nv0, nv1], posErr=perr, uvErr=uverr)
        print("AO_MAT|%-12s|%-12s|size=%4d|area=%.3f|jpg=%6dB|mean=%.3f|p05=%.3f|p50=%.3f|t=%.2fs" % (
            mname, obj.name, size, area, jpg_bytes, st["mean"], st["p05"], st["p50"], st["seconds"]))

    if opts["only"]:
        print("AO_PARTIAL|only=%s -> manifest not rewritten" % ",".join(opts["only"]))
        return

    uv_all = np.concatenate(uv_chunks).astype("<f4")
    uv_bin_path = DEFAULT_OUT / "ao_uv.bin"
    uv_all.tofile(uv_bin_path)

    manifest = {
        "version": 1,
        "generator": "scripts/blend_bake_ao.py",
        "source": "data/blend/功放.blend",
        "glb": "docs/assets/models/amp_anim.glb",
        "device": device,
        "aoDistance": opts["distance"],
        "samples": opts["samples"],
        "jpegQuality": opts["quality"],
        "aoCurve": {"gamma": opts["gamma"], "floor": opts["floor"]},
        "uvBin": "ao_uv.bin",
        "uvConvention": "gltf-uv (u right, v down), per-vertex in GLB vertex order; use with texture.channel=1 / flipY=false",
        "uvFloats": int(uv_all.size),
        "totalJpgBytes": int(sum(m["jpgBytes"] for m in manifest_mats.values())),
        "materials": manifest_mats,
    }
    (DEFAULT_OUT / "ao_index.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")

    # 预览拼图（QA 用，不进 docs）
    make_preview_sheet(manifest_mats)

    (STATS_JSON).write_text(json.dumps({
        "opts": opts, "device": device, "totalSeconds": round(time.time() - t_start, 1),
        "totalJpgBytes": manifest["totalJpgBytes"], "materials": stats_all,
    }, ensure_ascii=False, indent=1), encoding="utf-8")

    # 保存带 AO UV / 烘焙节点的工作副本
    try:
        bpy.ops.wm.save_as_mainfile(filepath=str(SAVED_BLEND), check_existing=False)
        print("AO_SAVED|%s" % SAVED_BLEND)
    except Exception as e:  # noqa: BLE001
        print("AO_SAVED|failed|%r" % e)

    print("AO_DONE|mats=%d|jpg=%.1fKB|uvbin=%.1fKB|total=%.1fs|device=%s" % (
        len(manifest_mats), manifest["totalJpgBytes"] / 1024.0, uv_bin_path.stat().st_size / 1024.0,
        time.time() - t_start, device))


def make_preview_sheet(manifest_mats):
    keys = sorted(manifest_mats.keys())
    cols = 6
    cell = 256
    rows = (len(keys) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * cell, rows * cell), (16, 16, 18))
    dr = ImageDraw.Draw(sheet)
    for i, k in enumerate(keys):
        im = Image.open(DEFAULT_OUT / manifest_mats[k]["tex"]).convert("L").resize((cell, cell), Image.LANCZOS)
        x, y = (i % cols) * cell, (i // cols) * cell
        sheet.paste(Image.merge("RGB", (im, im, im)), (x, y))
        dr.rectangle([x, y, x + cell - 1, y + cell - 1], outline=(50, 50, 56))
        dr.text((x + 6, y + 6), "%s  %dpx" % (k, manifest_mats[k]["size"]), fill=(255, 210, 90))
    sheet.save(PREVIEW_DIR / "ao_sheet.jpg", "JPEG", quality=88)


if __name__ == "__main__":
    main()
