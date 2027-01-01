"""Local, per-frame caption layout in final portrait coordinates."""
import subprocess
import cv2
import numpy as np


def overlap(a,b):
    return a[0]<b[2] and b[0]<a[2] and a[1]<b[3] and b[1]<a[3]


# Conservative layout presets in 1080 x 1920 coordinates, editable across releases.
MARGINS={"auto":(68,245,926,1500),"reels":(76,260,900,1420),
         "shorts":(68,230,870,1460),"tiktok":(80,250,850,1380)}


def place(width,height,preferred,blocked,hands=(),previous=None,platform="auto"):
    """Prefer the same position across a phrase. Faces are hard exclusions."""
    left_edge,top_edge,right_edge,bottom_edge=MARGINS[platform]
    target=round(preferred*1920)
    for scale in (1,.88,.76,.65):
        w,h=round(width*scale),round(height*scale)
        if w>right_edge-left_edge or h>460:
            continue
        lo,hi=top_edge+h//2,bottom_edge-(h+1)//2
        def box(x,y,w=w,h=h):
            left,top=x-w//2,y-h//2
            return left,top,left+w,top+h
        if previous is not None:
            rect=box(*previous)
            if (rect[0]>=left_edge and rect[2]<=right_edge and lo<=previous[1]<=hi
                    and not any(overlap(rect,b) for b in blocked)):
                return rect
        rows=[min(hi,max(lo,target)),hi,lo,1320,1140,960,760,540]
        for _,top,_,bottom in blocked:
            rows.extend([top-(h+1)//2-12,bottom+h//2+12])
        best=None
        for y in rows:
            if not lo<=y<=hi:
                continue
            for x in ((left_edge+right_edge)//2,left_edge+w//2,right_edge-(w+1)//2):
                rect=box(x,y)
                if any(overlap(rect,b) for b in blocked):
                    continue
                cost=abs(y-target)+abs(x-497)*.6+sum(275 for b in hands if overlap(b,rect))
                if best is None or cost<best[0]:
                    best=cost,rect
        if best:
            return best[1]


class RegionTracker:
    """Track a user-selected box with local image corners until a cut or loss."""
    def __init__(self,keys):
        self.keys=iter(keys)
        self.next=next(self.keys,None)
        self.box=self.gray=None
        self.failures=0

    def update(self,frame,t,jump):
        seed=False
        while self.next and self.next[0]<=t+.0001:
            self.box=np.array(self.next[1:],dtype=float)/4
            self.next=next(self.keys,None)
            seed=True
        if self.box is None:
            return []
        gray=cv2.cvtColor(cv2.resize(frame,(270,480)),cv2.COLOR_BGR2GRAY)
        if seed:
            self.gray=gray
        elif self.gray is not None:
            x,y,r,b=np.int32(self.box)
            mask=np.zeros_like(gray)
            mask[max(y,0):b,max(x,0):r]=255
            points=None if jump else cv2.goodFeaturesToTrack(self.gray,32,.02,4,mask=mask)
            delta=None
            if points is not None:
                moved,ok,error=cv2.calcOpticalFlowPyrLK(self.gray,gray,points,None,winSize=(19,19),maxLevel=2)
                good=((ok>0)&(error<20)).ravel()
                if good.sum()>=4:
                    offset=np.median((moved-points)[good,0],axis=0)
                    if np.linalg.norm(offset)<30:
                        delta=offset
            if delta is None:
                self.failures+=1
                self.gray=None
            else:
                dx,dy=delta
                self.box+=np.tile([np.clip(dx,-self.box[0],270-self.box[2]),
                                   np.clip(dy,-self.box[1],480-self.box[3])],2)
                self.gray=gray
        return [tuple(int(round(v*4)) for v in self.box)]


class FaceTrack:
    """Track all visible faces on the composed frame, re-detect after cuts and tracking loss."""
    def __init__(self,detect):
        self.detect=detect
        self.gray=None
        self.boxes=[]
        self.last=-100
        self.missing=0
        self.lost=0
        self.detections=0

    def update(self,frame,t,jump):
        small=cv2.resize(frame,(270,480),interpolation=cv2.INTER_LINEAR)
        gray=cv2.cvtColor(small,cv2.COLOR_BGR2GRAY)
        reset=jump or self.gray is None or cv2.absdiff(gray,self.gray).mean()>27
        if reset:
            self.boxes=[]
        refresh=reset or t-self.last>=3
        if self.boxes and not refresh:
            seeds=np.array([[(a+(c-a)*x,b+(d-b)*y) for x in (.25,.5,.75) for y in (.3,.65)]
                            for a,b,c,d in self.boxes],np.float32).reshape(-1,2)
            dst,ok,err=cv2.calcOpticalFlowPyrLK(self.gray,gray,seeds,None,winSize=(15,15),maxLevel=2)
            for i,box in enumerate(self.boxes):
                sl=slice(6*i,6*i+6)
                good=((ok[sl]>0)&(err[sl]<22)).ravel()
                if good.sum()<3:
                    refresh=True
                    continue
                dx,dy=np.median((dst[sl]-seeds[sl])[good],axis=0)
                self.boxes[i]=tuple(v+float(delta) for v,delta in zip(box,(dx,dy,dx,dy)))
        if refresh:
            self.last=t
            self.detections+=1
            boxes=self.detect(small)
            if boxes:
                self.boxes=boxes
                self.lost=0
            elif self.lost>=2:
                self.boxes=[]
            else:
                self.lost+=1
        self.gray=gray
        if not self.boxes:
            self.missing+=1
            return [(198,304,882,1040)]
        return [(int(4*a-48),int(4*b-76),int(4*c+48),int(4*d+74)) for a,b,c,d in self.boxes]


def read_tile(pipe,width=1080):
    height=round(420*width/1080)
    data=pipe.read(width*height*4)
    if len(data)!=width*height*4:
        raise SystemExit("Caption rendering failed. Check FFmpeg and local fonts.")
    tile=np.frombuffer(data,np.uint8).reshape(height,width,4)
    x,y,w,h=cv2.boundingRect(tile[:,:,3].copy())
    if not w or not h or x==0 or y==0 or x+w>=width or y+h>=height:
        raise SystemExit("Text does not fit. Split the caption or shorten the speaker name.")
    return tile[y:y+h,x:x+w].copy()


def draw(frame,tile,box,scale=1,opacity=1,cache=None):
    x,y,r,b=[round(v*frame.shape[1]/1080) for v in box]
    w,h=max(1,round((r-x)*scale)),max(1,round((b-y)*scale))
    # One immutable tile per caption stream. Never key on a recycled object id.
    steady=cache is not None and opacity==1 and w*h<=400000
    hit=steady and cache.get("source") is tile and cache["size"]==(w,h)
    if hit:
        keep,ink=cache["layers"]
    else:
        source=tile
        if (w,h)!=(tile.shape[1],tile.shape[0]):
            tile=cv2.resize(tile,(w,h),interpolation=cv2.INTER_AREA)
        alpha=tile[:,:,3].astype(np.float32)*(opacity/255)
        keep=cv2.merge([1-alpha]*3)
        ink=tile[:,:,:3]*np.float32(opacity)
        if steady:
            cache.update(source=source,size=(w,h),layers=(keep,ink))
    x+=(r-x-w)//2
    y+=(b-y-h)//2
    roi=frame[y:y+h,x:x+w]
    # The FFmpeg transparent black canvas supplies premultiplied BGRA.
    result=cv2.multiply(roi,keep,dtype=cv2.CV_32F)
    np.add(result,ink,out=result)
    np.minimum(result,255,out=result)
    roi[:]=result


class Captions:
    def __init__(self,stack,work,tiles,plan,style):
        self.width=max(1080,plan.get("render_size",[1080])[0])
        self.scale=1080/self.width
        cmd=["ffmpeg","-nostdin","-v","error","-filter_threads","1","-f","lavfi","-i",
             f"color=black@0:s={self.width}x{round(420/self.scale)}:r=1,format=bgra","-vf","ass=words.ass:alpha=1",
             "-frames:v",str(len(tiles)),"-pix_fmt","bgra","-f","rawvideo","pipe:1"]
        if tiles:
            proc=stack.enter_context(subprocess.Popen(cmd,cwd=work,stdout=subprocess.PIPE))
            self.pipe=proc.stdout
            stack.callback(self.pipe.close)
        self.tile_cache={}
        self.name_cache={}
        self.speaker=plan.get("lower_third")
        self.name=read_tile(self.pipe,self.width) if self.speaker else None
        self.name_center=None
        from render_clock import presentation_frame,caption_ranges
        self.platform=plan.get("platform","auto")
        self.tiles=tiles
        ranges=caption_ranges(plan)
        self.ranges=[]
        for j,row in enumerate(tiles):
            if not row:
                self.ranges.append(None)
                continue
            group=row[3]
            start,end=ranges[group]
            same=j and tiles[j-1] and tiles[j-1][3]==group
            first=self.ranges[-1][1] if same else start
            more=j+1<len(tiles) and tiles[j+1][3]==group
            last=min(end,max(first,presentation_frame(plan,row[1]))) if more else end
            self.ranges.append((first,last))
        self.index=int(bool(self.speaker))-1
        self.history={}
        self.preferred=plan.get("caption_anchors",{})
        self.group=None
        self.coords=None
        self.adjustments=[]
        self.unstable=set()
        self.hidden=0
        self.checked=0
        self.coverage={}
        self.look=style["look"]
        self.lines=plan.get("captions",[])
        self.motion=style.get("caption_motion","auto")
        self.reference_motion={i:c["reference_motion"] for i,c in enumerate(plan.get("captions",[]))
                               if "reference_motion" in c and plan.get("auto_caption_motion")}

    def mark(self,name,index):
        record=self.coverage.setdefault(name,[0,index,index])
        record[0]+=1
        record[2]=index

    def corrections(self):
        """Find a single stable position over all sampled obstacles for moving cues."""
        from collections import Counter
        changed={}
        counts=Counter(row["caption"] for row in self.adjustments)
        for group,count in counts.items():
            if count<2:
                continue
            info=self.history[group]
            rect=place(info["w"],info["h"],info["target"],list(info["blocks"]),platform=getattr(self,"platform","auto"))
            if rect and rect[2]-rect[0]>=info["w"]-1:
                anchor=[(rect[0]+rect[2])//2,(rect[1]+rect[3])//2]
                if self.preferred.get(str(group))!=anchor:
                    changed[str(group)]=anchor
        return changed

    def paint(self,frame,t,faces,hands,occupied,index):
        self.checked+=1
        blocked=faces+occupied
        # Prefer a steady hand-safe lane. Fall back to soft hand avoidance in crowded shots.
        while self.index+1<len(self.tiles) and index>=self.ranges[self.index+1][0]:
            self.index+=1
            self.tile=read_tile(self.pipe,self.width)
        if self.index>=0 and self.tiles[self.index] and index<self.ranges[self.index][1]:
            _,_,target,group,start,end=self.tiles[self.index]
            if group!=self.group:
                self.coords=self.preferred.get(str(group))
                self.group=group
            tile=self.tile
            h,w=(round(n*self.scale) for n in tile.shape[:2])
            info=self.history.setdefault(group,dict(w=0,h=0,target=target,blocks=set()))
            info["w"]=max(w,info["w"])
            info["h"]=max(h,info["h"])
            # Quantize outwards so a proposed stable position is conservative.
            for l,top,r,b in [*blocked,*hands]:
                info["blocks"].add((l//32*32,top//32*32,(r+31)//32*32,(b+31)//32*32))
            rect=place(w,h,target,[*blocked,*hands],(),self.coords,self.platform)
            if not rect and hands:
                rect=place(w,h,target,blocked,hands,self.coords,self.platform)
            if rect:
                x,y,r,b=rect
                center=((x+r)//2,(y+b)//2)
                if center!=self.coords:
                    if self.coords and max(abs(x-y) for x,y in zip(center,self.coords))>120:
                        self.unstable.add(group)
                    self.adjustments.append(dict(frame=index,caption=group,box=list(rect)))
                self.coords=center
                t=max(start,min(t,end))
                line=self.lines[group] if group<len(self.lines) else {}
                span=line.get("entrance_ticks",5) if group in self.reference_motion else 5
                phase=min(1,(t-start+1)/max(1,span))
                motion=self.motion if self.motion!="auto" else {"impact":"pop","editorial":"fade"}.get(self.look,"steady")
                motion=self.reference_motion.get(group,motion)
                ease=(1-phase)**2
                scale={"focus":1-.12*ease,"bounce":1-.18*abs(np.cos(5*phase))*ease,
                       "lift":1-.05*ease,"slide":1-.08*ease,"drift":1-.035*(end-t)/max(1,end-start),
                       "pop":1-.14*(1-phase)**3}.get(motion,1)
                if motion=="spring":
                    # Overshoot inside the safe rectangle, then settle at 96%.
                    scale=.96-.24*np.exp(-4*phase)*np.cos(7*phase)
                if motion=="reveal":
                    visible=max(1,round(tile.shape[1]*min(1,phase*1.5)))
                    tile=tile.copy()
                    tile[:,visible:]=0
                if motion=="pulse":
                    scale=.94+.06*np.sin(np.pi*phase)
                elif motion=="settle":
                    scale=1-.22*ease
                if motion in ("slide","lift"):
                    # Keep the animated entrance inside the checked rectangle.
                    dx=int((r-x)*(1-scale)) if motion=="slide" else 0
                    dy=int((b-y)*(1-scale)) if motion=="lift" else 0
                    rect=(x,y+dy,r-dx,b) if line.get("slide_sign")==1 else (x+dx,y+dy,r,b)
                opacity=min(1,.65+phase*.6,.68+(end-t)*.22) if motion in ("fade","lift","slide","focus") else 1
                # A dark backing stays fixed for the whole phrase once needed.
                if self.look!="editorial":
                    ratio=frame.shape[1]/1080
                    area=frame[round(y*ratio):round(b*ratio),round(x*ratio):round(r*ratio)]
                    if not info.get("backing") and area.size:
                        sample=cv2.cvtColor(area[::6,::6],cv2.COLOR_BGR2GRAY)
                        info["backing"]=bool(sample.mean()>182 or sample.std()>76)
                    if info.get("backing") and area.size:
                        cv2.convertScaleAbs(area,dst=area,alpha=.54)
                        self.mark("Caption contrast",index)
                draw(frame,tile,rect,scale,opacity,self.tile_cache)
                self.mark(f"Caption {group+1}",index)
                blocked.append(rect)
            else:
                self.hidden+=1
        if self.speaker and self.speaker["frame"]<=t<self.speaker["end"]:
            h,w=(round(n*self.scale) for n in self.name.shape[:2])
            anchor=self.name_center or (68+w//2,1500-(h+1)//2)
            box=place(w,h,.73,blocked,hands,anchor,self.platform)
            if box:
                self.name_center=((box[0]+box[2])//2,(box[1]+box[3])//2)
                alpha=min(1,(t-self.speaker["frame"]+1)/4,(self.speaker["end"]-t)/4)
                draw(frame,self.name,box,opacity=alpha,cache=self.name_cache)
                self.mark("Speaker",index)
            else:
                self.hidden+=1
