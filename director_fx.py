"""Pick local cutaways, protect skin tones, animate insets and hand-linked callouts."""
from pathlib import Path
import re

import cv2
import numpy as np

from local_analysis import offline,signature
from decisions import tokens,COMMON

IMAGES={".jpg",".png",".webp",".jpeg"}
MOVIES={".mov",".mp4",".mkv",".webm",".m4v",".avi"}
ROOT=Path(__file__).resolve().parent


def cutaways(folder,decision,work):
    assets=sorted(p for p in folder.glob("*") if p.is_file() and p.suffix.lower() in IMAGES|MOVIES)
    if not assets:
        return []
    captions=decision["captions"]
    text=[" ".join(line["text"] for line in captions[max(0,i-1):i+2]) for i in range(len(captions))]
    scores=offline("match",work,dict(text=text,assets=[signature(p) for p in assets]))
    picks=[]
    for i,line in enumerate(captions):
        frame=line["frame"]
        if frame<30 or frame>decision["frames"]-30:
            continue
        for p in assets:
            if p.name not in scores:
                continue
            tags=tokens(p.stem.replace("_"," "))-COMMON
            tags={x for x in tags if len(x)>=3 or x in {"ai","vr","3d"}}
            literal=bool(tokens(line["text"])&tags)
            score=scores[p.name][i]
            if not literal and score<.254:
                continue
            picks.append((score+.14*literal,frame,p.name,literal))
    accepted=[]
    for value,t,name,literal in sorted(picks,reverse=True):
        if any(abs(t-x["frame"])<160 or x["asset"]==name for x in accepted):
            continue
        end=min(t+62,decision["frames"]-6)
        accepted.append(dict(frame=t,end=end,asset=name,reason="keyword" if literal else "visual match",
                         score=round(value-.14*literal,3)))
    return sorted(accepted,key=lambda x:x["frame"])


def grade(samples,style):
    ref=[style["color_reference"]] if "color_reference" in style else style["measurements"]
    base=np.median([x["bgr"] for x in samples],axis=0)
    target=np.median([x.get("bgr",[120]*3) for x in ref],axis=0)
    # Correct a modest neutral cast, then borrow only part of the reference tint.
    tint=np.clip(.18*(base.mean()-base)+.15*(target-target.mean()),-7,7)
    level=np.median([s["light"] for s in samples])
    brightness=np.clip((120-level)*.18,-10,12)+np.clip((target.mean()-base.mean())*.06,-4,4)
    contrast=np.median([s["contrast"] for s in samples])
    gain=float(np.clip(1+.004*(np.median([r.get("contrast",52) for r in ref])-contrast),.94,1.09))
    return dict(offset=np.round(tint+brightness,2).tolist(),contrast=round(gain,3))


def interpolate(samples,frame):
    rows=[s for s in samples if s["hands"]]
    nearest=sorted(rows,key=lambda x:abs(x["t"]*30-frame))[:2]
    if not nearest or abs(nearest[0]["t"]*30-frame)>13:
        return None
    if len(nearest)==1:
        return nearest[0]["hands"][0]
    a,b=nearest
    scale=np.clip((frame/30-a["t"])/(b["t"]-a["t"]),0,1)
    p=np.array(a["hands"][0])
    q=min(b["hands"],key=lambda other:np.linalg.norm(np.array(other)-p))
    return (p*(1-scale)+np.array(q)*scale).tolist()


