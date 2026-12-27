"""Local, streaming portrait crop, transition and foreground compositing."""
import subprocess
from contextlib import ExitStack

import cv2
import numpy as np

from short_timeline import FPS
from vision_setup import CACHE, check

W,H = 1080,1920


class EncodingError(RuntimeError):
    pass


def movement(events,spans,total,profile):
    """Two stable framings. Ease into an emphasis, hold, then reset on a cut."""
    positions=np.zeros(total,np.float32)
    joins=set(np.cumsum([b-a for a,b in spans])[:-1])
    strength=min(.14,profile["punch"])*{"clean":.55,"editorial":.86}.get(profile.get("look"),1)
    pushes={e["frame"] for e in events if e["kind"]=="push"}
    for t in sorted(joins|pushes):
        start=float(positions[max(0,t-1)])
        if t not in pushes:
            positions[t:]=0
            continue
        target=strength if start<strength*.5 else 0
        count=min(total-t,{"impact":8,"clean":21}.get(profile.get("look"),15))
        if count<=0:
            continue
        u=np.arange(1,count+1)/count
        positions[t:t+count]=start+(target-start)*u*u*(3-2*u)
        positions[t+count:]=target
    return positions


def picture(mp, frame):
    return mp.Image(image_format=mp.ImageFormat.SRGB, data=cv2.cvtColor(frame,cv2.COLOR_BGR2RGB))


class Camera:
    def __init__(self, mp, face, person, shape, profile):
        self.mp, self.face, self.person = mp,face,person
        self.h,self.w = shape[:2]
        self.profile = profile
        self.focus = np.array([.5,.32,.18])
        self.current = self.focus.copy()
        self.mask = None
        self.seen = self.probes = self.mask_frames = self.misses = 0

    def follow(self, frame, jump):
        self.probes += 1
        thumb = cv2.resize(frame,(int(self.w*480/max(self.w,self.h)),int(self.h*480/max(self.w,self.h))))
        faces = self.face.detect(picture(self.mp,thumb)).detections
        if not faces:
            return
        self.seen += 1
        b = max(faces,key=lambda f:f.bounding_box.width).bounding_box
        h,w = thumb.shape[:2]
        self.focus = np.array([(b.origin_x+b.width*.5)/w,(b.origin_y+b.height*.5)/h,b.height/h])
        if self.seen == 1 or jump:
            self.current = self.focus.copy()

    def crop(self, frame, i, event, jump, zoom=0):
        beat=event["frame"] if event else -99
        kind=event["kind"] if event else "none"
        if i%5 == 0 or jump:
            self.follow(frame,jump)
        self.current += (self.focus-self.current)*.13
        x,y,size = self.current
        distance = abs(i-beat)
        power = max(0,1-distance/6)**2 if kind in ("rack","whip") else 0
        zoom *= np.clip((.45-size)/.16,.12,1)
        # Overscan a whip so the camera travels within the recorded image.
        scale = max(W/self.w,H/self.h)*(1+zoom+(.14*power if kind=="whip" else 0))
        dx = float(np.clip(W*.5-x*self.w*scale, W-self.w*scale,0))
        dy = float(np.clip(H*.34-y*self.h*scale, H-self.h*scale,0))
        if kind=="whip" and distance < 6:
            dx = float(np.clip(dx+(1 if i<beat else -1)*power*W*.064,W-self.w*scale,0))
        camera = np.float32([[scale,0,dx],[0,scale,dy]])
        out = cv2.warpAffine(frame,camera,(W,H),flags=cv2.INTER_LINEAR,borderMode=cv2.BORDER_REPLICATE)
        if power > .08:
            if kind=="whip":
                out = cv2.blur(out,(1+2*int(24*power),1))
            else:
                out = cv2.GaussianBlur(out,(0,0),.4+power*(5 if kind=="rack" else 3))
        return out, int((y-size*.73)*self.h*scale+dy)

    def layer(self, frame, title, age, head, length=40, jump=False):
        # Smooth a low-resolution confidence map, then apply it only under the title.
        thumb = cv2.resize(frame,(288,512),interpolation=cv2.INTER_AREA)
        result = self.person.segment(picture(self.mp,thumb))
        alpha = result.confidence_masks[0].numpy_view().reshape(512,288).copy()
        if self.mask is not None and age > 0 and not jump:
            alpha = cv2.addWeighted(alpha,.78,self.mask,.22,0)
        self.mask = alpha
        if not .025 < alpha.mean() < .95:
            self.misses += 1
            return
        self.mask_frames += 1
        entry = 1-(1-min(1,(age+1)/9))**3
        opacity = min(1,(age+2)/3,(length-age)/6)
        # Preserve the typeface proportions, including very short and very long keywords.
        fit=min(946/title.shape[1],335/title.shape[0])
        scale=fit*(.96+.04*entry)
        width,height=max(1,round(title.shape[1]*scale)),max(1,round(title.shape[0]*scale))
        left = (W-width)//2
        rows = np.flatnonzero((alpha>.55).sum(axis=1)>10)
        if not age or jump or not hasattr(self,"hairline"):
            self.hairline = head
        if len(rows):
            edge = rows[0]*H/alpha.shape[0]
            if not age or jump:
                self.hairline=edge
            elif abs(self.hairline-edge)>18:
                self.hairline+=float(np.clip((edge-self.hairline)*.15,-4,4))
        top = int(np.clip(self.hairline-height*.82,122,485)+48*(1-entry))
        shape = cv2.resize(title,(width,height),interpolation=cv2.INTER_LINEAR)
        matte = cv2.resize(alpha,(W,H))[top:top+height,left:left+width]
        bg = 1-np.clip((matte-.15)/.68,0,1)
        # When there is no headroom, omit an unreadable title. The full
        # foreground subtitle remains visible regardless of framing.
        visible=(bg*shape).sum()/max(1,shape.sum())
        if not age or jump or not hasattr(self,"hide"):
            self.hide=visible<.66
        elif visible<.56:
            self.hide=True
        if self.hide:
            self.misses += 1
            self.mask_frames -= 1
            return
        region = frame[top:top+height,left:left+width]
        shadow = cv2.GaussianBlur(shape,(19,19),6).astype("float32")/255
        color = np.array(self.profile["accent"][::-1],dtype="float32")
        a = (bg*opacity*shape/255)[:,:,None]
        darkness = (shadow*bg*opacity*.65)[:,:,None]
        region[:] = (region*(1-darkness))*(1-a)+color*a


