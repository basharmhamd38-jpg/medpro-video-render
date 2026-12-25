#!/usr/bin/env python3
import math, subprocess, sys, os, glob, json
from PIL import Image, ImageDraw, ImageFont

W,H=1080,1920
FPS=24
BASE=os.path.dirname(os.path.abspath(__file__))
def _dur(path):
    out=subprocess.check_output(["ffprobe","-v","error","-show_entries","format=duration","-of","csv=p=0",path])
    return float(out.strip())
DUR=[_dur(os.path.join(BASE,"audio",f"seg{i}.mp3")) for i in range(1,10)]
json.dump({"durations":DUR},open(os.path.join(BASE,"timings.json"),"w"))
GAP=0.22
STARTS=[]
t=0.15
for d in DUR:
    STARTS.append(t); t+=d+GAP
TOTAL=t+0.7
print("starts",STARTS,"total",TOTAL,file=sys.stderr)

def _find_font(*names):
    for name in names:
        hits=sorted(glob.glob(f"/usr/share/fonts/**/{name}",recursive=True))
        if hits: return hits[0]
    raise FileNotFoundError(f"none of {names} found under /usr/share/fonts")
# fonts-noto-core (GitHub runner) ships Bold/Regular only; ExtraBold is in
# fonts-noto-extra, so fall back instead of crashing with IndexError.
FB=_find_font("NotoSansArabic-ExtraBold.ttf","NotoSansArabic-Bold.ttf","NotoSansArabic-Regular.ttf")
FR=_find_font("NotoSansArabic-Bold.ttf","NotoSansArabic-Regular.ttf","NotoSansArabic-ExtraBold.ttf")
print("fonts:",FB,FR,file=sys.stderr)
_cache={}
def font(size,bold=True):
    k=(size,bold)
    if k not in _cache: _cache[k]=ImageFont.truetype(FB if bold else FR,size)
    return _cache[k]

NAVY=(10,17,34); PANEL=(17,28,52); WHITE=(245,247,250); YEL=(255,201,60)
RED=(224,49,49); GREEN=(35,178,96); LGREEN=(120,230,160); SAND=(232,214,160)
BLUE=(70,140,255); ORANGE=(255,140,40)

def txt(d,xy,s,size,color=WHITE,anchor="mm",stroke=0):
    d.text(xy,s,font=font(size),fill=color,anchor=anchor,direction="rtl",language="ar",
           stroke_width=stroke,stroke_fill=(0,0,0))
def pill(d,box,fill,outline=None,width=3,r=26):
    d.rounded_rectangle(box,radius=r,fill=fill,outline=outline,width=width)
def clamp(x,a=0,b=1): return max(a,min(b,x))
def lerp(a,b,p): return a+(b-a)*p
def ease(p): p=clamp(p); return p*p*(3-2*p)

def flag_syria(d,x,y,w=64):
    h=w*0.62
    d.rectangle([x,y,x+w,y+h/3],fill=(0,122,61))
    d.rectangle([x,y+h/3,x+w,y+2*h/3],fill=(255,255,255))
    d.rectangle([x,y+2*h/3,x+w,y+h],fill=(20,20,20))
    for i in range(3):
        cx=x+w*(0.28+0.22*i); cy=y+h/2; r=w*0.055
        d.ellipse([cx-r,cy-r,cx+r,cy+r],fill=(206,17,38))
    d.rectangle([x,y,x+w,y+h],outline=(0,0,0),width=2)

def flag_israel(d,x,y,w=64):
    h=w*0.62
    d.rectangle([x,y,x+w,y+h],fill=(255,255,255),outline=(0,0,0),width=2)
    d.rectangle([x,y+h*0.14,x+w,y+h*0.30],fill=(0,56,184))
    d.rectangle([x,y+h*0.70,x+w,y+h*0.86],fill=(0,56,184))
    cx,cy,r=x+w/2,y+h/2,w*0.16
    for s in (1,-1):
        pts=[(cx+r*math.cos(math.radians(-90*s+120*i)),cy+r*math.sin(math.radians(-90*s+120*i))) for i in range(3)]
        d.polygon(pts,outline=(0,56,184),width=3)

