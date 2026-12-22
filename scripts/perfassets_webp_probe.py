from PIL import Image, ImageChops, ImageStat, ImageFilter
import io, os, glob, math
def psnr(a,b):
    d=ImageChops.difference(a,b)
    st=ImageStat.Stat(d)
    mse=sum(x*x for x in st.rms)/3.0
    if mse<=1e-9: return 99.0
    return 10*math.log10(255*255/mse)
def lapvar(im):
    g=im.convert('L').filter(ImageFilter.Kernel((3,3),[0,1,0,1,-4,1,0,1,0],scale=1,offset=128))
    return ImageStat.Stat(g).var[0]
samples=['docs/assets/models/bake/a/bake_Material_17.jpg','docs/assets/models/bake/a/bake_Material_4.jpg','docs/assets/models/bake/a/bake_Floor.jpg','docs/assets/models/bake/a/bake_Material_20.jpg','docs/assets/models/bake/a/bake_Material_5.jpg','docs/assets/models/bake/a/bake_Material_0.jpg']
for p in samples:
    im=Image.open(p).convert('RGB'); o=os.path.getsize(p); lv=lapvar(im)
    print(os.path.basename(p), im.size, 'jpg', o, 'lapvar', round(lv,1))
    for q in (86,88,90,92):
        buf=io.BytesIO(); im.save(buf,'WEBP',quality=q,method=6)
        w=Image.open(io.BytesIO(buf.getvalue())).convert('RGB')
        buf2=io.BytesIO(); im.save(buf2,'WEBP',quality=q,method=6,use_sharp_yuv=True)
        print('  q%d'%q, buf.tell(), '%.0f%%'%(100*buf.tell()/o), 'psnr %.2f'%psnr(im,w), 'lap %+.1f%%'%(100*(lapvar(w)/lv-1)), '| sharpYUV', buf2.tell(), 'psnr %.2f'%psnr(im,Image.open(io.BytesIO(buf2.getvalue())).convert('RGB')))

