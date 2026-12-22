from PIL import Image, ImageChops, ImageStat
import math
def cmp(a,b):
    A=Image.open(a).convert('RGB'); B=Image.open(b).convert('RGB')
    d=ImageChops.difference(A,B); st=ImageStat.Stat(d)
    mse=sum(x*x for x in st.rms)/3.0
    psnr=99.0 if mse<=1e-9 else 10*math.log10(255*255/mse)
    g=d.convert('L'); h=g.histogram(); tot=sum(h)
    return {'psnr':round(psnr,2),'meanAbs':round(sum(st.mean)/3,3),'max':max(x[1] for x in d.getextrema()),'gt8pct':round(sum(h[9:])/tot*100,4)}
for f in (1,45,72,96):
    print('f%03d jpg->webp'%f, cmp(f'data/animtest/perfassets_base-all_f{f:03d}.png', f'data/animtest/perfassets_final-strong_f{f:03d}.png'),
          '| rerun webp vs final', cmp(f'data/animtest/perfassets_after-strong_f{f:03d}.png', f'data/animtest/perfassets_final-strong_f{f:03d}.png'))