def soldier(d,x,y,s=1.0,color=GREEN):
    r=13*s
    d.ellipse([x-r,y-34*s-r,x+r,y-34*s+r],fill=(242,201,160),outline=(0,0,0),width=max(1,int(2*s)))
    d.arc([x-r,y-40*s-r,x+r,y-28*s+r],180,360,fill=color,width=max(2,int(7*s)))
    d.rounded_rectangle([x-15*s,y-30*s,x+15*s,y+18*s],radius=int(8*s),fill=color,outline=(0,0,0),width=max(1,int(2*s)))
    d.line([x-8*s,y+18*s,x-10*s,y+42*s],fill=(30,40,30),width=max(2,int(7*s)))
    d.line([x+8*s,y+18*s,x+10*s,y+42*s],fill=(30,40,30),width=max(2,int(7*s)))

def tank(d,x,y,s=1.0,color=(96,110,70),flip=1):
    d.rounded_rectangle([x-58*s,y-6*s,x+58*s,y+26*s],radius=int(14*s),fill=(45,48,45),outline=(0,0,0),width=3)
    for i in range(5):
        cx=x-40*s+i*20*s
        d.ellipse([cx-8*s,y+2*s,cx+8*s,y+18*s],fill=(150,150,150))
    d.rounded_rectangle([x-52*s,y-30*s,x+52*s,y-2*s],radius=int(10*s),fill=color,outline=(0,0,0),width=3)
    d.rounded_rectangle([x-26*s,y-52*s,x+24*s,y-28*s],radius=int(10*s),fill=color,outline=(0,0,0),width=3)
    d.line([x+20*s*flip,y-44*s,x+92*s*flip,y-52*s],fill=(35,38,35),width=max(3,int(9*s)))

CITIES={"دمشق":(540,430),"القنيطرة":(300,820),"درعا":(470,1030),"السويداء":(760,980)}
PATH=[(215,1135),(300,820),(470,1030),(760,980),(650,760),(545,578)]
def path_point(frac):
    segs=[]; total=0
    for a,b in zip(PATH,PATH[1:]):
        L=math.hypot(b[0]-a[0],b[1]-a[1]); segs.append(L); total+=L
    dist=clamp(frac)*total
    for (a,b),L in zip(zip(PATH,PATH[1:]),segs):
        if dist<=L:
            p=dist/L if L else 0
            return (lerp(a[0],b[0],p),lerp(a[1],b[1],p))
        dist-=L
    return PATH[-1]

