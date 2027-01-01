"""Regenerate the two README covers: python3 scripts/render_review_cover.py.
Requires Pillow, NumPy and the Noto CJK / Liberation / DejaVu fonts below.
All geometry uses layout units; rasterize at 4x, export at 2x for HiDPI.
"""
from PIL import Image, ImageDraw as D, ImageFont, ImageFilter, ImageOps
import numpy as np, math
from pathlib import Path
out=Path(__file__).resolve().parents[1]/'docs/assets'
S=4
def xy(coords):
    return tuple(round(value*S) for value in coords)
def sheet(mode, size, color=None):
    return Image.new(mode,xy(size),color)
class Pen:
    def __init__(self, im):
        self.d=D.Draw(im)
    def line(self, coords, fill, width=1):
        self.d.line(xy(coords), fill=fill, width=round(width*S))
    def rectangle(self,coords,fill):
        self.d.rectangle(xy(coords),fill=fill)
    def rounded_rectangle(self,coords,radius,fill):
        self.d.rounded_rectangle(xy(coords),radius*S,fill=fill)
rng=np.random.default_rng(22)
def font(sz,face='sans'):
    files={'sans':'/usr/share/fonts/opentype/noto/NotoSansCJK-Medium.ttc','bold':'/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc','serif':'/usr/share/fonts/truetype/liberation/LiberationSerif-Italic.ttf','mono':'/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf'}
    return ImageFont.truetype(files[face],sz*S,index=2 if face in ('sans','bold') else 0)
def label(draw,x,y,txt,size,color,face='sans'):
    draw.d.text(xy((x,y)),txt,font=font(size,face),fill=color,anchor='lt')
def grain(im,spread):
    a=np.asarray(im.convert('RGB')).astype('float32')
    return Image.fromarray(np.uint8(np.clip(a+rng.normal(0,spread,(*a.shape[:2],1)),0,255)))
def eclipse(w,h,phase):
    w,h=xy((w,h)); y,x=np.ogrid[0:h,0:w];x=(x-w*.52)/(h*.31);y=(y-h*.51)/(h*.31)
    r=np.hypot(x,y); t=np.arctan2(y,x)
    rays=(.48+.14*np.sin(3*t)+.11*np.cos(8*t)+.09*np.sin(17*t)+.05*np.cos(41*t)+.035*np.sin(97*t))
    halo=np.exp(-np.maximum(r-1,0)*(4.7-rays*4.4))*(.48+rays*.45)
    core=(r<1).astype(float)
    v=np.maximum(core,halo)*np.clip((np.hypot(x-phase,y+.04)-.945)*170,0,1)
    v+=.28*np.exp(-np.abs(r-1)*28)*(r>=1)
    a=np.stack([17+np.minimum(239,v*287),22+np.minimum(215,v**1.25*242),24+np.minimum(165,v**1.8*190)],axis=-1)
    return grain(Image.fromarray(np.uint8(np.clip(a,0,255))),2.2)
ivory='#f1ecdd'; orange='#ff9e66'; green='#b5c2b5'
plate=sheet('RGBA',(970,610))
def overlay(im,x,y,angle):
    # Transparent bleed lets the resampler interpolate alpha across the paper edge.
    item=ImageOps.expand(im.convert('RGBA'),border=2*S,fill=(0,0,0,0)).rotate(angle,Image.Resampling.BICUBIC,expand=True)
    shadow=Image.new('RGBA',plate.size); alpha=Image.new('L',plate.size);alpha.paste(item.getchannel('A'),xy((x+5,y+13)));shadow.putalpha(alpha.filter(ImageFilter.GaussianBlur(12*S)).point(lambda a:a*.55));plate.alpha_composite(shadow);plate.alpha_composite(item,xy((x-2,y-2)))
# The photo, contact strip and audio record are separate physical sheets, with different registration.
note=sheet('RGB',(410,166),'#c5b295'); d=Pen(note)
label(d,18,15,'TRANSCRIPT    /    EXCERPT',14,'#474133','mono');label(d,18,54,'活动地点：图书馆二楼',28,'#332f26')
d.line((155,94,288,94),fill='#b64d22',width=3)
for i,l in enumerate((228,319,196)):d.line((20,112+10*i,l,112+10*i),fill='#9d9078',width=2)
overlay(grain(note,1.5),468,366,-6)
photo=sheet('RGB',(500,365),'#e4dfcf'); d=Pen(photo)
photo.paste(eclipse(474,294,.075),xy((13,13)));label(d,17,326,'PLATE  01     /     TOTALITY',17,'#343b33','mono')
overlay(grain(photo,1.15),205,48,-7)
strip=sheet('RGB',(432,121),'#171d1c');d=Pen(strip)
for j,p in enumerate((.49,.29,.12,.04)):
    strip.paste(eclipse(98,80,p),xy((9+j*104,20)))
for i in range(25):
    for y in (5,108): d.rounded_rectangle((5+i*17,y,14+i*17,y+7),2,fill='#9e967b')
overlay(strip,65,342,9)
audio=sheet('RGB',(348,122),'#dadbc7'); d=Pen(audio)
label(d,12,9,'AUDIO  /  SELECTED RANGE',13,'#35473d','mono')
for y in range(40,114,13):d.line((10,y,336,y),fill='#bac1ad')
for x in range(12,337,13):d.line((x,35,x,113),fill='#bdc4b2')
d.rectangle((116,34,220,112),fill='#ecad7c')
for x in range(12,337,2):
    a=abs(math.sin(x*.55)*math.cos(x*.024)*math.sin(x*.071))*37+1
    d.line((x,73-a,x,73+a),fill='#263f38',width=2)
overlay(grain(audio,1.4),268,452,4)
def artwork(w,h,mobile=False):
    bg=sheet('RGBA',(w,h),'#152321')
    if mobile:
        crop=plate.crop(xy((43,35,907,600))).resize(xy((730,477)),Image.Resampling.LANCZOS);bg.alpha_composite(crop,xy((7,314)))
    else:bg.alpha_composite(plate,xy((743,-2)))
    d=Pen(bg);margin=45 if mobile else 62
    d.line((margin,43,margin+42,43),fill=orange,width=5)
    label(d,margin+59,33,'ARK   /   MANAGED AGENTS',20,green,'mono')
    top=89 if mobile else 125
    label(d,margin-4,top,'Media',94 if mobile else 134,ivory,'serif')
    label(d,margin+(244 if mobile else 350),top,'Review',94 if mobile else 134,orange,'serif')
    label(d,margin,top+(109 if mobile else 160),'通用多媒体评审 Agent',45 if mobile else 56,ivory,'bold')
    if not mobile:label(d,margin,top+254,'每项结论，都可以回到原件核对。',28,green)
    yy=h-59;d.line((margin,yy-16,w-margin,yy-16),fill='#52605a')
    label(d,margin,yy,'视频    /    图片    /    音频    /    文本',24 if mobile else 23,ivory)
    if not mobile:label(d,w-351,yy+1,'MEDIA EVIDENCE   /   01',18,green,'mono')
    return bg.convert('RGB').resize((2*w,2*h),Image.Resampling.LANCZOS)
for name,w,h,m in [('review-cover.webp',1680,646,False),('review-cover-mobile.webp',750,851,True)]:
    artwork(w,h,m).save(out/name,lossless=True,method=6)
