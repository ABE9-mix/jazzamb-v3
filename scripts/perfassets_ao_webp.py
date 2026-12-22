# -*- coding: utf-8 -*-
"""perfassets: 把 docs/assets/models/ao 下 AO JPG 转为 WebP（q90, method 6），
同步改写 ao_index.json（materials[*].tex 指向 .webp，新增 textureFormat/textureQuality/totalBytes）。
--delete-jpg 删除原 JPG（Git 历史保留）。

用法：
  python scripts/perfassets_ao_webp.py
  python scripts/perfassets_ao_webp.py --delete-jpg
"""
import argparse
import io
import json
import sys
from pathlib import Path

from PIL import Image

try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
except Exception:
    pass

ROOT = Path(r'F:\Audio\jazzamb-v3')
AO = ROOT / 'docs' / 'assets' / 'models' / 'ao'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--delete-jpg', action='store_true')
    ap.add_argument('--quality', type=int, default=90)
    args = ap.parse_args()

    manifest_path = AO / 'ao_index.json'
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    old_bytes = 0
    new_bytes = 0
    converted = 0
    for name, rec in manifest.get('materials', {}).items():
        rel = rec.get('tex')
        if not rel or not rel.endswith('.jpg'):
            continue
        src = AO / rel
        if not src.exists():
            continue
        dst = src.with_suffix('.webp')
        if not dst.exists() or dst.stat().st_mtime < src.stat().st_mtime:
            im = Image.open(src).convert('RGB')
            buf = io.BytesIO()
            im.save(buf, 'WEBP', quality=args.quality, method=6)
            dst.write_bytes(buf.getvalue())
        rec['tex'] = rel[:-4] + '.webp'
        rec['webpBytes'] = dst.stat().st_size
        old_bytes += src.stat().st_size
        new_bytes += dst.stat().st_size
        converted += 1

    manifest['textureFormat'] = 'webp'
    manifest['textureQuality'] = args.quality
    manifest['totalBytes'] = new_bytes
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding='utf-8')

    if args.delete_jpg:
        for jpg in AO.glob('*.jpg'):
            jpg.unlink()

    print(json.dumps({
        'converted': converted,
        'jpgBytes': old_bytes,
        'webpBytes': new_bytes,
        'ratio': round(new_bytes / old_bytes, 3) if old_bytes else None,
        'jpgKB': round(old_bytes / 1024, 1),
        'webpKB': round(new_bytes / 1024, 1),
        'deletedJpg': args.delete_jpg,
    }, ensure_ascii=False))


if __name__ == '__main__':
    main()
