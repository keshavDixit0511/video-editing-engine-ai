"""Independent overlay and audio lanes on the final presentation clock."""
import math
import subprocess
import wave
from fractions import Fraction
from pathlib import Path

import cv2
import numpy as np

RATE=48000
IMAGES={".jpg",".jpeg",".png",".webp",".bmp"}
MOVIES={".mp4",".mov",".m4v",".mkv",".avi",".webm",".mts"}
SOUNDS={".wav",".mp3",".flac",".ogg",".aac",".m4a",".opus"}
MODES=("Normal","Screen","Multiply","Add")
FIELDS=("x","y","width","height","level")


def value(clip,t):
    keys=clip.get("keys",[])
    base=[clip.get(k,v) for k,v in zip(FIELDS,(0,0,100,100,100))]
    a=0
    for b,*end in keys:
        if a<=t<b:
            return [x+(y-x)*(t-a)/(b-a) for x,y in zip(base,end)]
        a,base=b,end
    return base


def split(clip,t):
    """Preserve media and automation continuity on both sides of the split."""
    if not 0<t<clip["length"]:
        raise ValueError("Put the playhead inside the clip.")
    mid=value(clip,t)
    keys=clip.get("keys",[])
    left=dict(clip,length=t,keys=[k for k in keys if k[0]<t]+[[t,*mid]])
    right=dict(clip,start=clip["start"]+t,length=clip["length"]-t,offset=clip["offset"]+t,
               keys=[[k[0]-t,*k[1:]] for k in keys if k[0]>t],**dict(zip(FIELDS,mid)))
    return left,right


def validate(lanes):
    for lane in lanes:
        video=lane["kind"]=="Video"
        if not video and lane["kind"]!="Audio":
            raise ValueError("Unknown track type.")
        previous=0
        for clip in sorted(lane["clips"],key=lambda c:c["start"]):
            path=Path(clip["path"])
            if (not lane.get('off') and not path.is_file()) or path.suffix.lower() not in MOVIES|(IMAGES if video else SOUNDS):
                raise ValueError(f"Missing or unsupported media file — {path.name}")
            if not (previous-1e-7<=clip["start"]<=180 and 0<clip["length"]<=180 and 0<=clip["offset"]<86400):
                raise ValueError("Check clip times. Put overlapping clips on separate tracks.")
            previous=clip["start"]+clip["length"]
            if clip.get("blend","Normal") not in MODES:
                raise ValueError("Unknown blend mode.")
            last=-1
            for row in [[0,*(clip.get(k,v) for k,v in zip(FIELDS,(0,0,100,100,100)))],*clip.get("keys",[])]:
                t,x,y,w,h,level=row
                if not (last<t<=clip["length"] and 0<=x<x+w<=100.00001 and 0<=y<y+h<=100.00001
                        and 0<=level<=(100 if video else 200)):
                    raise ValueError("Check key order, level and placement within the canvas.")
                last=t


def active(plan,kind):
    for lane in plan.get("tracks",[]):
        if not lane.get("off") and lane["kind"]==kind:
            yield from lane["clips"]


def audio(plan,path):
    """Mix stereo in short blocks after cuts. No change to the unedited audio path."""
    clips=list(active(plan,"Audio"))
    gain=plan.get("base_volume",100)
    if not clips and gain==100:
        return
    with wave.open(str(path)) as src:
        n=src.getnframes()
        sound=np.frombuffer(src.readframes(n),"<i2").reshape(n,-1).astype(np.float32)
    if clips and sound.shape[1]==1:
        sound=np.repeat(sound,2,axis=1)
    sound*=gain/100
    for clip in clips:
        start=round(clip["start"]*RATE)
        stop=min(n,round((clip["start"]+clip["length"])*RATE))
        if start>=stop:
            continue
        times,levels=zip((0,clip.get("level",100)),*((r[0],r[-1]) for r in clip.get("keys",[])))
        cmd=["ffmpeg","-nostdin","-v","error","-ss",str(clip["offset"]),"-i",clip["path"],
             "-map","0:a:0","-t",str((stop-start)/RATE),"-ac","2","-ar",str(RATE),"-f","f32le","pipe:1"]
        with subprocess.Popen(cmd,stdout=subprocess.PIPE) as proc:
            i=start
            while block:=proc.stdout.read(RATE*8):
                data=np.frombuffer(block,"<f4").reshape(-1,2)[:max(0,stop-i)]
                gain_curve=np.interp((np.arange(len(data))+i-start)/RATE,times,levels)
                sound[i:i+len(data)]+=data*(gain_curve[:,None]*327.68)
                i+=len(data)
            if proc.wait() or i==start:
                raise SystemExit("Audio track decode failed. Check the audio stream and source offset.")
            if stop-i>RATE*.05:
                plan.setdefault("track_notes",[]).append(f"Audio ends early in {Path(clip['path']).name}.")
    peak=max(float(sound.max()),-float(sound.min()))
    if peak>31128:
        sound*=31128/peak
    plan["channels"]=sound.shape[1]
    plan["allow_silence"]=peak==0
    with wave.open(str(path),"wb") as out:
        out.setparams((sound.shape[1],2,RATE,0,"NONE",""))
        out.writeframes(np.rint(sound).astype("<i2"))


