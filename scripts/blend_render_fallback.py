# -*- coding: utf-8 -*-
"""Fallback 静帧：用当前 功放.blend（新轨道相机）以 Cycles 渲染 frame 1 / 72 / 96 的高清 Beauty，
输出到 docs/assets/img/fallback/f01.webp、f72.webp、f96.webp（2560×1440，16:9，WebP q88，单张 ≤ 400KB）。

画面 = 完整 Cycles 渲染（4 盏面光 + 黑色微反光地面 `平面` 的灯池/机身柔影 + 纯黑世界背景，AgX 视图变换），
与 VDTM 烘焙帧同机位、同色调；页面在模型加载失败/性能不足时可整屏 object-fit:cover 展示。

用法：
  blender -b --factory-startup data/blend/功放.blend --python scripts/blend_render_fallback.py
"""
import json
import os
import time
from pathlib import Path

import bpy
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "docs" / "assets" / "img" / "fallback"
RAW_DIR = ROOT / "data" / "blend" / "fallback_raw"
FRAMES = [(1, "f01"), (72, "f72"), (96, "f96")]
RES_X, RES_Y = 2560, 1440
SAMPLES = 512
WEBP_Q = 88
MAX_BYTES = 400 * 1024


def main():
    sc = bpy.context.scene
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    RAW_DIR.mkdir(parents=True, exist_ok=True)

    # OPTIX → CUDA → CPU
    prefs = bpy.context.preferences.addons["cycles"].preferences
    dev_ok = False
    for dt in ("OPTIX", "CUDA"):
        try:
            prefs.compute_device_type = dt
            prefs.refresh_devices()
            devs = list(prefs.devices)
            if any(d.type == dt for d in devs):
                for d in devs:
                    d.use = (d.type == dt)
                sc.cycles.device = "GPU"
                dev_ok = True
                print("FB_DEVICE|%s" % dt)
                break
        except Exception as e:  # noqa: BLE001
            print("FB_DEVICE_FAIL|%s|%r" % (dt, e))
    if not dev_ok:
        sc.cycles.device = "CPU"
        print("FB_DEVICE|CPU")

    sc.render.engine = "CYCLES"
    sc.cycles.samples = SAMPLES
    sc.cycles.use_adaptive_sampling = True
    sc.cycles.adaptive_threshold = 0.01
    sc.cycles.use_denoising = True
    try:
        sc.cycles.denoiser = "OPENIMAGEDENOISE"
    except Exception:
        pass
    sc.render.resolution_x = RES_X
    sc.render.resolution_y = RES_Y
    sc.render.resolution_percentage = 100
    sc.render.film_transparent = False
    sc.view_settings.view_transform = "AgX"
    sc.view_settings.look = "None"
    sc.view_settings.exposure = 0.0
    sc.view_settings.gamma = 1.0
    sc.render.image_settings.file_format = "PNG"
    sc.render.image_settings.color_mode = "RGB"
    sc.render.image_settings.color_depth = "8"

    info = []
    for frame, name in FRAMES:
        sc.frame_set(frame)
        png = RAW_DIR / ("%s.png" % name)
        t0 = time.time()
        sc.render.filepath = str(png)
        bpy.ops.render.render(write_still=True)
        dt = time.time() - t0
        im = Image.open(png).convert("RGB")
        webp = OUT_DIR / ("%s.webp" % name)
        q = WEBP_Q
        while True:
            im.save(webp, "WEBP", quality=q, method=6)
            if webp.stat().st_size <= MAX_BYTES or q <= 70:
                break
            q -= 3
        info.append({"frame": frame, "file": webp.name, "w": im.width, "h": im.height, "bytes": webp.stat().st_size,
                     "q": q, "render_s": round(dt, 1)})
        print("FB_SAVED|frame=%d|%s|%dx%d|%dB|q=%d|render=%.1fs" % (frame, webp.name, im.width, im.height, webp.stat().st_size, q, dt))

    (RAW_DIR / "fallback_info.json").write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")
    print("FB_DONE|total=%.1fKB" % (sum(i["bytes"] for i in info) / 1024.0))


if __name__ == "__main__":
    main()
