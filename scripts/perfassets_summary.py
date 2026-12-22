# -*- coding: utf-8 -*-
"""汇总 data/animtest/perfassets_*.json 的实测指标（便于填写简报）。"""
import glob
import json
import os
import sys

ROOT = r'F:\Audio\jazzamb-v3'
try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
except Exception:
    pass

names = ['base', 'base-all', 'final-strong', 'weak2g', 'savedata', 'medium',
         'retry-manifest', 'retry-uv', 'retry-glb', 'retry-tex-a', 'fail-bg-tex',
         'fail-manifest-all', 'nobake-pbr', 'nobake-pbr-webp', 'index-integ']
for n in names:
    p = os.path.join(ROOT, 'data', 'animtest', 'perfassets_%s.json' % n)
    if not os.path.exists(p):
        continue
    r = json.load(open(p, encoding='utf-8'))
    st = (r.get('ready_state') or {}).get('stats') or {}
    bg = st.get('bg') or {}
    print('%-18s ready=%s mode=%s tier=%s conc=%s readyB=%d afterB=%d failhits=%d' % (
        n, r['ready'], st.get('mode'), bg.get('tier'), bg.get('concurrency'),
        r['net_at_ready']['bytes'], r['net_after']['bytes'], len(r.get('fail_hits', []))))


def dirsize(rel):
    tot = 0
    for p in glob.glob(os.path.join(ROOT, rel, '**', '*'), recursive=True):
        if os.path.isfile(p):
            tot += os.path.getsize(p)
    return tot


for rel in ['docs/assets', 'docs/assets/models/bake', 'docs/assets/models/ao', 'docs/assets/models/bake/a',
            'docs/assets/models/ao', 'docs/demo', 'docs']:
    print('%-34s %.2f MB' % (rel, dirsize(rel) / 1048576.0))
for f in ['docs/assets/models/ao/ao_index.json', 'docs/assets/models/bake/bake_index.json',
          'docs/assets/js/amp-anim.js', 'docs/assets/models/amp_anim.glb',
          'docs/assets/env/studio_small_08_1k.hdr']:
    print('%-48s %d B' % (f, os.path.getsize(os.path.join(ROOT, f))))
