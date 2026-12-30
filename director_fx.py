"""Pick local cutaways, protect skin tones, animate insets and hand-linked callouts."""
from pathlib import Path

import cv2
import creative
import motion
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
    if not captions:
        return []
    if decision.get("model_free"):
        scores={p.name:[0.]*len(captions) for p in assets}
    else:
        text=[" ".join(line["text"] for line in captions[max(0,i-1):i+2]) for i in range(len(captions))]
        scores=offline("match",work,dict(text=text,assets=[signature(p) for p in assets]))
    tags = {}
    for p in assets:
        if p.name in scores:
            words = tokens(p.stem.replace("_"," "))-COMMON
            tags[p.name] = {x for x in words if len(x)>=3 or x in {"ai","vr","3d"}}
    picks=[]
    for i,line in enumerate(captions):
        frame=line["frame"]
        if frame<30 or frame>decision["frames"]-30:
            continue
        words = tokens(line["text"])
        for name,keywords in tags.items():
            literal = bool(words & keywords)
            sample=scores[name][i]
            score=sample["score"] if isinstance(sample,dict) else sample
            index=sample["index"] if isinstance(sample,dict) else 0
            if not literal and score<.254:
                continue
            picks.append((score+.14*literal,frame,name,literal,index))
    from collections import Counter
    from reference_library import digest
    sizes={p.name:p.stat().st_size for p in assets}
    counts=Counter(sizes.values())
    hashes={}
    used=set()
    accepted=[]
    for value,t,name,literal,index in sorted(picks,reverse=True):
        if any(abs(t-x["frame"])<160 or x["asset"]==name for x in accepted):
            continue
        # Hash only plausible duplicates that would actually make the cut.
        if counts[sizes[name]]>1:
            if name not in hashes:
                hashes[name]=digest(folder/name)
            if hashes[name] in used:
                continue
            used.add(hashes[name])
        # Return to the speaker at a phrase boundary whenever practical.
        boundaries=[line["frame"] for line in captions if 34<=line["frame"]-t<=74]
        end=min(min(boundaries,key=lambda f:abs(f-t-55),default=t+55),decision["frames"]-6)
        accepted.append(dict(frame=t,end=end,asset=name,reason="keyword" if literal else "visual match",
                         placement="auto",match_frame=index,score=round(value-.14*literal,3)))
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
    bias,contrast=creative.GRADES.get(style.get("grade_name"),creative.GRADES["natural"])
    amount=float(np.clip(style.get("grade_amount",1),0,1.4))
    return dict(offset=np.round((tint+brightness+bias)*amount,2).tolist(),
                contrast=round(1+(gain*contrast-1)*amount,3))


def shot_light(spans,samples,amount):
    """Use a constant, bounded exposure correction per kept shot to avoid pumping."""
    levels=[[s["light"] for s in samples if a<=s["t"]*30<b] for a,b in spans]
    valid=[v for row in levels for v in row if 25<v<225]
    if len(spans)<2 or not valid:
        return []
    target=np.median(valid)
    keys=[]
    for (a,_),row in zip(spans,levels):
        level=np.median(row) if len(row)>=3 else target
        adjustment=round(float(np.clip((target-level)*.2,-7,7))*np.clip(amount,0,1)) if 25<level<225 else 0
        keys.append([a,int(adjustment)])
    return keys if any(delta for _,delta in keys) else []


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


def fit_box(iw,ih,width,height):
    scale=min(width/iw,height/ih)
    return max(1,round(iw*scale)),max(1,round(ih*scale))


def framed(frame,pic,progress,amount,hue,look):
    """Show every pixel on a softened backdrop with a restrained animated mat."""
    h,w=frame.shape[:2]
    ih,iw=pic.shape[:2]
    # Derive the background palette from the insert itself. Blur on a small canvas.
    backdrop=cv2.GaussianBlur(cv2.resize(pic[:,:,:3],(54,96)),(31,31),0)
    tone=np.full_like(backdrop,(25,19,14))
    layer=cv2.resize(cv2.addWeighted(backdrop,.38,tone,.72,0),(w,h))
    pw,ph=fit_box(iw,ih,int(w*.82),int(h*.49))
    x=(w-pw)//2
    y=int(h*.385-ph/2+(1-amount)*120)
    if look=="editorial":
        cv2.rectangle(layer,(x-14,y-14),(x+pw+13,y+13),(228,239,246),-1)
    elif look=="impact":
        cv2.rectangle(layer,(x+19,y+19),(x+pw+19,y+ph+19),hue,-1)
    image=cv2.resize(pic,(pw,ph),interpolation=cv2.INTER_AREA if pw<iw else cv2.INTER_LINEAR)
    dest=layer[y:y+ph,x:x+pw]
    if image.shape[2]==4:
        a=image[:,:,3:4].astype(np.float32)/255
        dest[:]=image[:,:,:3]*a+dest*(1-a)
    else:
        dest[:]=image
    if look!="clean":
        # Focus brackets draw on as the picture settles, then hold.
        length=int(min(75,pw*.14,ph*.14)*min(1,progress*5))
        for sx,sy in ((1,1),(-1,-1)):
            ax=x-34 if sx==1 else x+pw+34
            ay=y-34 if sy==1 else y+ph+34
            cv2.polylines(layer,[np.int32([[ax+sx*length,ay],[ax,ay],[ax,ay+sy*length]])],
                          False,hue,6,cv2.LINE_AA)
    return layer


