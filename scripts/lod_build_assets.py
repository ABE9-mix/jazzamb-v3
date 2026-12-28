# -*- coding: utf-8 -*-
"""生成 LOD 烘焙贴图层（docs/assets/models/bake_lod）。

把 bake/ 的 6 套 210 张 webp 按 1/4 线性尺寸（面积 1/16）用 LANCZOS 缩小 + WebP q75；
生成同 schema 的 bake_lod_index.json（uvBin 复用 ../bake/bake_uv.bin，不复制第二份）。

用法: python scripts/lod_build_assets.py [--scale 0.25] [--quality 75]
"""
import argparse
import json
import os
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(r"F:\Audio\jazzamb-v3")
SRC = ROOT / "docs" / "assets" / "models" / "bake"
DST = ROOT / "docs" / "assets" / "models" / "bake_lod"
REPORT = ROOT / "data" / "m3site" / "lod-assets-report.json"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scale", type=float, default=0.25)
    ap.add_argument("--quality", type=int, default=75)
    args = ap.parse_args()

    sets = ["a", "b", "c", "d", "e", "f"]
    DST.mkdir(parents=True, exist_ok=True)

    sizes = {}
    per_set = {}
    total = 0
    for s in sets:
        os.makedirs(DST / s, exist_ok=True)
        fs = sorted(os.listdir(SRC / s))
        st = 0
        for f in fs:
            src = SRC / s / f
            dst = DST / s / f
            im = Image.open(src)
            w, h = im.size
            nw = max(1, int(round(w * args.scale)))
            nh = max(1, int(round(h * args.scale)))
            im2 = im.resize((nw, nh), Image.LANCZOS)
            im2.save(dst, "WEBP", quality=args.quality, method=6)
            sizes.setdefault((w, h), (nw, nh))
            st += dst.stat().st_size
        per_set[s] = st
        total += st
        print(s, len(fs), "files", kbd(st))

    # manifest
    idx = json.loads((SRC / "bake_index.json").read_text(encoding="utf-8"))
    for name, rec in idx["materials"].items():
        w = rec["size"]
        rec["size"] = sizes.get((w, w), (max(1, round(w * args.scale)), max(1, round(w * args.scale))))[0]
    idx["floor"]["size"] = sizes.get((idx["floor"]["size"], idx["floor"]["size"]),
                                     (max(1, round(idx["floor"]["size"] * args.scale)),) * 2)[0]
    idx["totalBytes"] = total
    idx["textureQuality"] = args.quality
    idx["lod"] = {"level": 1, "scale": args.scale, "of": "../bake/bake_index.json",
                  "note": "LOD layer: 1/4 linear size (1/16 pixels) LANCZOS + WebP; same sets/slots/lut/uv as HD"}
    idx["uvBin"] = "../bake/bake_uv.bin"
    # camera block is only reference metadata for humans; drop from lod manifest to keep it slim
    idx.pop("camera", None)
    idx.pop("method", None)
    idx.pop("renderRes", None)
    idx.pop("colorSpace", None)
    idx.pop("uvConvention", None)
    idx.pop("generator", None)
    idx.pop("source", None)
    idx.pop("glb", None)
    idx["lodGenerator"] = "scripts/lod_build_assets.py"

    out = DST / "bake_lod_index.json"
    out.write_text(json.dumps(idx, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print("manifest", out.stat().st_size, "bytes")

    report = {
        "scale": args.scale, "quality": args.quality,
        "perSet": per_set, "totalTextureBytes": total,
        "manifestBytes": out.stat().st_size,
        "hdTotalBytes": json.loads((SRC / "bake_index.json").read_text(encoding="utf-8")).get("totalBytes"),
        "sizeMap": {f"{k[0]}": v for k, v in sizes.items()},
    }
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))


def kbd(n):
    return f"{n/1024:.1f}KB"


if __name__ == "__main__":
    main()
