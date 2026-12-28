import struct, json

p = r'F:\Audio\jazzamb-v3\docs\assets\models\amp_anim.glb'
data = open(p, 'rb').read()
clen, ctype = struct.unpack('<II', data[12:20])
j = json.loads(data[20:20+clen])

for i, m in enumerate(j['materials']):
    s = json.dumps(m)
    if 'Texture' in s or 'texture' in s:
        print(i, s[:800])

# find all refs to bufferView
import re
s = json.dumps(j)
print('bufferView occurrences', s.count('"bufferView"'))
# any 'extensions' referencing texture
for k in ['texture', 'Texture']:
    print(k, s.count(k))

# check accessors with byteOffset / normalized etc
acc = j['accessors'][0]
print('accessor0', acc)
# find non-bufferView-based accessors
print('accessors without bufferView', sum(1 for a in j['accessors'] if 'bufferView' not in a))
print('sparse', sum(1 for a in j['accessors'] if 'sparse' in a))

# list which bufferViews are images
imgs = set(im['bufferView'] for im in j['images'])
print('img bvs', len(imgs), min(imgs), max(imgs))
other = [i for i in range(len(j['bufferViews'])) if i not in imgs]
print('other bvs', len(other), 'max', max(other))
# check any accessor points to image bv?
print('accessors pointing to img bv', sum(1 for a in j['accessors'] if a.get('bufferView') in imgs))
print('unreferenced bvs (not accessor, not image):', len(set(range(len(j['bufferViews'])))-imgs-{a.get('bufferView') for a in j['accessors']}))
