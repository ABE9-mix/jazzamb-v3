# -*- coding: utf-8 -*-
"""perfassets: 把 docs/assets/models/bake 下 6 套 Cycles 烘焙 JPG 转为 WebP（q90, method 6），
同步改写 bake_index.json 的贴图路径与 totalBytes；--delete-jpg 删除原 JPG（Git 历史保留）。

用法：
  python scripts/perfassets_bake_webp.py            # 生成 webp + 改写 manifest（保留 jpg）
  python scripts/perfassets_bake_webp.py --delete-jpg
"""
import argparse
import io
import json
import os
import sys
from pathlib import Path

from PIL import Image

try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
except Exception:
    pass

ROOT = Path(r'F:\Audio\jazzamb-v3')
BAKE = ROOT / 'docs' / 'assets' / 'models' / 'bake'
QUALITY = 90
METHOD = 6


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--delete-jpg', action='store_true')
    ap.add_argument('--quality', type=int, default=QUALITY)
    args = ap.parse_args()

    manifest_path = BAKE / 'bake_index.json'
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))

    old_bytes = 0
    new_bytes = 0
    converted = 0
    for si, sd in enumerate(manifest['sets']):
        sdir = BAKE / sd['dir']
        for src in sorted(sdir.glob('*.jpg')):
            dst = src.with_suffix('.webp')
            if dst.exists() and dst.stat().st_mtime >= src.stat().st_mtime:
                old_bytes += src.stat().st_size
                new_bytes += dst.stat().st_size
                converted += 1
                continue
            im = Image.open(src).convert('RGB')
            buf = io.BytesIO()
            im.save(buf, 'WEBP', quality=args.quality, method=METHOD)
            dst.write_bytes(buf.getvalue())
            old_bytes += src.stat().st_size
            new_bytes += dst.stat().st_size
            converted += 1

    # 改写 manifest 中的贴图路径
    for rec in manifest.get('materials', {}).values():
        tex = rec.get('tex')
        if isinstance(tex, dict):
            for k, v in list(tex.items()):
                if isinstance(v, str) and v.endswith('.jpg'):
                    tex[k] = v[:-4] + '.webp'
    floor = manifest.get('floor') or {}
    if isinstance(floor.get('tex'), dict):
        for k, v in list(floor['tex'].items()):
            if isinstance(v, str) and v.endswith('.jpg'):
                floor['tex'][k] = v[:-4] + '.webp'

    # totalBytes = manifest + uv + 全部贴图
    uv_size = (BAKE / manifest.get('uvBin', 'bake_uv.bin')).stat().st_size
    manifest_tmp = json.dumps(manifest, ensure_ascii=False, indent=1).encode('utf-8')
    manifest['totalBytes'] = new_bytes + uv_size + len(manifest_tmp)
    manifest['textureFormat'] = 'webp'
    manifest['textureQuality'] = args.quality
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding='utf-8')

    if args.delete_jpg:
        for si, sd in enumerate(manifest['sets']):
            for src in (BAKE / sd['dir']).glob('*.jpg'):
                src.unlink()

    print(json.dumps({
        'converted': converted,
        'jpgBytes': old_bytes,
        'webpBytes': new_bytes,
        'ratio': round(new_bytes / old_bytes, 3),
        'jpgMB': round(old_bytes / 1048576, 3),
        'webpMB': round(new_bytes / 1048576, 3),
        'totalBytes': manifest['totalBytes'],
        'deletedJpg': args.delete_jpg,
    }, ensure_ascii=False))


if __name__ == '__main__':
    main()