class Effects:
    def __init__(self, decision,folder,style,samples):
        self.plan,self.folder,self.samples=decision,folder,samples
        self.cap=self.asset=self.picture=None
        self.outgoing=None
        self.count=0
        self.hue=tuple(reversed(style["accent"]))
        self.table=None
        grade=decision.get("grade")
        if grade:
            indices=np.arange(256,dtype=np.float32)[:,None]
            self.table=np.uint8(np.clip((indices-128)*grade["contrast"]+128+grade["offset"],0,255)).reshape(256,1,3)
        logo=ROOT/"Brand assets"/"logo.png"
        self.logo=cv2.imread(str(logo),cv2.IMREAD_UNCHANGED) if logo.exists() else None
        if self.logo is not None and self.logo.ndim==3:
            scale=min(148/self.logo.shape[1],92/self.logo.shape[0])
            self.logo=cv2.resize(self.logo,None,fx=scale,fy=scale)
        else:
            self.logo=None

    def close(self):
        if self.cap:
            self.cap.release()

    def insert(self,frame,shot,i):
        asset=self.folder/shot["asset"]
        if asset!=self.asset:
            self.close()
            self.asset=asset
            self.cap=None
            if asset.suffix.lower() in IMAGES:
                self.picture=cv2.imread(str(asset))
            else:
                self.cap=cv2.VideoCapture(str(asset))
                self.picture=None
                self.pos=-1
        elapsed=i-shot["frame"]
        length=shot["end"]-shot["frame"]
        progress=elapsed/length
        if self.cap:
            # Speed ramp on silent cutaway footage only. Dialogue never changes speed.
            fps=self.cap.get(cv2.CAP_PROP_FPS) or 30
            target=int((progress+.065*np.sin(2*np.pi*progress))*length*fps/30)
            while self.pos<target:
                ok,f=self.cap.read()
                self.pos+=1
                if not ok:
                    break
                self.picture=f
        if self.picture is None:
            return
        pic=self.picture
        h,w=frame.shape[:2]
        amount=min(1,(elapsed+1)/7,(length-elapsed)/7)
        amount=1-(1-amount)**3
        ih,iw=pic.shape[:2]
        if iw/ih>.83:
            # Pop a wide screen forward with a gentle perspective tilt, preserving the edges.
            layer=cv2.GaussianBlur(cv2.resize(frame,(90,160)),(13,13),0)
            layer=cv2.resize(layer,(w,h))*.43
            width=w*(.78+.12*amount)
            height=min(h*.6,width*ih/iw)
            x=(w-width)/2
            y=h*.42-height/2
            d=height*.09*(1-progress)
            pts=np.float32([[x,y+d],[w-x,y],[w-x,y+height],[x,y+height-d]])
            transform=cv2.getPerspectiveTransform(np.float32([[0,0],[iw,0],[iw,ih],[0,ih]]),pts)
            overlay=cv2.warpPerspective(pic,transform,(w,h))
            cv2.fillConvexPoly(layer,pts.astype(np.int32),0)
            overlay=cv2.add(overlay,np.uint8(layer))
        else:
            scale=max(w/iw,h/ih)*(1+.06*progress)
            overlay=cv2.warpAffine(pic,np.float32([[scale,0,(w-iw*scale)/2],[0,scale,(h-ih*scale)/2]]),(w,h))
        cv2.addWeighted(frame,1-amount,overlay,amount,0,dst=frame)
        self.count+=1

    def apply(self,frame,i,source,event):
        if self.table is not None:
            toned=cv2.LUT(frame,self.table)
            # Partial protection on skin-like chroma, independent of luminance.
            small=cv2.resize(frame,(135,240))
            skin=cv2.inRange(cv2.cvtColor(small,cv2.COLOR_BGR2YCrCb),(0,131,77),(255,177,133))
            cv2.copyTo(cv2.addWeighted(frame,.60,toned,.40,0),cv2.resize(skin,(1080,1920),interpolation=cv2.INTER_NEAREST),toned)
            frame=toned
        shot=next((s for s in self.plan["cutaways"] if s["frame"]<=i<s["end"]),None)
        if shot:
            self.insert(frame,shot,i)
        else:
            for call in self.plan["callouts"]:
                age=i-call["frame"]
                if not 0<=age<29:
                    continue
                anchor=interpolate(self.samples,source) or call["anchor"]
                x=int(np.clip(anchor[0]*1080,140,885))
                y=int(np.clip(anchor[1]*1920-120,300,1420))
                pct=call["percent"]
                u=min(1,(age+1)/9,(29-age)/6)
                if pct is not None:
                    x,y=827,805
                    cv2.circle(frame,(x,y),90,(26,23,22),-1,cv2.LINE_AA)
                    cv2.ellipse(frame,(x,y),(79,79),-90,0,360*u*pct/100,self.hue,10,cv2.LINE_AA)
                    label=str(pct)+"%"
                    size=cv2.getTextSize(label,cv2.FONT_HERSHEY_DUPLEX,1.35,3)[0][0]
                    cv2.putText(frame,label,(x-size//2,y+15),cv2.FONT_HERSHEY_DUPLEX,1.35,(255,255,255),3,cv2.LINE_AA)
                else:
                    for k in range(5):
                        theta=-2.5+k*.47
                        vec=np.array([np.cos(theta),np.sin(theta)])
                        cv2.line(frame,tuple(np.int32([x,y]+vec*28)),tuple(np.int32([x,y]+vec*(28+52*u))),self.hue,8,cv2.LINE_AA)
        if event and event["kind"]=="wipe":
            age=i-event["frame"]
            if age==-1:
                self.outgoing=frame.copy()
            if 0<=age<6 and self.outgoing is not None:
                x=int((age+1)*219)
                mask=np.zeros(frame.shape[:2],np.uint8)
                cv2.fillConvexPoly(mask,np.int32([[x,0],[1080,0],[1080,1920],[x-180,1920]]),255)
                cv2.copyTo(self.outgoing,mask,frame)
                cv2.line(frame,(x,0),(x-180,1920),self.hue,32,cv2.LINE_AA)
            if age>=6:
                self.outgoing=None
        if self.logo is not None:
            h,w=self.logo.shape[:2]
            dest=frame[172:172+h,74:74+w]
            alpha=self.logo[:,:,3:4]/255 if self.logo.shape[2]==4 else 1
            dest[:]=self.logo[:,:,:3]*alpha+dest*(1-alpha)
        return frame