def draw_map(img,d,front,phase,p,tsec):
    # territory
    poly=[(150,1160),(185,720),(270,430),(440,300),(700,285),(925,390),(955,780),(885,1160)]
    d.polygon(poly,fill=SAND,outline=(120,95,55),width=6)
    # texture dots
    for i in range(60):
        x=200+((i*137)%720); y=340+((i*211)%780)
        d.ellipse([x,y,x+7,y+7],fill=(214,192,132))
    # occupied shading overlay
    ov=Image.new("RGBA",(W,H),(0,0,0,0)); od=ImageDraw.Draw(ov)
    if phase>=2:
        r=60+130*ease(p if phase==2 else 1)
        x,y=CITIES["القنيطرة"]; od.ellipse([x-r,y-r*0.8,x+r,y+r*0.8],fill=(224,49,49,105))
    if phase>=3:
        r=55+120*ease(p if phase==3 else 1)
        x,y=CITIES["درعا"]; od.ellipse([x-r,y-r*0.8,x+r,y+r*0.8],fill=(224,49,49,105))
    if phase>=4:
        x,y=CITIES["السويداء"]; r=150
        od.ellipse([x-r,y-r*0.82,x+r,y+r*0.82],outline=(224,49,49,230),width=16)
    if phase>=5:
        od.line([(650,760),(545,578)],fill=(224,49,49,90),width=110)
    img.paste(Image.alpha_composite(img.convert("RGBA"),ov).convert("RGB"),(0,0))
    d=ImageDraw.Draw(img)
    # route: remaining dashed, completed solid
    pts=[path_point(i/100) for i in range(101)]
    for i in range(0,100,2):
        if i/100>front:
            d.line([pts[i],pts[i+1]],fill=(160,60,50),width=7)
    done=[pt for i,pt in enumerate(pts) if i/100<=front]
    if len(done)>1: d.line(done,fill=RED,width=16,joint="curve")
    # arrowhead at front
    fx,fy=path_point(front); bx,by=path_point(max(0,front-0.03))
    ang=math.atan2(fy-by,fx-bx)
    for da in (2.6,-2.6):
        d.line([(fx,fy),(fx+52*math.cos(ang+da),fy+52*math.sin(ang+da))],fill=RED,width=16)
    # defenders before Damascus
    if phase>=5:
        n=int(10+38*ease(p if phase==5 else 1)) if phase<6 else 48
        if phase>=6: n=48
        for i in range(n):
            row=i//12; col=i%12
            x=365+col*32+(12 if row%2 else 0); y=618+row*34
            soldier(d,x,y,0.52,GREEN)
        flag_syria(d,492,500,86)
    # tanks + soldiers advancing
    for k,off in enumerate((0,0.055,0.11)):
        if front-off<0.01: continue
        x,y=path_point(front-off)
        bob=math.sin(tsec*9+k*2)*3
        tank(d,x+(k-1)*46,y+bob,0.82,(96,110,70),1)
    for k in range(6):
        if front-0.02-k*0.018<0.01: continue
        x,y=path_point(front-0.02-k*0.018)
        soldier(d,x+((k%3)-1)*44,y+52,0.55,(70,90,130))
    fx,fy=path_point(front)
    flag_israel(d,fx-34,fy-118,68)
    # cities
    for name,(x,y) in CITIES.items():
        reached=(name=="القنيطرة" and phase>=2) or (name=="درعا" and phase>=3)
        besieged=(name=="السويداء" and phase>=4)
        col=RED if reached else (ORANGE if besieged else GREEN)
        if name=="دمشق":
            # star marker
            pts2=[]
            for i in range(10):
                r=30 if i%2==0 else 13; a=-math.pi/2+i*math.pi/5
                pts2.append((x+r*math.cos(a),y+r*math.sin(a)))
            d.polygon(pts2,fill=YEL,outline=(0,0,0),width=3)
            flag_syria(d,x+52,y-58,72)
        else:
            d.ellipse([x-19,y-19,x+19,y+19],fill=col,outline=WHITE,width=5)
            if not reached: flag_syria(d,x+26,y-64,54)
        lx=x; ly=y-58 if name!="دمشق" else y+62
        if name=="القنيطرة": lx,ly=x-8,y-66
        if name=="درعا": lx,ly=x,y+62
        if name=="السويداء": lx,ly=x,y+66
        pill(d,[lx-96,ly-34,lx+96,ly+34],(10,17,34),WHITE,3,18)
        txt(d,(lx,ly),name,40,WHITE)
    # compass / south label
    txt(d,(120,330),"شمال",30,WHITE,stroke=2)
    return d

def counter_value(tsec):
    keys=[(STARTS[2],250),(STARTS[3],3200),(STARTS[4],7800),(STARTS[5],13900),
          (STARTS[6],18500),(STARTS[7],64200),(STARTS[8],91700),(TOTAL,128940)]
    if tsec<=keys[0][0]: return keys[0][1]
    for (t0,v0),(t1,v1) in zip(keys,keys[1:]):
        if tsec<=t1:
            return int(lerp(v0,v1,ease((tsec-t0)/(t1-t0))))
    return keys[-1][1]

def engagement_panel(d,tsec,highlight_comment=True):
    pill(d,[45,1335,1035,1855],PANEL,(60,90,150),3,34)
    txt(d,(540,1392),"جيش حماية سوريا",46,LGREEN)
    txt(d,(540,1468),f"{counter_value(tsec):,}",74,YEL)
    txt(d,(540,1528),"جندي مدافع",32,WHITE)
    # comment rule biggest
    pulse=0.5+0.5*math.sin(tsec*6)
    pill(d,[80,1560,1000,1652],(0,110,60) if pulse>0.35 else (0,90,50),YEL,5,26)
    txt(d,(540,1606),"كل تعليق: جندي مدافع",52,WHITE)
    rules=[("كل لايك: جندي",305,1718),("كل متابعة: 10 جنود",775,1718),
           ("كل مشاركة: دبابة",305,1802),("كل حفظ: عربتين مدرعتين",775,1802)]
    for s,x,y in rules:
        pill(d,[x-215,y-36,x+215,y+36],(24,40,74),(70,100,160),2,20)
        txt(d,(x,y),s,33,WHITE)

