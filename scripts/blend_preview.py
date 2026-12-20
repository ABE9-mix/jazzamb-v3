# -*- coding: utf-8 -*-
"""渲染 功放.blend 若干帧预览（低分辨率，快速引擎）。"""
import bpy
import sys

sc = bpy.context.scene
# 选引擎：优先 EEVEE（快），失败再 Workbench
try:
    engines = [e.identifier for e in bpy.types.RenderSettings.bl_rna.properties['engine'].enum_items]
except Exception:
    engines = []
print("ENGINES:", engines)
pick = None
for e in ("BLENDER_EEVEE_NEXT", "BLENDER_EEVEE", "BLENDER_WORKBENCH"):
    if e in engines:
        pick = e
        break
if pick is None:
    pick = sc.render.engine
try:
    sc.render.engine = pick
except Exception as ex:
    print("set engine fail", ex)
print("USING ENGINE:", sc.render.engine)

sc.render.resolution_x = 640
sc.render.resolution_y = 360
sc.render.resolution_percentage = 100
sc.render.image_settings.file_format = 'PNG'
try:
    sc.render.film_transparent = False
except Exception:
    pass

frames = [1, 16, 32, 48, 64, 80, 96]
outdir = r"F:\Audio\jazzamb-v3\data\blend\preview"
import os
os.makedirs(outdir, exist_ok=True)
for f in frames:
    sc.frame_set(f)
    sc.render.filepath = os.path.join(outdir, "f%03d.png" % f)
    try:
        bpy.ops.render.render(write_still=True)
        print("rendered", f)
    except Exception as ex:
        print("render fail", f, ex)
        break
