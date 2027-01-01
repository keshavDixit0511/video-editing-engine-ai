"""Warm floral double exposures from local reference measurements and procedural petals."""
from functools import lru_cache
from bisect import bisect_right
import cv2
import numpy as np


def thumbnail(frame):
    # Remove the analysis canvas padding before comparing overlay shapes.
    valid = cv2.inRange(frame, (0,0,0), (10,10,10))
    x,y,w,h = cv2.boundingRect(cv2.bitwise_not(valid))
    if w<32 or h<32:
        return np.zeros((96,96,3),np.uint8)
    return cv2.resize(frame[y:y+h,x:x+w],(96,96),interpolation=cv2.INTER_AREA)


def lobes(mask):
    """Count broad radial peaks around a connected region, ignoring tiny texture."""
    contours,_ = cv2.findContours(mask,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)
    for contour in contours:
        area = cv2.contourArea(contour)
        if not 340<area<5800:
            continue
        hull = cv2.contourArea(cv2.convexHull(contour))
        if not .38<area/hull<.93:
            continue
        m = cv2.moments(contour)
        center = (m["m10"]/area,m["m01"]/area)
        if not all(13<v<83 for v in center):
            continue
        region = cv2.drawContours(np.zeros_like(mask),[contour],0,255,-1)
        polar = cv2.warpPolar(region,(72,72),center,72,cv2.WARP_FILL_OUTLIERS)
        radii = (polar>0).sum(axis=1)
        r = sum(np.roll(radii,i) for i in range(-2,3))/5
        peaks = (r>np.roll(r,1)) & (r>=np.roll(r,-1))
        peaks &= (r-np.minimum(np.roll(r,5),np.roll(r,-5)))>4
        if 3<=peaks.sum()<=10:
            return True
    return False


def evidence(samples):
    # A screen blend retains background structure while curved highlights change.
    frames = np.asarray(samples)
    base = np.percentile(frames,20,axis=0).astype(np.uint8)
    gray = cv2.cvtColor(base,cv2.COLOR_BGR2GRAY)
    out=[]
    for i,frame in enumerate(frames):
        b,g,r = cv2.split(frame)
        warm = (r>75)&(r>b.astype(int)+38)&(r>g.astype(int)+15)
        if warm.mean()<.32 or (b>180).mean()>.12:
            continue
        mono = cv2.cvtColor(frame,cv2.COLOR_BGR2GRAY)
        if gray.std()<10 or mono.std()<24 or np.corrcoef(gray.ravel(),mono.ravel())[0,1]<.58:
            continue
        light = cv2.subtract(mono,gray)
        blend = (light>26)&warm
        if not .05<blend.mean()<.54 or (light<14).mean()<.25:
            continue
        shape = cv2.morphologyEx(np.uint8(blend)*255,cv2.MORPH_CLOSE,np.ones((5,5),np.uint8))
        # Stationary lettering and a fixed hair accessory aren't changing petals.
        change = cv2.absdiff(frame,frames[i-1]) if i else np.zeros_like(frame)
        pulse = (change.max(axis=2)>38)&warm
        if pulse.mean()>.08:
            out.append((i,lobes(shape),round(float(blend.mean()),3)))
    return out


def detect(samples):
    hits=[]
    for start in range(0,len(samples),30):
        group=samples[start:start+30]
        if len(group)<8:
            break
        hits.extend((i+start,shape,area) for i,shape,area in evidence(group))
    peaks=[i for i,shape,_ in hits if shape]
    if len(peaks)<4 or len(hits)<max(6,len(samples)*.18) or peaks[-1]-peaks[0]<5:
        return None
    return dict(petals=len(peaks),blends=len(hits),times=[i/5 for i in peaks],
                intensity=round(float(np.clip(.35+np.median([a for _,_,a in hits]),.38,.62)),3))