def frames(work, source, start, dims, titles, style, decision,fx,encoder,preview):
    import mediapipe as mp
    cv2.setNumThreads(3)
    v = mp.tasks.vision
    w,h = dims
    spans, total = decision["spans"], decision["frames"]
    events=[e for e in decision["events"] if not e.get("covered")]
    zoom=movement(events,spans,total,style)
    beats=[e["frame"] for e in events]
    if preview:
        scale=min(1,960/h,1600/w)
        w,h=round(w*scale/2)*2,round(h*scale/2)*2
    # Work in presentation order, so variable-rate inputs and held frames keep lip sync.
    first=spans[0][0]
    decode = ["ffmpeg","-v","error","-nostdin","-threads","3","-ss",str(start+first/FPS),"-i",str(source),
              "-an","-vf",f"fps=30:start_time=0,scale={w}:{h},setsar=1,tpad=stop_mode=clone:stop_duration=0.5",
              "-frames:v",str(spans[-1][1]-first),"-f","rawvideo","-pix_fmt","bgr24","pipe:1"]
    size="540x960" if preview else "1080x1920"
    codec=(["-c:v","h264_nvenc","-preset","p4","-rc","vbr","-cq","21","-b:v","0"]
           if encoder=="nvenc" else ["-c:v","libx264","-crf","18","-preset","veryfast","-threads","4"])
    encode = ["ffmpeg","-y","-v","error","-nostdin","-filter_threads","3","-f","rawvideo","-s",size,"-r","30",
              "-pix_fmt","bgr24","-i","pipe:0","-i","mix.wav","-vf","ass=words.ass,format=yuv420p",
              *codec,
              "-c:a","aac","-b:a","160k","-movflags","+faststart","short.mp4"]
    with ExitStack() as ctx:
        ctx.callback(fx.close)
        check("face.tflite")
        face = ctx.enter_context(v.FaceDetector.create_from_model_path(str(CACHE/"face.tflite")))
        person = None
        if titles:
            check("person.tflite")
            person = ctx.enter_context(v.ImageSegmenter.create_from_model_path(str(CACHE/"person.tflite")))
        camera = Camera(mp,face,person,(h,w),style)
        dec = ctx.enter_context(subprocess.Popen(decode,stdout=subprocess.PIPE))
        enc = ctx.enter_context(subprocess.Popen(encode,stdin=subprocess.PIPE,cwd=work))
        i = si = 0
        try:
            for n in range(first,spans[-1][1]):
                buf = dec.stdout.read(w*h*3)
                if len(buf) != w*h*3:
                    raise SystemExit("Video ends before the selected audio. Check the source or shorten --seconds.")
                if n >= spans[si][1]:
                    si += 1
                if n < spans[si][0]:
                    continue
                frame = np.frombuffer(buf,np.uint8).reshape(h,w,3)
                event=min(events,key=lambda e:abs(e["frame"]-i),default=None)
                jump=n==spans[si][0]
                frame,head = camera.crop(frame,i,event,jump,zoom[i])
                for t,mask,end in titles:
                    if t<=i<end:
                        camera.layer(frame,mask,i-t,head,end-t,jump)
                        break
                frame=fx.apply(frame,i,n,event)
                if preview:
                    frame=cv2.resize(frame,(540,960),interpolation=cv2.INTER_AREA)
                enc.stdin.write(np.ascontiguousarray(frame))
                if i%90==0:
                    print(f"Rendering {i}/{total} frames",flush=True)
                i += 1
        finally:
            enc.stdin.close()
            dec.stdout.close()
        if enc.wait():
            raise EncodingError("FFmpeg encoder exited early.")
        if dec.wait() or i!=total:
            raise SystemExit("Video assembly failed. No new files exported.")
    return dict(frames=i,encoder=encoder,cutaway_frames=fx.count,detected_faces=camera.seen, face_checks=camera.probes,
                masked_frames=camera.mask_frames, mask_misses=camera.misses,
                beats=[round(t/FPS,2) for t in beats])