class Layers:
    def __init__(self,plan):
        self.plan=plan
        self.rate=Fraction(plan["render_rate"])
        self.clips=list(active(plan,"Video"))
        self.open={}
        self.short=set()

    def close(self):
        for i in list(self.open):
            self.release(i)

    def release(self,i):
        proc,_,_=self.open.pop(i)
        if proc:
            proc.stdout.close()
            if proc.poll() is None:
                proc.terminate()
            proc.wait()

    def read(self,i,clip,t,width,height):
        if i not in self.open:
            path=Path(clip["path"])
            if path.suffix.lower() in IMAGES:
                pic=cv2.imdecode(np.fromfile(path,np.uint8),cv2.IMREAD_UNCHANGED)
                if pic is None:
                    raise SystemExit(f"Cannot open {path.name}")
                if pic.ndim==2:
                    pic=cv2.cvtColor(pic,cv2.COLOR_GRAY2BGR)
                if pic.dtype==np.uint16:
                    pic=(pic>>8).astype(np.uint8)
                self.open[i]=(None,pic,None)
            else:
                sizes=[value(clip,0),*(k[1:] for k in clip.get("keys",[]))]
                w=max(2,math.ceil(width*max(k[2] for k in sizes)/100))
                h=max(2,math.ceil(height*max(k[3] for k in sizes)/100))
                # Count from the same source origin after a restart, even for VFR clips.
                skip=max(0,round((clip["start"]+t)*float(self.rate))-math.ceil(clip["start"]*float(self.rate)-1e-7))
                vf=(f"fps={self.rate},trim=start_frame={skip},setpts=PTS-STARTPTS,scale={w}:{h}:"
                    f"force_original_aspect_ratio=increase:flags=lanczos,crop={w}:{h}:exact=1")
                cmd=["ffmpeg","-nostdin","-v","error","-threads","2","-filter_threads","2","-ss",str(clip["offset"]),
                     "-i",str(path),"-an","-vf",vf,"-fps_mode","passthrough","-f","rawvideo","-pix_fmt","bgra","pipe:1"]
                self.open[i]=(subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL),None,(h,w,4))
        proc,pic,shape=self.open[i]
        if proc and i not in self.short:
            data=proc.stdout.read(math.prod(shape))
            if len(data)!=math.prod(shape):
                if data or proc.wait() or pic is None:
                    raise SystemExit(f"Cannot decode overlay {Path(clip['path']).name}. Check source offset.")
                self.short.add(i)
                self.plan.setdefault("track_notes",[]).append(f"Held the last frame of {Path(clip['path']).name}.")
            else:
                pic=np.frombuffer(data,np.uint8).reshape(shape)
                self.open[i]=(proc,pic,shape)
        return pic

    def paint(self,frame,index):
        sec=index/float(self.rate)
        height,width=frame.shape[:2]
        occupied=[]
        for i,clip in enumerate(self.clips):
            t=sec-clip["start"]
            if not -1e-8<=t<clip["length"]-1e-8:
                if i in self.open:
                    self.release(i)
                continue
            pic=self.read(i,clip,max(0,t),width,height)
            x,y,w,h,level=value(clip,max(0,t))
            l,r=round(x*width/100),round((x+w)*width/100)
            a,b=round(y*height/100),round((y+h)*height/100)
            if level<=0 or l>=r or a>=b:
                continue
            if clip.get("protect",False):
                occupied.append((round(x*10.8),round(y*19.2),round((x+w)*10.8),round((y+h)*19.2)))
            dest=frame[a:b,l:r]
            sh,sw=pic.shape[:2]
            ratio=min(sw/(r-l),sh/(b-a))
            dx,dy=int((sw-ratio*(r-l))/2),int((sh-ratio*(b-a))/2)
            tile=cv2.resize(pic[dy:sh-dy,dx:sw-dx],(r-l,b-a),interpolation=cv2.INTER_AREA if ratio>1 else cv2.INTER_LINEAR)
            src=tile[:,:,:3]
            mode=clip.get("blend")
            if mode=="Multiply":
                src=cv2.multiply(src,dest,scale=1/255)
            elif mode=="Screen":
                src=255-cv2.multiply(255-src,255-dest,scale=1/255)
            elif mode=="Add":
                src=cv2.add(src,dest)
            if tile.shape[2]==4 and cv2.minMaxLoc(tile[:,:,3])[0]<255:
                alpha=tile[:,:,3].astype(np.float32)*(level/25500)
                cv2.blendLinear(src,dest,alpha,1-alpha,dst=dest)
            else:
                cv2.addWeighted(src,level/100,dest,1-level/100,0,dst=dest)
        return occupied