class Effects:
    def __init__(self, decision,folder,style,samples):
        self.plan,self.folder,self.samples=decision,folder,samples
        self.cap=self.asset=self.picture=None
        self.outgoing=None
        self.transition=motion.Transition()
        self.count=0
        self.look=style.get("look","clean")
        self.hue=tuple(reversed(style["accent"]))
        self.table=None
        self.grade_buffers=None
        grade=decision.get("grade")
        if grade:
            indices=np.arange(256,dtype=np.float32)[:,None]
            base=(indices-128)*grade["contrast"]+128+grade["offset"]
            self.light=grade.get("light_keys",[])
            self.tables={delta:np.uint8(np.clip(base+delta,0,255)).reshape(256,1,3)
                         for delta in {0,*(d for _,d in self.light)}}
            self.table=self.tables[0]
            # Prove shortcuts for every possible byte before processing frames.
            ramp=np.repeat(indices.astype(np.uint8),3,axis=1).reshape(256,1,3)
            self.grade_modes={}
            for delta,table in self.tables.items():
                shift=tuple(map(int,table[128,0].astype(int)-128))
                uniform=np.array_equal(cv2.add(ramp,shift),table)
                protected=cv2.addWeighted(ramp,.60,table,.40,0)
                self.grade_modes[delta]=(shift if uniform else None,np.array_equal(protected,table))
        logo=ROOT/"Brand assets"/"logo.png"
        if "project_assets" in decision:
            logo=next((Path(a["path"]) for a in decision["project_assets"] if a["kind"]=="logo"),None)
        self.logo=cv2.imread(str(logo),cv2.IMREAD_UNCHANGED) if logo and logo.is_file() else None
        if self.logo is not None and self.logo.ndim==3:
            scale=min(148/self.logo.shape[1],92/self.logo.shape[0])*max(1,decision.get('render_size',[1080])[0]/1080)
            self.logo=cv2.resize(self.logo,None,fx=scale,fy=scale)
        else:
            self.logo=None

    def close(self):
        if self.cap:
            self.cap.release()

    def insert(self,frame,shot,i):
        asset=self.folder/shot["asset"]
        elapsed=i-shot["frame"]
        length=shot["end"]-shot["frame"]
        progress=min(1,elapsed/max(1,length-1))
        if shot is not getattr(self,"active_shot",None):
            self.active_shot=shot
            self.close()
            self.asset=asset
            self.cap=self.picture=None
            if asset.suffix.lower() in IMAGES:
                self.picture=cv2.imread(str(asset),cv2.IMREAD_UNCHANGED)
                if self.picture is not None:
                    if self.picture.dtype==np.uint16:
                        self.picture=np.uint8(self.picture/257)
                    if self.picture.ndim==2:
                        self.picture=cv2.cvtColor(self.picture,cv2.COLOR_GRAY2BGR)
            else:
                self.cap=cv2.VideoCapture(str(asset),cv2.CAP_FFMPEG)
                self.fps=self.cap.get(cv2.CAP_PROP_FPS) or 30
                self.pos=-1
                self.exhausted=False
                # Place the winning visual sample near the middle of the insert.
                count=int(self.cap.get(cv2.CAP_PROP_FRAME_COUNT))
                need=round(length*self.fps/30)
                first=max(0,min(count-need,shot.get("match_frame",0)-need//2))
                if first:
                    self.cap.set(cv2.CAP_PROP_POS_FRAMES,first)
        if self.cap and not self.exhausted:
            position=elapsed
            if self.plan.get("ramp"):
                u=elapsed/length
                position=length*u*u*(3-2*u)
            target=round(position*self.fps/30)
            while self.pos<target:
                ok,f=self.cap.read()
                self.pos+=1
                if not ok:
                    self.exhausted=True
                    break
                self.picture=f
        if self.picture is None:
            raise SystemExit(f"Cannot decode B-roll {asset.name}. Replace it or remove the insert.")
        pic=self.picture
        h,w=frame.shape[:2]
        amount=min(1,(elapsed+1)/8,(length-elapsed)/7)
        amount=1-(1-amount)**3
        ih,iw=pic.shape[:2]
        mode=shot.get("placement","auto")
        if mode=="frame" or (mode=="auto" and (not .48<=iw/ih<=.68 or pic.shape[2]==4)):
            overlay=framed(frame,pic,progress,amount,self.hue,self.look)
        else:
            scale=max(w/iw,h/ih)
            overlay=cv2.warpAffine(pic,np.float32([[scale,0,(w-iw*scale)/2],[0,scale,(h-ih*scale)/2]]),
                                   (w,h),borderMode=cv2.BORDER_REPLICATE)
            if overlay.shape[2]==4:
                a=overlay[:,:,3:4].astype(np.float32)/255
                overlay=np.uint8(overlay[:,:,:3]*a+frame*(1-a))
        cv2.addWeighted(frame,1-amount,overlay,amount,0,dst=frame)
        self.count+=1

    def apply(self,frame,i,source,event):
        self.occupied=[]
        self.hand_boxes=[]
        if self.samples:
            near=min(self.samples,key=lambda s:abs(s["t"]*30-source))
            self.hand_boxes=[(x*1080-90,y*1920-120,x*1080+90,y*1920+120) for x,y in near.get("hands",[])]
        if self.table is not None:
            delta=0
            if self.light:
                from bisect import bisect_right
                k=bisect_right(self.light,source,key=lambda row:row[0])-1
                delta=self.light[max(0,k)][1]
                self.table=self.tables[delta]
            shift,unchanged=self.grade_modes[delta]
            if self.grade_buffers is None:
                # The encoder may still own the previous result. Alternate two
                # output arrays and keep intermediate buffers private to grading.
                self.grade_buffers=[np.empty_like(frame),np.empty_like(frame)]
                self.grade_mix=np.empty_like(frame)
                self.skin_mask=np.empty(frame.shape[:2],np.uint8)
            self.grade_buffers.reverse()
            compute=getattr(self,"compute",None)
            if shift is not None:
                toned=cv2.add(frame,shift,dst=self.grade_buffers[0])
            elif compute and "grade" in compute.enabled:
                toned=compute.run("grade",cv2.LUT,frame,self.table,dst=self.grade_buffers[0])
            else:
                toned=cv2.LUT(frame,self.table,dst=self.grade_buffers[0])
            # Partial protection on skin-like chroma, independent of luminance.
            if not unchanged:
                small=cv2.resize(frame,(135,240))
                skin=cv2.inRange(cv2.cvtColor(small,cv2.COLOR_BGR2YCrCb),(0,131,77),(255,177,133))
                count=cv2.countNonZero(skin)
                if count:
                    target=toned if count==skin.size else self.grade_mix
                    if compute and "blend" in compute.enabled:
                        compute.run("blend",cv2.addWeighted,frame,.60,toned,.40,0,dst=target)
                    else:
                        cv2.addWeighted(frame,.60,toned,.40,0,dst=target)
                    if target is not toned:
                        cv2.resize(skin,frame.shape[1::-1],dst=self.skin_mask,interpolation=cv2.INTER_NEAREST)
                        cv2.copyTo(target,self.skin_mask,toned)
            frame=toned
        shot=next((s for s in self.plan["cutaways"] if s["frame"]<=i<s["end"]),None)
        if shot:
            self.insert(frame,shot,i)
        if event and event["kind"]=="wipe":
            age=i-event["frame"]
            if -1.5<=age<0:
                self.outgoing=frame.copy()
            if 0<=age<6 and self.outgoing is not None:
                ratio=frame.shape[1]/1080
                x=int((age+1)*219*ratio)
                hh,ww=frame.shape[:2]
                inset=round(180*ratio)
                mask=np.zeros(frame.shape[:2],np.uint8)
                cv2.fillConvexPoly(mask,np.int32([[x,0],[ww,0],[ww,hh],[x-inset,hh]]),255)
                cv2.copyTo(self.outgoing,mask,frame)
                cv2.line(frame,(x,0),(x-inset,hh),self.hue,round(32*ratio),cv2.LINE_AA)
            if age>=6:
                self.outgoing=None
        return self.transition.paint(frame,i,event)

    def graphics(self,frame,i,source,faces,shot):
        from safe_type import overlap
        scale=frame.shape[1]/1080
        def pt(x,y):
            return round(float(x)*scale),round(float(y)*scale)
        def px(n):
            return round(n*scale)
        def free(box):
            return not any(overlap(box,b) for b in faces+self.occupied)
        self.drawn=[]
        if not shot:
            for number,call in enumerate(self.plan["callouts"]):
                age=i-call["frame"]
                if "card" in call:
                    if 0<=age and i<call["end"]:
                        from presets import paint
                        box=paint(frame,call,i,free)
                        if box:
                            self.drawn.append(number)
                            self.occupied.append(box)
                        else:
                            self.hidden_cards=getattr(self,"hidden_cards",0)+1
                    continue
                if not 0<=age<29 or i>=call.get("end",i+1):
                    continue
                if "shape" in call:
                    from accents import draw
                    box=draw(frame,call,age,self.hue,free)
                    if box:
                        self.drawn.append(number)
                        self.occupied.append(box)
                    continue
                previous=len(self.occupied)
                anchor=interpolate(self.samples,source) or call["anchor"]
                x=int(np.clip(anchor[0]*1080,140,885))
                y=int(np.clip(anchor[1]*1920-120,300,1420))
                pct=call["percent"]
                u=min(1,(age+1)/9,(29-age)/6)
                if call.get("fact"):
                    tag,label=call["fact"]
                    for x,y in ((108,870),(523,887),(112,410),(110,1110)):
                        box=(x,y,x+395,y+161)
                        if free(box):
                            self.occupied.append(box)
                            cv2.rectangle(frame,pt(x,y),pt(x+394,y+160),(32,25,23),-1)
                            cv2.rectangle(frame,pt(x,y),pt(x+394*u,y+7),self.hue,-1)
                            cv2.putText(frame,tag,pt(x+24,y+55),cv2.FONT_HERSHEY_DUPLEX,scale,self.hue,px(2),cv2.LINE_AA)
                            factor=min(2,348/cv2.getTextSize(label,0,1,3)[0][0])
                            cv2.putText(frame,label,pt(x+24,y+129),0,factor*scale,(255,255,255),px(3),cv2.LINE_AA)
                            break
                elif pct is not None:
                    x,y=next(((a,b) for a,b in [(827,805),(180,795),(820,1100),(194,401)]
                              if free((a-96,b-96,a+96,b+96))),(None,None))
                    if x is None:
                        continue
                    self.occupied.append((x-96,y-96,x+96,y+96))
                    cv2.circle(frame,pt(x,y),px(90),(26,23,22),-1,cv2.LINE_AA)
                    cv2.ellipse(frame,pt(x,y),pt(79,79),-90,0,360*u*pct/100,self.hue,px(10),cv2.LINE_AA)
                    label=str(pct)+"%"
                    size=cv2.getTextSize(label,cv2.FONT_HERSHEY_DUPLEX,1.35,3)[0][0]
                    cv2.putText(frame,label,pt(x-size//2,y+15),cv2.FONT_HERSHEY_DUPLEX,1.35*scale,(255,255,255),px(3),cv2.LINE_AA)
                else:
                    if not free((x-95,y-95,x+95,y+95)):
                        continue
                    self.occupied.append((x-95,y-95,x+95,y+95))
                    for k in range(5):
                        theta=-2.5+k*.47
                        vec=np.array([np.cos(theta),np.sin(theta)])
                        cv2.line(frame,pt(*([x,y]+vec*28)),pt(*([x,y]+vec*(28+52*u))),self.hue,px(8),cv2.LINE_AA)
                if len(self.occupied)>previous:
                    self.drawn.append(number)
        # Keep a fixed alternative brand position for the whole reel if a title occupies the top.
        if self.logo is not None:
            h,w=self.logo.shape[:2]
            top=1560 if any(t.get("end",t["frame"]+40)>t["frame"] for t in self.plan.get("titles",[])) else 172
            bounds=(74,top,74+round(w/scale),top+round(h/scale))
            if not free(bounds):
                return frame
            self.occupied.append(bounds)
            dest=frame[px(top):px(top)+h,px(74):px(74)+w]
            alpha=self.logo[:,:,3:4]/255 if self.logo.shape[2]==4 else 1
            dest[:]=self.logo[:,:,:3]*alpha+dest*(1-alpha)
        return frame