@lru_cache(maxsize=4)
def flower(k):
    """Render a deterministic petal texture once per variety, without external assets."""
    rng=np.random.default_rng(44+k)
    r=rng.uniform
    pi=np.pi
    n=[6,5,7,9][k]
    canvas=np.zeros((500,500,3),'f')
    y,x=np.mgrid[-500:500:2,-500:500:2].astype('f')
    for i in range(n):
        a=i*2*pi/n+r(-.22,.22)+k*.8
        length=r(340,465)
        u=(x*np.cos(a)+y*np.sin(a))/length
        v=(-x*np.sin(a)+y*np.cos(a))/length
        v+=r(-.25,.25)*u**2
        v+=.012*np.sin(u*12+a)+.006*np.sin(u*25+a)
        u=u+.015*np.sin(v*25+a)+.008*np.cos(v*54)+.003*np.sin(v*113)
        t=np.clip(u,0,1)
        b=[.27,.47,.41,.27][k]*r(.83,1.18)*np.maximum(np.sin(pi*t),0)**[.78,.46,.49,.53][k]*(.54+t)
        q=v/(b+.001)
        w=np.clip(q,-1,1)
        vein=(np.abs(w)*.48+t*.49+r(-.14,.14)*np.sin(t*4))
        noise=cv2.resize(rng.normal(size=(70,50)).astype('f'),(500,500),interpolation=cv2.INTER_CUBIC)
        edge=np.abs(w)**6
        fold=.6+.20*np.sin(5*w+a)+.12*np.cos(10*vein+a)+.08*np.cos(19*vein)
        fold+=.11*np.cos(8*t+4*w)+.07*np.sin(14*w+pi*t)
        fold+=.065*np.cos(vein*88)+.035*np.sin(vein*239)+.023*np.cos(vein*417)+.032*noise
        fold+=.23*edge+.21*np.exp(-np.abs(w)*23)
        z=(.33+.8*t)*fold + .15*t**8
        if k==0:z+=.28*np.exp(-((t-.46)/.34)**2)
        if k==1:z=z*.9+.18*np.sin(t*9+w)
        if k==2:z=.54*z+.38*edge+.46*t**10
        z=np.clip(z,0,1)
        fill=cv2.merge([175*z**3,210*z**1.9,255*np.minimum(1,z**.66*1.12)])
        mask=np.clip((b-np.abs(v))*130,0,1)[:,:,None]
        canvas+=mask*(fill-canvas)
    out=np.uint8(np.clip(canvas,0,255))
    for j in range([7,55,11,48][k]):
        a=r(0,2*pi)
        size=r(.48,1)*[232,114,76,98][k]
        t=np.linspace(0,1,32)
        pts=np.int32(.5*np.column_stack((500+size*t*np.cos(a),500+size*t*np.sin(a)-size*.36*t**2)))
        cv2.polylines(out,[pts],False,(68,141,219),int(r(1,3)),cv2.LINE_AA)
        cv2.ellipse(out,tuple(pts[-1]),(int(r(9,20) if k==0 else r(2,6)),int(r(2,5))),np.degrees(a)+35,0,360,(20,38,95) if k==0 else (51,153,246),-1,cv2.LINE_AA)
    out=cv2.GaussianBlur(out,(0,0),1.1)
    return cv2.addWeighted(out,.86,cv2.GaussianBlur(out,(0,0),7),.23,0)


def arrange(plan,profile):
    """Prefer music accents, then recorded transients, then reference cadence."""
    total=plan['frames']
    times=profile.get('times',[])
    if not isinstance(times,list) or not all(isinstance(t,(int,float)) and 0<=t<=180 for t in times):
        raise SystemExit("Invalid flower reference timing.")
    interval=round(np.clip(np.median(np.diff(times))*30,9,20)) if len(times)>1 else 13
    wave=np.asarray(plan.get('waveform',[]),dtype=int)
    beats=sorted(set(round(t) for t in plan.get('music_beats',[]) if 0<t<total))
    origin='music'
    if not beats:
        beats=(np.flatnonzero(np.diff(wave)>=2)+1).tolist()
        origin='recording'
    ticks=[0]
    aligned=0
    while ticks[-1]+interval<total-5:
        target=ticks[-1]+interval
        candidates=[t for t in beats if abs(t-target)<=5 and ticks[-1]+7<=t<=total-6]
        if candidates:
            aligned+=1
        ticks.append(min(candidates,key=lambda t:abs(t-target),default=target))
    plan['flowers']=dict(ticks=ticks+[total],intensity=profile['intensity'],aligned=aligned,
                         timing=origin if aligned else 'reference')
    return f"Floral double exposure with {len(ticks)} blooms. {aligned} changes synced to {origin} accents."


def validate(settings,total):
    if settings is None:
        return
    try:
        ticks=settings['ticks']
        if (0<settings['intensity']<=1 and ticks[0]==0 and ticks[-1]==total
                and all(isinstance(a,int) and a<b for a,b in zip(ticks,ticks[1:]))):
            return
    except (IndexError,KeyError,TypeError):
        pass
    raise SystemExit("Invalid flower timing or intensity. Rebuild the plan.")


