"""Parameterized local transitions in portrait space. No downloaded assets."""
import cv2
import numpy as np

CLASSIC=("match","rack","wipe","push","whip","none")
DIRECTIONS={"left":(-1,0),"right":(1,0),"up":(0,-1),"down":(0,1)}
REVEALS=("type-window","iris","diamond","blinds","diagonal","curtain","cross","circle-out","split",
         "checker","dissolve","shutter","bands","sweep","wave")
EFFECTS=("dip","wash","amber","cyan","mono","pixel","split-rgb","blur-x","blur-y",
         "light-leak","film-grain","focus-pull","punch","spin","tilt","shake","pull")
KINDS=CLASSIC+tuple(DIRECTIONS)+REVEALS+EFFECTS


def ease(x):
    x=max(0,min(1,x))
    return x*x*(3-2*x)


def reveal(kind,u,w,h):
    # A small threshold field is enough for soft wipe edges.
    y,x=np.mgrid[0:1:240j,0:1:135j].astype(np.float32)
    dx,dy=abs(x-.5)*2,abs(y-.5)*2
    if kind=="iris": field=np.hypot(dx,dy)/1.415
    elif kind=="circle-out": field=1-np.hypot(dx,dy)/1.415
    elif kind=="diamond": field=(dx+dy)/2
    elif kind=="blinds": field=(x*8)%1
    elif kind=="diagonal": field=(x+y)/2
    elif kind=="curtain": field=dx
    elif kind=="cross": field=np.minimum(dx,dy)
    elif kind=="split": field=dy
    elif kind=="checker": field=((np.floor(x*8)+np.floor(y*14))%2+dx)/2
    elif kind=="shutter": field=1-dy
    elif kind=="bands": field=np.where((y*10).astype(int)%2,x,1-x)
    elif kind=="sweep": field=(np.arctan2(y-.5,x-.5)+np.pi)/(2*np.pi)
    else: field=(x+.07*np.sin(14*y)+.07)/1.14
    return cv2.resize(np.uint8(np.clip((u-field)*24+.5,0,1)*255),(w,h))


class Transition:
    def __init__(self):
        self.previous=None
        self.key=None
        self.window_drawn=False

    def paint(self,frame,t,event):
        self.window_drawn=False
        if not event or event["kind"] in CLASSIC:
            return frame
        kind=event["kind"]
        age=t-event["frame"]
        span=event.get("duration",8)
        strength=event.get("strength",1.)
        h,w=frame.shape[:2]
        if kind in REVEALS or kind in DIRECTIONS:
            if -2<=age<0:
                self.previous=frame.copy()
                self.key=event
            if not 0<=age<span or self.key is not event:
                return frame
            phase=min(1,(age+.25)/span)
            curve=event.get("curve")
            u=phase**2 if curve=="accelerate" else 1-(1-phase)**2 if curve=="brake" else ease(phase)
            old=self.previous
            if kind=="dissolve":
                return cv2.addWeighted(frame,u,old,1-u,0)
            if kind in DIRECTIONS:
                dx,dy=DIRECTIONS[kind]
                out=old.copy()
                n=round(u*(w if dx else h))
                if n:
                    if dx<0: out[:,-n:]=frame[:,:n]
                    elif dx>0: out[:,:n]=frame[:,-n:]
                    elif dy<0: out[-n:]=frame[:n]
                    else: out[:n]=frame[-n:]
                return out
            glyph=getattr(self,"windows",{}).get(event["frame"]) if kind=="type-window" else None
            if glyph is not None:
                self.window_drawn=True
                # Warp into a fixed-size output. Never allocate an enlarged full glyph.
                gh,gw=glyph.shape
                scale=min(.89*w/gw,.4*h/gh)*(.22+u*1.1+5*u**4)
                matrix=np.float32([[scale,0,(w-gw*scale)/2],[0,scale,(h-gh*scale)/2]])
                mask=cv2.warpAffine(glyph,matrix,(w,h))
                # Give even a continuous shot enough separation to read the word.
                old=cv2.convertScaleAbs(old,alpha=1-.46*np.sin(np.pi*u))
                fade=ease((u-.48)/.52)
                mask=cv2.convertScaleAbs(mask,alpha=1-fade,beta=255*fade)
            else:
                mask=reveal("iris" if kind=="type-window" else kind,u,w,h)
            alpha=mask.astype(np.float32)/255
            return cv2.blendLinear(old,frame,1-alpha,alpha)
        k=ease(1-abs(age)*2/span)*strength
        if not k:
            return frame
        if kind=="film-grain":
            noise=np.random.default_rng(round(t*1000)).normal(0,11*k,(h,w)).astype(np.int16)
            return cv2.add(frame,cv2.merge([noise]*3),dtype=cv2.CV_8U)
        if kind in ("light-leak","focus-pull"):
            y,x=np.mgrid[0:1:160j,0:1:90j].astype(np.float32)
            if kind=="light-leak":
                glow=np.exp(-((x-.5-age/span)**2*12+y*y*2))*k
                leak=cv2.resize(np.uint8(glow[:,:,None]*[38,126,212]),(w,h))
                return cv2.add(frame,leak)
            amount=cv2.resize(np.clip(((x-.5)**2+(y-.36)**2-.02)*5*k,0,1),(w,h))
            soft=cv2.GaussianBlur(frame,(0,0),max(1,w/190))
            return cv2.blendLinear(frame,soft,1-amount,amount)
        colors={"dip":(0,0,0),"wash":(255,255,255),"amber":(80,158,255),"cyan":(240,210,75)}
        if kind in colors:
            return cv2.addWeighted(frame,1-k,np.full_like(frame,colors[kind]),k,0)
        if kind=="mono":
            gray=cv2.cvtColor(cv2.cvtColor(frame,cv2.COLOR_BGR2GRAY),cv2.COLOR_GRAY2BGR)
            return cv2.addWeighted(frame,1-k,gray,k,0)
        if kind=="pixel":
            step=1+int(k*32)
            return cv2.resize(cv2.resize(frame,(w//step,h//step),interpolation=cv2.INTER_AREA),
                              (w,h),interpolation=cv2.INTER_NEAREST)
        if kind=="split-rgb":
            for channel,shift in ((0,1),(2,-1)):
                frame[:,:,channel]=np.roll(frame[:,:,channel],int(22*k)*shift,axis=1)
            return frame
        if kind in ("blur-x","blur-y"):
            size=1+2*int(32*k)
            return cv2.blur(frame,(size,1) if kind=="blur-x" else (1,size))
        angle={"spin":36,"tilt":-8}.get(kind,0)*k
        scale=1+k*{"spin":.65,"tilt":.24,"shake":.09,"pull":-.12}.get(kind,.3)
        matrix=cv2.getRotationMatrix2D((w/2,h/2),angle,scale)
        if kind=="shake":
            matrix[:,2]+=k*np.array([np.sin(age*4)*28,np.cos(age*5)*32])
        return cv2.warpAffine(frame,matrix,(w,h),borderMode=cv2.BORDER_REFLECT_101)


def key_value(keys,t,default):
    if not keys:
        return default
    prev=keys[0]
    for row in keys[1:]:
        if t<=row[0]:
            u=ease((t-prev[0])/(row[0]-prev[0]))
            return [a+(b-a)*u for a,b in zip(prev[1:],row[1:])]
        prev=row
    return prev[1:]
