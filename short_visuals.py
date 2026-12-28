"""Local, streaming portrait crop, transition and foreground compositing."""
import subprocess
import os
import time
from contextlib import ExitStack
from concurrent.futures import ThreadPoolExecutor

import motion
import cv2
import numpy as np

from short_timeline import FPS
from fractions import Fraction
from render_clock import schedule
from safe_type import Captions, FaceTrack, RegionTracker
from vision_setup import CACHE, check

W,H = 1080,1920


class EncodingError(RuntimeError):
    pass


def movement(events,spans,total,profile):
    """Two stable framings. Ease into an emphasis, hold, then reset on a cut."""
    positions=np.zeros(total,np.float32)
    joins=set(np.cumsum([b-a for a,b in spans])[:-1])
    strength=min(.14,profile["punch"])*{"clean":.55,"editorial":.86}.get(profile.get("look"),1)
    pushes={round(e["frame"]) for e in events if e["kind"]=="push"}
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
        if self.face is None:
            return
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
        step=1 if jump else max(.01,i-getattr(self,"previous",i-1))
        self.previous=i
        if i-getattr(self,"last_probe",-10)>=4 or jump:
            self.follow(frame,jump)
            self.last_probe=i
        self.current += (self.focus-self.current)*(1-.87**step)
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
        canvas=getattr(self,"canvas",(W,H))
        if canvas[0]!=W:
            camera*=canvas[0]/W
        out = cv2.warpAffine(frame,camera,canvas,flags=cv2.INTER_LINEAR,borderMode=cv2.BORDER_REPLICATE)
        if power > .08:
            if kind=="whip":
                out = cv2.blur(out,(1+2*int(24*power),1))
            else:
                out = cv2.GaussianBlur(out,(0,0),.4+power*(5 if kind=="rack" else 3))
        return out, int((y-size*.73)*self.h*scale+dy)

    def layer(self, frame, title, age, head, length=40, jump=False):
        # Smooth a low-resolution confidence map, then apply it only under the title.
        thumb = cv2.resize(frame,(288,512),interpolation=cv2.INTER_AREA)
        # At high output rates repeated source frames can share a foreground mask.
        if (not jump and age>0 and self.mask is not None and hasattr(self,"mask_input")
                and cv2.norm(thumb,self.mask_input,cv2.NORM_INF)==0):
            alpha=self.mask
        else:
            self.mask_input=thumb
            result=self.person.segment(picture(self.mp,thumb))
            alpha=result.confidence_masks[0].numpy_view().reshape(512,288).copy()
            if self.mask is not None and age>0 and not jump:
                alpha=cv2.addWeighted(alpha,.78,self.mask,.22,0)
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
        if (getattr(self,"title_source",None) is not title or
                self.title_shape.shape!=(height,width)):
            self.title_source=title
            self.title_shape=cv2.resize(title,(width,height),interpolation=cv2.INTER_LINEAR)
            self.shadow=cv2.GaussianBlur(self.title_shape,(19,19),6).astype("float32")/255
        shape=self.title_shape
        if getattr(self,"matte_input",None) is not alpha:
            self.matte_input=alpha
            self.matte=cv2.resize(alpha,(W,H),dst=getattr(self,"matte",None))
        matte = self.matte[top:top+height,left:left+width]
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
        self.title_box=(left,top,left+width,top+height)
        shadow=self.shadow
        if frame.shape[1]!=W:
            scale=frame.shape[1]/W
            left,top,width,height=[round(v*scale) for v in (left,top,width,height)]
            shape=cv2.resize(shape,(width,height))
            shadow=cv2.resize(shadow,(width,height))
            bg=cv2.resize(bg,(width,height))
        region=frame[top:top+height,left:left+width]
        # OpenCV processes packed pixels in one pass. Keep the original float32
        # operation order and NumPy's final truncation to uint8.
        a=bg*opacity*shape/255
        darkness=shadow*bg*opacity*.65
        shade=1-darkness
        keep=1-a
        blended=cv2.multiply(region,cv2.merge([shade]*3),dtype=cv2.CV_32F)
        cv2.multiply(blended,cv2.merge([keep]*3),dst=blended)
        ink=cv2.multiply(cv2.merge([a]*3),tuple(map(float,self.profile["accent"][::-1])))
        region[:]=cv2.add(blended,ink)