class Exposure:
    """Composite over the camera only. Captions and user overlays remain independent."""
    def __init__(self,settings,grade):
        self.ticks=settings['ticks']
        self.exposure=np.empty((960,540,3),'f')
        self.strength=settings['intensity']
        self.grade=grade
        u=np.linspace(0,1,256)
        self.lut=np.uint8(np.clip(np.stack([.035+.79*u**1.30,.017+.886*u**1.22,
                                             .045+1.05*u**1.12],axis=1)*255,0,255)).reshape(256,1,3)
        self.y,self.x=np.mgrid[:160,:90].astype('f')
        self.vignette=np.clip(1-.30*((self.x-45)/45)**2-.27*((self.y-74)/93)**2,.51,1)

    def paint(self,frame,t,eyes,matte):
        from motion import ease
        h,w=frame.shape[:2]
        size=(w,h)
        uncertain=eyes is None
        if uncertain:
            cx,cy=.5,.35
            if matte is not None:
                yy,xx=np.where(matte>.6)
                if len(xx)>.03*matte.size:
                    head=yy<=np.percentile(yy,20)
                    cx=float(np.clip(np.median(xx[head])/matte.shape[1],.2,.8))
                    cy=float(np.clip(np.median(yy[head])/matte.shape[0]+.045,.15,.55))
            eyes=np.float32([[cx-.11,cy],[cx+.11,cy]])
        cx,cy=eyes.mean(axis=0)*[540,960]
        # Fixed scratch resolution keeps working memory bounded at 4K.
        exposure=self.exposure
        exposure.fill(0)
        j=bisect_right(self.ticks,t)-1
        for i in range(max(0,j-1),min(len(self.ticks)-1,j+2)):
            a,b=self.ticks[i:i+2]
            if not a-3<t<b+3:
                continue
            v=(t-a)/(b-a)
            k=(2,0,3,1,2,0,1,3,0,2,1,0)[i%12]
            opacity=self.strength*(.83+.17*np.cos(i*2.1))*ease((t-a+3)/6)*ease((b+3-t)/6)
            if i==0:
                opacity=min(.8,self.strength*1.25)*ease((b+3-t)/6)
            scale=(1,.71,1.03,.88,1.1,.79)[i%6]*(.85+.22*v)*1.5
            dx=(0,-98,69,8,-70,38,98,-90)[i%8]+(v-.5)*86*(-1)**i
            dy=(75,128,189,42,124,-53,105,129)[i%8]-v*64
            matrix=cv2.getRotationMatrix2D((250,250),i*67+v*15,scale)
            matrix[:,2]=[cx+dx,cy+dy]-matrix[:,:2]@[250,250]
            if opacity<=0:
                continue
            layer=cv2.warpAffine(flower(k),matrix,(540,960))
            cv2.addWeighted(exposure,1,layer,opacity,0,dst=exposure,dtype=cv2.CV_32F)
        protect=np.ones_like(self.x)
        for x,y in eyes:
            radius=10 if uncertain else 7
            protect*=1-.84*np.exp(-((self.x-x*90)/12)**2-((self.y-y*160)/radius)**2)
        exposure*=cv2.resize(protect,(540,960))[:,:,None]
        if self.grade:
            frame=cv2.LUT(frame,self.lut)
        shade=self.vignette.copy()
        if matte is not None:
            mask=cv2.resize(matte,(90,160),interpolation=cv2.INTER_AREA)
            if .03<mask.mean()<.97:
                shade*=.31+.69*cv2.GaussianBlur(mask,(5,5),1.1)
        shade*=.24+.76*ease(t/11)
        # Apply the same float mask in strips to avoid a full 4K RGB float buffer.
        factor=cv2.resize(shade,size)
        base=np.empty_like(frame)
        for y in range(0,h,256):
            rows=slice(y,y+256)
            cv2.multiply(frame[rows],cv2.merge([factor[rows]]*3),dst=base[rows],dtype=cv2.CV_8U)
        if getattr(self,"probe",False):
            self.base_sample=cv2.resize(base,(90,160),interpolation=cv2.INTER_AREA)
        layer=cv2.resize(cv2.convertScaleAbs(exposure),size)
        # Screen in byte space, preserving the full-resolution camera detail.
        # These are private buffers. Reuse both to avoid three extra 4K surfaces.
        cv2.bitwise_not(base,dst=base)
        cv2.bitwise_not(layer,dst=layer)
        cv2.multiply(base,layer,dst=base,scale=1/255)
        out=cv2.bitwise_not(base,dst=base)
        glow=cv2.GaussianBlur(cv2.resize(out,(180,320)),(0,0),2.3)
        return cv2.addWeighted(out,.92,cv2.resize(glow,size),.115,-4)