def header(d,day=None):
    txt(d,(540,82),"خيال : محاكاة حرب - الجزء الثاني",48,YEL,stroke=2)
    if day:
        pill(d,[760,128,1010,208],RED,WHITE,3,24)
        txt(d,(885,168),day,46,WHITE)

def frame(tsec):
    img=Image.new("RGB",(W,H),NAVY)
    d=ImageDraw.Draw(img)
    # bg gradient bands + dots
    for y in range(0,H,8):
        c=int(10+14*y/H)
        d.line([(0,y),(W,y)],fill=(c,int(c*1.5),int(c*2.6)))
    for i in range(90):
        x=(i*173)%W; y=(i*269)%H
        d.ellipse([x,y,x+4,y+4],fill=(45,65,105))
    phase=0
    for i,s in enumerate(STARTS):
        if tsec>=s: phase=i
    p=clamp((tsec-STARTS[phase])/DUR[phase])

    if phase==0:
        txt(d,(540,300),"خيال : محاكاة حرب",86,YEL,stroke=3)
        pill(d,[330,400,750,500],RED,WHITE,4,30)
        txt(d,(540,450),"الجزء الثاني",58,WHITE)
        # leader silhouette with ?
        d.ellipse([440,620,640,820],fill=(28,38,64),outline=(90,120,180),width=5)
        txt(d,(540,718),"؟",120,WHITE)
        d.rounded_rectangle([400,830,680,1080],radius=70,fill=(28,38,64),outline=(90,120,180),width=5)
        txt(d,(540,1185),"الجيش جاهز...",64,WHITE,stroke=2)
        txt(d,(540,1285),"ناقصنا القائد!",72,RED,stroke=2)
        for row in range(3):
            for col in range(9):
                soldier(d,190+col*88,1470+row*120,1.05,GREEN)
        txt(d,(540,1845),"انتهت المهلة...",44,YEL)
        return img

    if phase==1:
        header(d)
        # breaking banner flashing
        flash=int(tsec*2.2)%2==0
        pill(d,[45,150,1035,300],RED if flash else (170,25,25),WHITE,5,28)
        txt(d,(540,198),"عاجل",58,YEL)
        txt(d,(540,262),"الجيش الإسرائيلي يعلن الحرب على سوريا",47,WHITE)
        d=draw_map(img,d,0.04+0.03*ease(p),phase,p,tsec)
        pill(d,[120,1210,960,1310],(10,17,34),RED,4,26)
        txt(d,(540,1260),"القوات بدأت تتحرك!",56,RED)
        engagement_panel(d,tsec)
        return img

    # map phases 2..8
    fronts={2:(0.07,0.27),3:(0.27,0.47),4:(0.47,0.67),5:(0.67,1.0),6:(1.0,1.0),7:(1.0,1.0),8:(1.0,1.0)}
    a,b=fronts[phase]; front=lerp(a,b,ease(p))
    days={2:"اليوم 1",3:"اليوم 3",4:"اليوم 5",5:"اليوم 7",6:"اليوم 7",7:"اليوم 7",8:"اليوم 7"}
    header(d,days[phase])
    d=draw_map(img,d,front,phase,p,tsec)

    captions={2:"عبور الحدود والسيطرة على القنيطرة",3:"التقدم في درعا",
              4:"السويداء محاصرة",5:"القوات على أبواب دمشق!"}
    if phase in captions:
        pill(d,[70,1195,1010,1305],(10,17,34),YEL,4,26)
        txt(d,(540,1250),captions[phase],46,WHITE)
        engagement_panel(d,tsec)
        return img

    if phase==6:
        pill(d,[45,1195,1035,1315],(0,90,50),YEL,4,26)
        txt(d,(540,1238),"اكتب اسم محافظتك أو دولتك بالتعليقات",44,WHITE)
        txt(d,(540,1292),"اللي رح تفزع لنصرة سوريا والإسلام",40,YEL)
        # faza map panel: chips lighting sequentially
        pill(d,[45,1335,1035,1855],PANEL,(60,90,150),3,34)
        txt(d,(300,1395),"خريطة الفزعة",48,LGREEN)
        txt(d,(800,1395),f"{counter_value(tsec):,}",58,YEL)
        names=["حلب","حمص","إدلب","حماة","اللاذقية","طرطوس","الحسكة","دير الزور","الأردن","لبنان","العراق","مصر"]
        lit=int(ease(p)*len(names))+1
        for i,name in enumerate(names):
            col=i%4; row=i//4
            x=905-col*235; y=1500+row*108
            on=i<lit
            pill(d,[x-105,y-42,x+105,y+42],(0,122,61) if on else (24,40,74),YEL if on else (70,100,160),4 if on else 2,22)
            txt(d,(x,y),name,40,WHITE if on else (140,155,180))
            if on: flag_syria(d,x-88,y-58,44)
        txt(d,(540,1818),"كل تعليق: جندي بينضم لجيش حماية سوريا",40,YEL)
        return img

    if phase==7:
        pill(d,[45,1195,1035,1305],(10,17,34),YEL,4,26)
        txt(d,(540,1250),"كتائب المحافظات تتشكل!",54,LGREEN)
        pill(d,[45,1335,1035,1855],PANEL,(60,90,150),3,34)
        txt(d,(330,1395),"لوحة صدارة الكتائب",44,WHITE)
        txt(d,(815,1395),f"{counter_value(tsec):,}",56,YEL)
        rows=[("كتيبة حلب",18420),("كتيبة حمص",15930),("كتيبة إدلب",14275),("كتيبة حماة",11860)]
        for i,(name,val) in enumerate(rows):
            y=1478+i*72
            txt(d,(830,y),name,40,WHITE if i==0 else (210,220,240))
            bw=int(430*ease(clamp(p*1.6-i*0.12))*val/18420)
            d.rounded_rectangle([300,y-20,300+bw,y+20],radius=18,fill=YEL if i==0 else GREEN)
            txt(d,(185,y),f"{int(val*ease(clamp(p*1.6-i*0.12))):,}",34,YEL)
        pill(d,[80,1752,1000,1838],(0,110,60),YEL,5,24)
        txt(d,(540,1795),"منشن 3 من أصحابك: سرية كاملة تنضم للجيش",40,WHITE)
        return img

    # phase 8 finale vote
    pill(d,[45,1185,1035,1325],(10,17,34),RED,4,26)
    txt(d,(540,1232),"هل يكفي جيشنا لحماية دمشق؟",54,WHITE)
    txt(d,(540,1292),"علّق الآن وكن جزءاً من الجيش",42,YEL)
    pill(d,[45,1345,1035,1855],PANEL,(60,90,150),3,34)
    txt(d,(540,1402),"وين يكون خط الدفاع الأول عن دمشق؟",46,LGREEN)
    opts=[("الكسوة",42),( "داريا",33),("قطنا",25)]
    for i,(name,pct) in enumerate(opts):
        x=850-i*310; y=1535
        pill(d,[x-140,y-62,x+140,y+62],(0,110,60) if i==0 else (24,40,74),YEL if i==0 else (70,100,160),5 if i==0 else 3,26)
        txt(d,(x,y-18),name,52,WHITE)
        txt(d,(x,y+34),f"{int(pct*ease(p))}٪",36,YEL)
    txt(d,(540,1662),"اكتب اختيارك بالتعليقات",46,WHITE)
    txt(d,(540,1728),"الأكثر تصويتاً هو خط الدفاع في الجزء الثالث",40,YEL)
    txt(d,(540,1805),f"جيش حماية سوريا: {counter_value(tsec):,} جندي",44,LGREEN)
    return img

def main():
    out=os.path.join(BASE,"silent.mp4")
    cmd=["ffmpeg","-y","-f","rawvideo","-pix_fmt","rgb24","-s",f"{W}x{H}","-r",str(FPS),
         "-i","-","-an","-c:v","libx264","-preset","medium","-crf","19","-pix_fmt","yuv420p",out]
    proc=subprocess.Popen(cmd,stdin=subprocess.PIPE,stderr=subprocess.DEVNULL)
    n=int(TOTAL*FPS)
    for i in range(n):
        im=frame(i/FPS)
        proc.stdin.write(im.tobytes())
        if i%240==0: print(i,"/",n,file=sys.stderr)
    proc.stdin.close(); proc.wait()
    print("done",out,proc.returncode,file=sys.stderr)
    # contact sheet frames
    for idx,tt in enumerate([s+1.2 for s in STARTS]):
        frame(tt).save(os.path.join(BASE,f"frame-{idx}.jpg"),quality=85)

if __name__=="__main__":
    main()