def decode_indices(rows,repeats):
    """Omit long discarded sections from the pipe, retaining the FFmpeg FPS clock."""
    indices=[row[0]//repeats for row in rows]
    gaps=[(a+1,b-1) for a,b in zip([-1]+indices,indices) if b-a>4]
    # Keep the filter short even on heavily sliced edits.
    if not gaps or len(gaps)>96:
        return indices,""
    expr="+".join(f"between(n,{a},{b})" for a,b in gaps)
    skip=next_gap=0
    for i,n in enumerate(indices):
        if next_gap<len(gaps) and n>gaps[next_gap][1]:
            a,b=gaps[next_gap]
            skip+=b-a+1
            next_gap+=1
        indices[i]=n-skip
    return indices,f",select='not({expr})'"


def prefetched(pipe,indices,w,h,pool):
    """Read ahead by one frame. Reuse two buffers independent of reel length."""
    current=np.empty((h,w,3),np.uint8)
    spare=np.empty_like(current)
    decoded=-1
    pending=pool.submit(pipe.readinto,spare)
    for index in indices:
        while decoded<index:
            if pending.result()!=spare.nbytes:
                raise SystemExit("Video ends before the selected audio. Shorten the duration.")
            decoded+=1
            current,spare=spare,current
            if decoded<indices[-1]:
                pending=pool.submit(pipe.readinto,spare)
        yield current


def frames(work, source, start, dims, titles, style, decision,fx,encoder,preview,tiles):
    cv2.setNumThreads(min(6,max(1,(os.cpu_count() or 6)//2)))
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
    rate=Fraction(decision["render_rate"])
    schedule_rows=list(schedule(decision))
    # Avoid sending a repeated camera image through the decoder pipe 2-5 times.
    src=decision["source_fps"]
    repeats=int(rate/src) if src>=1 and (rate/src).is_integer() else 1
    interpolate=decision.get("interpolate") and 0<src<float(rate)-.15
    if interpolate:
        repeats=1
    decode_rate=rate/repeats
    indices,select=decode_indices(schedule_rows,repeats)
    needed=indices[-1]+1
    conversion=f"fps={decode_rate}:start_time=0,scale={w}:{h},setsar=1,tpad=stop_mode=clone:stop_duration=0.5"
    if interpolate:
        conversion=(f"scale={w}:{h},setsar=1,tpad=stop_mode=clone:stop_duration=0.5,"
                    f"minterpolate=fps={rate}:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:vsbmc=1")
    decode = ["ffmpeg","-v","error","-nostdin","-threads","3","-ss",str(start+first/FPS),"-i",str(source),
              "-an","-vf",conversion+select,"-fps_mode","passthrough",
              "-frames:v",str(needed),"-f","rawvideo","-pix_fmt","bgr24","pipe:1"]
    canvas=tuple(decision["render_size"]) if decision["render_size"][0]>1080 else (W,H)
    size="540x960" if preview else "%dx%d"%canvas
    filters=[]
    if decision["render_size"][0]==720:
        filters.append("scale=720:1280:flags=area")
    filters.append("format=yuv420p")
    codec=(["-c:v","h264_nvenc","-preset","p4","-rc","vbr","-cq","21","-b:v","0"]
           if encoder=="nvenc" else ["-c:v","libx264","-crf","18","-preset","veryfast","-threads","4"])
    encode = ["ffmpeg","-y","-v","error","-nostdin","-filter_threads","3","-f","rawvideo","-s",size,"-r",str(rate),
              "-pix_fmt","bgr24","-i","pipe:0","-i","mix.wav","-vf",",".join(filters),
              *codec,
              "-c:a","aac","-b:a","160k","-movflags","+faststart","short.mp4"]
    with ExitStack() as ctx:
        ctx.callback(fx.close)
        mp=face=person=None
        if not decision.get("model_free"):
            import mediapipe as mp
            v = mp.tasks.vision
            check("face.tflite")
            face = ctx.enter_context(v.FaceDetector.create_from_model_path(str(CACHE/"face.tflite")))
            if titles:
                check("person.tflite")
                person = ctx.enter_context(v.ImageSegmenter.create_from_model_path(str(CACHE/"person.tflite")))
        camera = Camera(mp,face,person,(h,w),style)
        camera.canvas=canvas
        def detect(small):
            boxes=[]
            for item in face.detect(picture(mp,small)).detections:
                b=item.bounding_box
                boxes.append((b.origin_x,b.origin_y,b.origin_x+b.width,b.origin_y+b.height))
            return boxes
        tracking=FaceTrack(detect)
        region=RegionTracker(decision.get("track_keys",[]))
        text=Captions(ctx,work,tiles,decision,style)
        dec = ctx.enter_context(subprocess.Popen(decode,stdout=subprocess.PIPE))
        enc = ctx.enter_context(subprocess.Popen(encode,stdin=subprocess.PIPE,cwd=work))
        pause=os.environ.get("REELS_PAUSE")
        pool=ThreadPoolExecutor(max_workers=2,thread_name_prefix="frame-io")
        source_frames=prefetched(dec.stdout,indices,w,h,pool)
        writing=None
        last_shot=None
        try:
            for i,(_,t,source_tick,jump) in enumerate(schedule_rows):
                if pause and os.path.isfile(pause):
                    print("Render paused. Click Resume to continue.",flush=True)
                    while os.path.isfile(pause):
                        time.sleep(.25)
                frame=next(source_frames)
                event=min(events,key=lambda e:abs(e["frame"]-t),default=None)
                n=int(t)
                z=zoom[n]+(zoom[min(n+1,total-1)]-zoom[n])*(t-n)
                if decision.get("zoom_keys"):
                    z+=motion.key_value(decision["zoom_keys"],t,[0])[0]
                frame,head=camera.crop(frame,t,event,jump,z)
                camera.title_box=None
                for at,mask,end in titles:
                    if at<=t<end:
                        camera.layer(frame,mask,t-at,head,end-at,jump)
                        break
                shot=next((s for s in decision["cutaways"] if s["frame"]<=t<s["end"]),None)
                frame=fx.apply(frame,t,source_tick,event)
                faces=tracking.update(frame,t,jump or shot is not last_shot) if face else [(198,304,882,1040)]
                tracked=region.update(frame,t,jump or shot is not last_shot)
                last_shot=shot
                occupied=[camera.title_box] if camera.title_box else []
                occupied.extend(tracked)
                occupied.extend(decision.get("protected_boxes",[]))
                if decision.get("area_keys"):
                    occupied.append(tuple(round(v) for v in motion.key_value(decision["area_keys"],t,[])))
                if canvas[0]==W or not (fx.logo is not None or decision["callouts"]):
                    fx.graphics(frame,t,source_tick,faces+occupied,shot)
                else:
                    proxy=cv2.resize(frame,(W,H),interpolation=cv2.INTER_AREA)
                    fx.graphics(proxy,t,source_tick,faces+occupied,shot)
                    for box in fx.occupied:
                        l,top,r,b=map(int,box)
                        x,y,right,bottom=[round(v*canvas[0]/W) for v in box]
                        frame[y:bottom,x:right]=cv2.resize(proxy[top:b,l:r],(right-x,bottom-y))
                occupied.extend(fx.occupied)
                text.paint(frame,t,faces,fx.hand_boxes,occupied,i)
                if preview:
                    frame=cv2.resize(frame,(540,960),interpolation=cv2.INTER_AREA)
                if writing is not None:
                    writing.result()
                writing=pool.submit(enc.stdin.write,np.ascontiguousarray(frame))
                if i%90==0:
                    print(f"Rendering {i}/{len(schedule_rows)} frames",flush=True)
            if writing is not None:
                writing.result()
        finally:
            # Complete pending IO before closing either pipe, including error paths.
            pool.shutdown(wait=True)
            enc.stdin.close()
            dec.stdout.close()
        if enc.wait():
            raise EncodingError("FFmpeg encoder exited early.")
        if dec.wait() or text.checked!=decision["render_frames"]:
            raise SystemExit("Video assembly failed. No new files exported.")
    return dict(tracking_stops=region.failures,frames=text.checked,unstable_captions=sorted(text.unstable),corrections=text.corrections(),layout_checks=text.checked,caption_positions=text.adjustments,
                unplaced_frames=text.hidden,tracking_fallback_frames=tracking.missing,tracking_detections=tracking.detections,
                encoder=encoder,cutaway_frames=fx.count,detected_faces=camera.seen, face_checks=camera.probes,
                masked_frames=camera.mask_frames, mask_misses=camera.misses,
                beats=[round(t/FPS,2) for t in beats])
