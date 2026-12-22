# -*- coding: utf-8 -*-
"""用本机 ComfyUI（Z-Image-Turbo）生成 05 场景的 4 张背景图 → docs/assets/img/scenes/*.webp"""
import json, time, urllib.request, io, os
from pathlib import Path
from PIL import Image

HOST = "http://127.0.0.1:8188"
OUT = Path(r"F:\Audio\jazzamb-v3\docs\assets\img\scenes")
OUT.mkdir(parents=True, exist_ok=True)
RAW = Path(r"F:\Audio\jazzamb-v3\data\scenes_raw")
RAW.mkdir(parents=True, exist_ok=True)

STYLE = ("cinematic photograph, dark moody atmosphere, deep charcoal shadows, warm amber tungsten highlights, "
         "soft bokeh, 35mm film still, shallow depth of field, photorealistic, no people, no text, no letters, no watermark")
NEG = ("text, letters, typography, watermark, signature, logo, people, person, face, hands, cartoon, illustration, "
       "painting, bright daylight, overexposed, cluttered")

SCENES = {
    "restaurant": "Empty restaurant table for two beside a large window at night, warm pendant lights glowing, wine glasses, folded napkins, blurred city lights bokeh outside, quiet elegant dining room. ",
    "living": "Cozy dim living room at night, soft fabric sofa with cushions, warm floor lamp, low bookshelf, turntable and speaker in the corner, cup on low table, calm and warm. ",
    "bar": "Dark jazz bar at night, backlit shelves of bottles behind a long wooden bar counter, rows of bar stools, amber glow, bokeh light points, intimate moody. ",
    "study": "Quiet study desk at night, warm desk lamp pool of light, open notebook, pen, mug of tea, laptop silhouette, full bookshelf in the background, calm focused. ",
}


def workflow(prompt, seed, w=1024, h=576):
    return {
        "1": {"class_type": "UNETLoader", "inputs": {"unet_name": "z_image_turbo_nvfp4.safetensors", "weight_dtype": "default"}},
        "2": {"class_type": "CLIPLoader", "inputs": {"clip_name": "qwen_3_4b_fp8_mixed.safetensors", "type": "lumina2", "device": "default"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": "ae.safetensors"}},
        "4": {"class_type": "ModelSamplingAuraFlow", "inputs": {"model": ["1", 0], "shift": 3}},
        "5": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["2", 0], "text": prompt}},
        "6": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["2", 0], "text": NEG}},
        "7": {"class_type": "EmptySD3LatentImage", "inputs": {"width": w, "height": h, "batch_size": 1}},
        "8": {"class_type": "KSampler", "inputs": {"model": ["4", 0], "positive": ["5", 0], "negative": ["6", 0],
                                                     "latent_image": ["7", 0], "seed": seed, "steps": 8, "cfg": 1.0,
                                                     "sampler_name": "res_multistep", "scheduler": "simple", "denoise": 1.0}},
        "9": {"class_type": "VAEDecode", "inputs": {"samples": ["8", 0], "vae": ["3", 0]}},
        "10": {"class_type": "SaveImage", "inputs": {"images": ["9", 0], "filename_prefix": "juke_scene_"}},
    }


def post(path, body):
    req = urllib.request.Request(HOST + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req, timeout=60).read())


def get(path, timeout=30):
    return urllib.request.urlopen(HOST + path, timeout=timeout).read()


def seed_for(k):
    h = 2166136261
    for ch in k:
        h = (h ^ ord(ch)) * 16777619 & 0xFFFFFFFF
    return h % 2_000_000_000


def run_one(name, prompt, seed):
    wf = workflow(prompt, seed)
    r = post("/prompt", {"prompt": wf, "client_id": "juke-scenes"})
    if r.get("error"):
        raise RuntimeError(str(r)[:400])
    pid = r["prompt_id"]
    t0 = time.time()
    while True:
        time.sleep(0.8)
        h = json.loads(get(f"/history/{pid}"))
        if pid in h:
            st = h[pid].get("status", {})
            if st.get("status_str") == "error":
                raise RuntimeError(str(st)[:500])
            if st.get("completed"):
                imgs = h[pid]["outputs"]["10"]["images"]
                im = imgs[0]
                data = get(f"/view?filename={im['filename']}&subfolder={im.get('subfolder','')}&type=output", 120)
                img = Image.open(io.BytesIO(data)).convert("RGB")
                img.save(RAW / f"{name}.png")
                # 放大到 1600x900（Lanczos）→ webp
                img = img.resize((1600, 900), Image.LANCZOS)
                img.save(OUT / f"{name}.webp", "WEBP", quality=80, method=6)
                print(f"{name}: ok {int(time.time()-t0)}s size={(OUT / (name + '.webp')).stat().st_size}", flush=True)
                return
        if time.time() - t0 > 600:
            raise RuntimeError("timeout waiting " + name)


def main():
    manifest = []
    for name, motif in SCENES.items():
        dest = OUT / f"{name}.webp"
        if dest.exists() and dest.stat().st_size > 20000:
            print(name, "exists skip", flush=True)
        else:
            prompt = motif + STYLE
            run_one(name, prompt, seed_for("juke-scene-" + name))
        manifest.append({"id": name, "prompt": motif + STYLE, "seed": seed_for("juke-scene-" + name), "file": f"{name}.webp"})
    (OUT / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print("done", flush=True)


if __name__ == "__main__":
    main()
