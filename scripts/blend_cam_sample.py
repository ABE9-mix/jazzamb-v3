# -*- coding: utf-8 -*-
"""采样 功放.blend 的相机/灯光动画：逐帧位置旋转。"""
import bpy
import json
from mathutils import Vector

sc = bpy.context.scene
cam = sc.camera
out = {"frames": [], "lights": {}}
for f in range(1, 97):
    sc.frame_set(f)
    bpy.context.view_layer.update()
    loc = cam.matrix_world.translation
    rot = cam.matrix_world.to_euler()
    # 镜头朝向（Blender 相机看 -Z）
    d = cam.matrix_world.to_3x3() @ Vector((0, 0, -1))
    out["frames"].append({
        "f": f,
        "loc": [round(v, 4) for v in loc],
        "rot": [round(v, 4) for v in rot],
        "dir": [round(v, 4) for v in d],
    })

names = ["面光", "面光.001", "面光.002", "面光.003"]
for n in names:
    o = bpy.data.objects.get(n)
    if not o:
        continue
    arr = []
    for f in range(1, 97, 4):
        sc.frame_set(f)
        bpy.context.view_layer.update()
        energy = None
        try:
            energy = o.data.energy
        except Exception:
            pass
        arr.append({"f": f, "loc": [round(v, 3) for v in o.matrix_world.translation],
                    "rot": [round(v, 3) for v in o.matrix_world.to_euler()], "energy": energy})
    out["lights"][n] = arr

print("<<<JSON>>>")
print(json.dumps(out))
print("<<<END>>>")
