# -*- coding: utf-8 -*-
"""在 Blender 后台检查 功放.blend：对象、动画、相机、材质。"""
import bpy
import json

out = {}
sc = bpy.context.scene
out["scene"] = {"fps": sc.render.fps, "frame_start": sc.frame_start, "frame_end": sc.frame_end,
                "resolution": [sc.render.resolution_x, sc.render.resolution_y],
                "engine": sc.render.engine, "camera": sc.camera.name if sc.camera else None}

objs = []
for o in bpy.data.objects:
    info = {"name": o.name, "type": o.type, "parent": o.parent.name if o.parent else None,
            "loc": [round(v, 3) for v in o.location], "rot": [round(v, 3) for v in o.rotation_euler],
            "scale": [round(v, 3) for v in o.scale], "dim": [round(v, 3) for v in o.dimensions],
            "anim": None}
    try:
        ad = o.animation_data
        if ad:
            if ad.action:
                info["anim"] = {"action": ad.action.name, "range": list(ad.action.frame_range)}
            if ad.nla_tracks:
                info["anim"] = info["anim"] or {}
                info["anim"]["nla"] = [(t.name, [(s.name, s.action.name if s.action else None,
                                                   list(s.action.frame_range) if s.action else None, s.frame_start, s.frame_end)
                                                  for s in t.strips]) for t in ad.nla_tracks]
            if ad.drivers:
                info["anim"] = info["anim"] or {}
                info["anim"]["drivers"] = len(ad.drivers)
    except Exception as e:
        info["anim_err"] = str(e)
    if o.type == "MESH":
        info["verts"] = len(o.data.vertices) if o.data else 0
        info["mats"] = [m.name if m else None for m in (o.data.materials if o.data else [])]
    if o.type == "CAMERA":
        info["lens"] = o.data.lens
        info["sensor"] = o.data.sensor_width
        info["cam_type"] = o.data.type
        if o.data.dof:
            info["dof"] = o.data.dof.use_dof
    if o.type == "LIGHT":
        info["light"] = o.data.type
    objs.append(info)
out["objects"] = objs

acts = []
for a in bpy.data.actions:
    try:
        paths = {}
        for fc in a.fcurves:
            paths.setdefault(fc.data_path, []).append(fc.array_index)
        acts.append({"name": a.name, "range": list(a.frame_range), "nfc": len(a.fcurves),
                     "paths": {k: sorted(v) for k, v in paths.items()}})
    except Exception as e:
        acts.append({"name": a.name, "err": str(e)})
out["actions"] = acts

out["materials"] = [m.name for m in bpy.data.materials]
out["images"] = [(im.name, im.size[0], im.size[1]) for im in bpy.data.images]
out["collections"] = [c.name for c in bpy.data.collections]

print("<<<JSON>>>")
print(json.dumps(out, ensure_ascii=False, indent=1))
print("<<<END>>>")
