# -*- coding: utf-8 -*-
"""导出 功放.blend 的动画到 GLB（相机 + 灯光 + 模型），用于 WebGL 回放。"""
import bpy
import inspect

out = r"F:\Audio\jazzamb-v3\data\blend\amp_anim.glb"

# 全部选中
bpy.ops.object.select_all(action='SELECT')

kw = dict(filepath=out, export_format='GLB', use_selection=False,
          export_animations=True, export_cameras=True, export_lights=True,
          export_apply=True, export_yup=True)
# 打印可用参数，便于确认
props = set(bpy.ops.export_scene.gltf.get_rna_type().properties.keys())
print("HAS export_animation_mode:", 'export_animation_mode' in props)
if 'export_animation_mode' in props:
    kw['export_animation_mode'] = 'ACTIONS'
for k in ('export_frame_range', 'export_frame_step', 'export_force_sampling', 'export_nla_strips',
          'export_optimize_animation_size', 'export_anim_slide_to_zero', 'export_bake_animation'):
    if k in props:
        print("prop", k, "ok")

try:
    bpy.ops.export_scene.gltf(**kw)
    print("EXPORT OK", out)
except Exception as e:
    print("EXPORT FAIL:", repr(e))
    # 回退：去掉可选参数
    kw2 = dict(filepath=out, export_format='GLB', export_animations=True, export_cameras=True)
    try:
        bpy.ops.export_scene.gltf(**kw2)
        print("EXPORT OK (fallback)", out)
    except Exception as e2:
        print("EXPORT FAIL2:", repr(e2))
