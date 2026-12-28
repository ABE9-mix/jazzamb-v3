# -*- coding: utf-8 -*-
"""从 amp_anim.glb 剥掉 18 张内嵌 PNG（metallicRoughnessTexture，1,002,024B）生成 amp_anim_lod.glb。

bake 主路径里所有材质都被 MeshBasicMaterial + 烘焙贴图替换，原 GLB 的内嵌图用不上。
几何/节点/相机/动画/accessor 字节原样保留；只删 images/textures/samplers 与材质上的
metallicRoughnessTexture 引用，并紧致重排 bufferView（accessor.bufferView 重新编号）。

用法: python scripts/lod_build_glb.py
输出: docs/assets/models/amp_anim_lod.glb + data/m3site/lod-glb-report.json
"""
import json
import struct
from pathlib import Path

ROOT = Path(r"F:\Audio\jazzamb-v3")
SRC = ROOT / "docs" / "assets" / "models" / "amp_anim.glb"
DST = ROOT / "docs" / "assets" / "models" / "amp_anim_lod.glb"
REPORT = ROOT / "data" / "m3site" / "lod-glb-report.json"


def parse(path):
    data = path.read_bytes()
    magic, ver, total = struct.unpack("<III", data[:12])
    assert magic == 0x46546C67 and ver == 2 and total == len(data)
    off = 12
    chunks = []
    while off < total:
        clen, ctype = struct.unpack("<II", data[off:off + 8])
        chunks.append((ctype, data[off + 8:off + 8 + clen]))
        off += 8 + clen
    j = json.loads(chunks[0][1].decode("utf-8"))
    binc = chunks[1][1] if len(chunks) > 1 else b""
    return j, binc


def pad4(b, fill):
    if len(b) % 4:
        b += fill * (4 - len(b) % 4)
    return b


def main():
    j, binc = parse(SRC)
    n_before = SRC.stat().st_size
    assert len(j["images"]) == 18
    img_bv = sorted({im["bufferView"] for im in j["images"]})
    bad = set(img_bv)

    # 1) 紧致重排 bufferView：删掉 image 的 bufferView，其余按原序复制，4 字节对齐
    old_bvs = j["bufferViews"]
    new_bvs = []
    old2new = {}
    out = bytearray()
    for i, bv in enumerate(old_bvs):
        if i in bad:
            continue
        start = bv.get("byteOffset", 0)
        ln = bv["byteLength"]
        chunk = binc[start:start + ln]
        assert len(chunk) == ln
        while len(out) % 4:
            out.append(0)
        nb = dict(bv)
        nb["byteOffset"] = len(out)
        new_bvs.append(nb)
        old2new[i] = len(new_bvs) - 1
        out.extend(chunk)

    for a in j["accessors"]:
        if "bufferView" in a:
            a["bufferView"] = old2new[a["bufferView"]]
        assert "sparse" not in a

    j["bufferViews"] = new_bvs
    j["buffers"][0]["byteLength"] = len(out)
    j["buffers"][0].pop("uri", None)

    # 2) 删 images / textures / samplers + 材质引用
    removed_tex = 0
    for m in j["materials"]:
        pbr = m.get("pbrMetallicRoughness") or {}
        for k in list(pbr.keys()):
            v = pbr[k]
            if isinstance(v, dict) and "index" in v:
                removed_tex += 1
                pbr.pop(k)
        # 其它直接 dct 的贴图槽（没有）
        for k in ("normalTexture", "occlusionTexture", "emissiveTexture", "alphaMap"):
            if k in m:
                removed_tex += 1
                m.pop(k)
        ext = m.get("extensions")
        if ext and "KHR_texture_transform" in ext:
            ext.pop("KHR_texture_transform")
            if not ext:
                m.pop("extensions")
    assert removed_tex == 18, removed_tex
    j.pop("images", None)
    j.pop("textures", None)
    j.pop("samplers", None)

    used = [e for e in j.get("extensionsUsed", []) if e != "KHR_texture_transform"]
    j["extensionsUsed"] = used
    j["extensionsRequired"] = [e for e in j.get("extensionsRequired", []) if e != "KHR_texture_transform"]
    if not j["extensionsRequired"]:
        j.pop("extensionsRequired")

    # 3) 写 GLB
    js = json.dumps(j, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    js = pad4(js, b" ")
    binc2 = pad4(bytes(out), b"\x00")
    total = 12 + 8 + len(js) + 8 + len(binc2)
    with open(DST, "wb") as f:
        f.write(struct.pack("<III", 0x46546C67, 2, total))
        f.write(struct.pack("<II", len(js), 0x4E4F534A))
        f.write(js)
        f.write(struct.pack("<II", len(binc2), 0x004E4942))
        f.write(binc2)

    rep = {
        "srcBytes": n_before, "outBytes": total,
        "removedImageBytes": sum(old_bvs[i]["byteLength"] for i in img_bv),
        "removedImages": 18, "removedTextureRefs": removed_tex,
        "bufferViewsBefore": len(old_bvs), "bufferViewsAfter": len(new_bvs),
        "meshes": len(j["meshes"]), "nodes": len(j["nodes"]),
        "animations": len(j["animations"]), "materials": len(j["materials"]),
        "accessors": len(j["accessors"]),
    }
    REPORT.write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(rep, ensure_ascii=False))


if __name__ == "__main__":
    main()
