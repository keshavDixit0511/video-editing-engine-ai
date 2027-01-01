"""Local, streaming portrait crop, transition and foreground compositing."""
import subprocess
import os
import time
from contextlib import ExitStack
from concurrent.futures import ThreadPoolExecutor

import motion
import tracks
import render_compute
import render_resume
import cv2
import numpy as np

from short_timeline import FPS
from fractions import Fraction
from render_clock import schedule, shifted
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
        local=next((s for s in profile.get("sections",[]) if s["frame"]<=t<s["end"]),None)
        power=strength if not local else strength*local["punch"]/max(.001,profile["punch"])
        target=power if start<power*.5 else 0
        easing={"impact":8,"clean":21}.get(profile.get("look"),15)
        count=min(total-t,local.get("zoom_frames",easing) if local else easing)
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
        subject = max(faces,key=lambda f:f.bounding_box.width)
        b=subject.bounding_box
        if getattr(self,"floral",None):
            points=np.float32([[p.x*self.w,p.y*self.h] for p in subject.keypoints[:2]])
            if (not jump and getattr(self,"eye_points",None) is not None and self.previous-self.eye_time<4
                and np.linalg.norm(points-self.eye_points)<.08*max(self.w,self.h)):
                points=.65*points+.35*self.eye_points
            self.eye_points=points
            self.eye_time=self.previous
        h,w = thumb.shape[:2]
        self.focus = np.array([(b.origin_x+b.width*.5)/w,(b.origin_y+b.height*.5)/h,b.height/h])
        if self.seen == 1 or jump:
            self.current = self.focus.copy()

    def crop(self, frame, i, event, jump, zoom=0):
        beat=event["frame"] if event else -99
        kind=event["kind"] if event else "none"
        step=1 if jump else max(.01,i-getattr(self,"previous",i-1))
        self.previous=i
        floral=getattr(self,"floral",None)
        if jump and floral:
            self.eye_points=None
        if i-getattr(self,"last_probe",-10)>=(1 if floral else 4) or jump:
            self.follow(frame,jump)
            self.last_probe=i
        self.current += (self.focus-self.current)*(1-.87**step)
        x,y,size = self.current
        distance = abs(i-beat)
        power = max(0,1-distance/6)**2 if kind in ("rack","whip") else 0
        zoom *= np.clip((.45-size)/.16,.12,1)
        # Overscan a whip so the camera travels within the recorded image.
        scale = max(W/self.w,H/self.h)*(1+zoom+(.14*power if kind=="whip" else 0))
        has_eyes=floral and getattr(self,"eye_points",None) is not None and i-self.eye_time<6
        if has_eyes:
            # Move closer for wide shots, never push an already tight face out of frame.
            scale*=1+float(np.clip((.29-size)*2.3,0,.43))
        stabilizer=getattr(self,"stabilizer",None)
        if stabilizer:
            sx,sy=stabilizer.update(frame,i,jump)
            scale*=1.055
            x-=sx
            y-=sy
        dx = float(np.clip(W*.5-x*self.w*scale, W-self.w*scale,0))
        dy = float(np.clip(H*.34-y*self.h*scale, H-self.h*scale,0))
        if kind=="whip" and distance < 6:
            dx = float(np.clip(dx+(1 if i<beat else -1)*power*W*.064,W-self.w*scale,0))
        camera = np.float32([[scale,0,dx],[0,scale,dy]])
        if stabilizer and abs(stabilizer.angle)>.01:
            # Compose in one resampling pass. Keep enough margin for all four corners.
            theta=np.radians(abs(stabilizer.angle))
            mx=(np.cos(theta)*W+np.sin(theta)*H-W)/2
            my=(np.cos(theta)*H+np.sin(theta)*W-H)/2
            camera[0,2]=np.clip(dx,W+mx-self.w*scale,-mx)
            camera[1,2]=np.clip(dy,H+my-self.h*scale,-my)
            rotation=cv2.getRotationMatrix2D((W/2,H/2),stabilizer.angle,1)
            camera=np.float32(rotation@np.vstack((camera,[0,0,1])))
        canvas=getattr(self,"canvas",(W,H))
        if canvas[0]!=W:
            camera*=canvas[0]/W
        if floral:
            self.eyes=None
            if has_eyes:
                self.eyes=(self.eye_points@camera[:,:2].T+camera[:,2])/np.float32(canvas)
        if getattr(self,"compute",None) and "crop" in self.compute.enabled:
            out=self.compute.run("crop",cv2.warpAffine,frame,camera,canvas,None,cv2.INTER_LINEAR,cv2.BORDER_REPLICATE)
        else:
            # The encoder can still be reading the preceding canvas.
            if getattr(self,"recycle_canvas",False):
                if not hasattr(self,"surfaces"):
                    self.surfaces=[None,None]
                self.surfaces.reverse()
                target=self.surfaces[0]
            else:
                target=None
            if (frame.shape[1::-1]==canvas and camera[0,0]==camera[1,1]==1
                    and not (camera[0,1] or camera[1,0] or camera[0,2] or camera[1,2])):
                out=cv2.copyTo(frame,None,target)
            else:
                out=cv2.warpAffine(frame,camera,canvas,dst=target,flags=cv2.INTER_LINEAR,borderMode=cv2.BORDER_REPLICATE)
            if getattr(self,"recycle_canvas",False):
                self.surfaces[0]=out
        if power > .08:
            if kind=="whip":
                out = cv2.blur(out,(1+2*int(24*power),1))
            else:
                out = cv2.GaussianBlur(out,(0,0),.4+power*(5 if kind=="rack" else 3))
        return out, int((y-size*.73)*self.h*scale+dy)

    def layer(self, frame, title, age, head, length=40, jump=False, design=None):
        # Smooth a low-resolution confidence map, then apply it only under the title.
        shared=getattr(self,"foreground",None)
        thumb=shared[0] if shared is not None else cv2.resize(frame,(288,512),interpolation=cv2.INTER_AREA)
        # At high output rates repeated source frames can share a foreground mask.
        if (not jump and age>0 and self.mask is not None and hasattr(self,"mask_input")
                and cv2.norm(thumb,self.mask_input,cv2.NORM_INF)==0):
            alpha=self.mask
        else:
            previous=getattr(self,"mask_input",None)
            self.mask_input=thumb
            if shared is not None:
                alpha=shared[1]
            else:
                result=self.person.segment(picture(self.mp,thumb))
                alpha=result.confidence_masks[0].numpy_view().reshape(512,288).copy()
            if self.mask is not None and age>0 and not jump:
                if design and previous is not None:
                    from blueprint import smooth_mask
                    alpha=smooth_mask(self.mask,alpha,previous,thumb)
                else:
                    alpha=cv2.addWeighted(alpha,.78,self.mask,.22,0)
        self.mask = alpha
        if getattr(self,"measured_mask",None) is not alpha:
            self.measured_mask=alpha
            self.mask_fraction=alpha.mean()
            self.mask_rows=np.flatnonzero((alpha>.55).sum(axis=1)>10)
        if not .025 < self.mask_fraction < .95:
            self.misses += 1
            return
        self.mask_frames += 1
        entry = 1-(1-min(1,(age+1)/9))**3
        opacity = min(1,(age+2)/3,(length-age)/6)
        # Preserve the typeface proportions, including very short and very long keywords.
        limit=design["height"] if design else 335
        fit=min(946/title.shape[1],limit/title.shape[0])
        scale=fit*(.96+.04*entry)
        width,height=max(1,round(title.shape[1]*scale)),max(1,round(title.shape[0]*scale))
        left = (W-width)//2
        rows = self.mask_rows
        if not age or jump or not hasattr(self,"hairline"):
            self.hairline = head
        if len(rows):
            edge = rows[0]*H/alpha.shape[0]
            if not age or jump:
                self.hairline=edge
            elif abs(self.hairline-edge)>18:
                self.hairline+=float(np.clip((edge-self.hairline)*.15,-4,4))
        top = int(np.clip(self.hairline-height*.82,122,485)+48*(1-entry))
        if design:
            left=round(np.clip(W*design["x"]-width/2+design["drift"]*(entry-1)*65,42,W-width-42))
            top=round(.45*top+.55*np.clip(H*design["y"]-height/2,122,590))
        self.title_box=(left,top,left+width,top+height)
        ratio=frame.shape[1]/W
        left,top,width,height=[round(v*ratio) for v in (left,top,width,height)]
        # A 512-row mask scales exactly to half of an even-height canvas.
        # Keep a bilinear guard band below the title. Fall back for other layouts.
        h,w=frame.shape[:2]
        half=h%2==0 and top+height<=h//2-((h+511)//512)
        size=(w,h//2 if half else h)
        if getattr(self,"matte_input",None) is not alpha or self.matte.shape[::-1]!=size:
            self.matte_input=alpha
            self.matte=cv2.resize(alpha[:256] if half else alpha,size,dst=getattr(self,"matte",None))
        if design:
            from blueprint import title_fit
            if not age or jump or not hasattr(self,"title_fit"):
                self.title_fit=title_fit(title,self.matte,left,top,width,height,ratio)
            factor,anchor,y=self.title_fit
            if y is not None:
                width,height=max(1,round(width*factor)),max(1,round(height*factor))
                left=round((w-width)*anchor)
                top=y
                self.title_box=tuple(round(v/ratio) for v in (left,top,left+width,top+height))
        if (getattr(self,"title_source",None) is not title or
                self.title_shape.shape!=(height,width)):
            self.title_source=title
            self.title_shape=cv2.resize(title,(width,height),interpolation=cv2.INTER_LINEAR)
            self.shadow=cv2.GaussianBlur(self.title_shape,(0,0),6*ratio).astype("float32")/255
        shape=self.title_shape
        matte = self.matte[top:top+height,left:left+width]
        # Protect fine hair around the silhouette with a soft outer edge.
        edge=cv2.dilate(matte,np.ones((3,3),np.uint8))
        bg=1-np.clip((cv2.addWeighted(matte,.65,edge,.35,0)-.12)/.71,0,1)
        visible=(bg*shape).sum()/max(1,shape.sum())
        if not age or jump or not hasattr(self,"hide"):
            self.hide=visible<.66
        elif design and visible>.76:
            self.hide=False
        elif visible<.56:
            self.hide=True
        if self.hide:
            self.title_box=None
            self.misses += 1
            self.mask_frames -= 1
            return
        shadow=self.shadow
        region=frame[top:top+height,left:left+width]
        # OpenCV processes packed pixels in one pass. Keep the original float32
        # operation order and NumPy's final truncation to uint8.
        a=bg*opacity*shape/255
        darkness=shadow*bg*opacity*.65
        shade=1-darkness
        keep=1-a
        blended=cv2.multiply(region,cv2.merge([shade]*3),dtype=cv2.CV_32F)
        cv2.multiply(blended,cv2.merge([keep]*3),dst=blended)
        if design:
            from blueprint import title_color
            if not age or jump or not hasattr(self,"title_rgb"):
                self.title_rgb=title_color(design["rgb"],region,bg,shape)
            rgb=self.title_rgb
        else:
            rgb=self.profile["accent"]
        ink=cv2.multiply(cv2.merge([a]*3),tuple(map(float,rgb[::-1])))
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
    budget=render_compute.resources(decision["render_size"][0])
    threads=budget["threads"]
    cv2.setNumThreads(threads)
    w,h = dims
    spans, total = decision["spans"], decision["frames"]
    events=[e for e in decision["events"] if not e.get("covered")]
    zoom=movement(events,spans,total,style)
    if decision.get("reference_zoom"):
        ticks,values=zip(*decision["reference_zoom"])
        zoom+=np.interp(np.arange(total),ticks,values)
    beats=[e["frame"] for e in events]
    if preview:
        scale=min(1,960/h,1600/w)
        w,h=round(w*scale/2)*2,round(h*scale/2)*2
    # Work in presentation order, so variable-rate inputs and held frames keep lip sync.
    first=spans[0][0]
    rate=Fraction(decision["render_rate"])
    from render_clock import audit_schedule, source_filter
    schedule_rows=list(schedule(decision))
    audit_schedule(decision,schedule_rows)
    guard=source_filter(decision)
    # Avoid sending a repeated camera image through the decoder pipe 2-5 times.
    src=decision["source_fps"]
    repeats=int(rate/src) if src>=1 and (rate/src).is_integer() else 1
    interpolate=decision.get("interpolate") and 0<src<float(rate)-.15
    if interpolate:
        repeats=1
    decode_rate=rate/repeats
    segments=None
    if not preview and decision.get("recover",True) and len(schedule_rows)>=9*rate:
        segments=render_resume.Segments(work,source,start,decision,style,encoder,fx,schedule_rows)
    indices,select=decode_indices(schedule_rows,repeats)
    needed=indices[-1]+1
    conversion=f"fps={decode_rate}:start_time=0,scale={w}:{h},setsar=1,tpad=stop_mode=clone:stop_duration=0.5"
    if interpolate:
        conversion=(f"scale={w}:{h},setsar=1,tpad=stop_mode=clone:stop_duration=0.5,"
                    f"minterpolate=fps={rate}:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:vsbmc=1")
    conversion=guard+conversion
    decode = ["ffmpeg","-v","error","-nostdin","-threads",str(min(3,threads)),"-ss",str(start+first/FPS),"-i",str(source),
              "-an","-vf",conversion+select,"-fps_mode","passthrough",
              "-frames:v",str(needed),"-f","rawvideo","-pix_fmt","bgr24","pipe:1"]
    if segments:
        # A resumed decode skips the earlier frames. Keep conversion independent
        # of filter worker scheduling and SIMD rounding at slice boundaries.
        decode[1:1]=["-filter_threads","1","-sws_flags","+accurate_rnd+bitexact"]
    canvas=tuple(decision["render_size"]) if decision["render_size"][0]>1080 else (W,H)
    size="540x960" if preview else "%dx%d"%canvas
    filters=[]
    if decision["render_size"][0]==720:
        filters.append("scale=720:1280:flags=area"+("+accurate_rnd+bitexact" if segments else ""))
    filters.append("format=yuv420p")
    # Independent CPU segments need deterministic lookahead across restarts.
    encoder_threads=1 if segments else min(4,threads)
    codec=(["-c:v","h264_nvenc","-preset","p4","-rc","vbr","-cq","21","-b:v","0"]
           if encoder=="nvenc" else ["-c:v","libx264","-crf","18","-preset","veryfast","-threads",str(encoder_threads)])
    # Keep swscale slice boundaries fixed across changes in available RAM.
    filter_threads=1 if segments else min(3,threads)
    encode = ["ffmpeg","-y","-v","error","-nostdin","-filter_threads",str(filter_threads),"-f","rawvideo","-s",size,"-r",str(rate),
              "-pix_fmt","bgr24","-i","pipe:0","-i","mix.wav","-vf",",".join(filters),
              *codec,
              "-c:a","aac","-b:a","160k","-movflags","+faststart","short.mp4"]
    with ExitStack() as ctx:
        ctx.callback(fx.close)
        layers=tracks.Layers(decision)
        ctx.callback(layers.close)
        mp=face=person=None
        if not decision.get("model_free"):
            import mediapipe as mp
            v = mp.tasks.vision
            check("face.tflite")
            face = ctx.enter_context(v.FaceDetector.create_from_model_path(str(CACHE/"face.tflite")))
            if titles or decision.get("flowers"):
                check("person.tflite")
                person = ctx.enter_context(v.ImageSegmenter.create_from_model_path(str(CACHE/"person.tflite")))
        camera = Camera(mp,face,person,(h,w),style)
        camera.floral=None
        if decision.get("flowers"):
            from floral import Exposure
            camera.floral=Exposure(decision["flowers"],decision.get("grade") is not None)
        camera.canvas=canvas
        camera.recycle_canvas=not budget["low_memory"]
        camera.stabilizer=render_compute.Stabilizer() if decision.get("stabilize") else None
        benchmark=decision.get("benchmark-gpu") and encoder=="nvenc" and not preview
        camera.compute=fx.compute=render_compute.Compute(benchmark,canvas)
        if benchmark:
            decode=render_compute.decoder(decode)
        def detect(small):
            boxes=[]
            for item in face.detect(picture(mp,small)).detections:
                b=item.bounding_box
                boxes.append((b.origin_x,b.origin_y,b.origin_x+b.width,b.origin_y+b.height))
            return boxes
        tracking=FaceTrack(detect)
        region=RegionTracker(decision.get("track_keys",[]))
        import quality
        text=Captions(ctx,work,tiles,decision,style)
        text.samples={}
        checkpoints=quality.checkpoints(decision)
        title_ids={item["frame"]:j+1 for j,item in enumerate(decision["titles"])}
        begin=0
        if segments:
            segments.lock(ctx)
            begin=segments.bind((camera,tracking,region,text,fx,camera.stabilizer))
            if begin:
                indices,select=decode_indices(schedule_rows[begin:],repeats)
                decode[decode.index("-vf")+1]=conversion+select
                decode[decode.index("-frames:v")+1]=str(indices[-1]+1)
            segments.start(encode[:encode.index("pipe:0")+1]+["-vf",",".join(filters),*codec])
            ctx.callback(segments.close)
        if len(conversion+select)>12000:
            script=work/"decode.filter"
            script.write_text(conversion+select,"ascii")
            idx=decode.index("-vf")
            decode[idx:idx+2]=["-filter_script:v",str(script)]
        elif preview and decision.get("preview_proxy"):
            decode=render_resume.preview_proxy(work,decode,source,budget)
        dec = ctx.enter_context(subprocess.Popen(decode,stdout=subprocess.PIPE))
        enc = None if segments else ctx.enter_context(subprocess.Popen(encode,stdin=subprocess.PIPE,cwd=work))
        pause=os.environ.get("REELS_PAUSE")
        pool=ThreadPoolExecutor(max_workers=2,thread_name_prefix="frame-io")
        source_frames=prefetched(dec.stdout,indices,w,h,pool)
        writing=None
        last_shot=None
        if begin:
            prev_t=schedule_rows[begin-1][1]
            last_shot=next((s for s in decision["cutaways"] if s["frame"]<=prev_t<s["end"]),None)
        try:
            for i,(_,t,source_tick,jump) in enumerate(schedule_rows[begin:],begin):
                if pause and os.path.isfile(pause):
                    print("Render paused. Click Resume to continue.",flush=True)
                    while os.path.isfile(pause):
                        time.sleep(.25)
                try:
                    frame=next(source_frames)
                except SystemExit as error:
                    if "-hwaccel" in decode:
                        raise EncodingError("Hardware decoding failed.") from error
                    raise
                event=min(events,key=lambda e:abs(e["frame"]-t),default=None)
                n=int(t)
                z=zoom[n]+(zoom[min(n+1,total-1)]-zoom[n])*(t-n)
                if decision.get("zoom_keys"):
                    z+=motion.key_value(decision["zoom_keys"],t,[0])[0]
                frame,head=camera.crop(frame,t,event,jump,z)
                if camera.floral:
                    matte=None
                    if person:
                        small=cv2.resize(frame,(288,512),interpolation=cv2.INTER_AREA)
                        cached=getattr(camera,"foreground",None)
                        if not jump and cached is not None and np.array_equal(small,cached[0]):
                            matte=cached[1]
                        else:
                            result=person.segment(picture(mp,small))
                            matte=result.confidence_masks[0].numpy_view().reshape(512,288).copy()
                            camera.foreground=(small,matte)
                    camera.floral.probe=i in checkpoints
                    phase=shifted(decision,t) if decision["flowers"].get("continuous") else t
                    frame=camera.floral.paint(frame,phase,camera.eyes,matte)
                    if i in checkpoints:
                        bloom=cv2.resize(frame,(90,160),interpolation=cv2.INTER_AREA)
                    text.mark("Flowers",i)
                camera.title_box=None
                for at,mask,end in titles:
                    if at<=t<end:
                        design=decision["titles"][title_ids[at]-1].get("design")
                        camera.layer(frame,mask,t-at,head,end-at,jump,design)
                        if camera.title_box:
                            text.mark(f"Title {title_ids[at]}",i)
                        break
                shot=next((s for s in decision["cutaways"] if s["frame"]<=t<s["end"]),None)
                previous=fx.count
                frame=fx.apply(frame,t,source_tick,event)
                if fx.transition.window_drawn:
                    text.mark(f"Text window {event['frame']}",i)
                if fx.count>previous and shot:
                    text.mark(f"Insert {decision['cutaways'].index(shot)+1}",i)
                reset=jump or shot is not last_shot
                faces=None
                def obstacles(frame=frame,t=t,reset=reset):
                    nonlocal faces
                    if faces is None:
                        faces=tracking.update(frame,t,reset) if face else [(198,304,882,1040)]
                    boxes=faces+fx.hand_boxes+decision.get("protected_boxes",[])
                    if decision.get("area_keys"):
                        boxes.append(motion.key_value(decision["area_keys"],t,[]))
                    return boxes
                overlays=layers.paint(frame,i,obstacles)
                if faces is None:
                    faces=tracking.update(frame,t,reset) if face else [(198,304,882,1040)]
                tracked=region.update(frame,t,reset)
                last_shot=shot
                occupied=[camera.title_box] if camera.title_box else []
                occupied.extend(overlays)
                occupied.extend(tracked)
                occupied.extend(decision.get("protected_boxes",[]))
                if decision.get("area_keys"):
                    occupied.append(tuple(round(v) for v in motion.key_value(decision["area_keys"],t,[])))
                fx.graphics(frame,t,source_tick,faces+occupied,shot)
                for number in fx.drawn:
                    text.mark(f"Graphic {number+1}",i)
                for number in layers.drawn:
                    text.mark(f"Overlay {number+1}",i)
                occupied.extend(fx.occupied)
                text.paint(frame,t,faces,fx.hand_boxes,occupied,i)
                if preview:
                    frame=cv2.resize(frame,(540,960),interpolation=cv2.INTER_AREA)
                if i in checkpoints:
                    thumb=cv2.resize(frame,(90,160),interpolation=cv2.INTER_AREA)
                    if camera.floral:
                        text.mark("Bloom samples",i)
                        delta=cv2.subtract(bloom,camera.floral.base_sample).max(axis=2)
                        survived=cv2.absdiff(bloom,thumb).max(axis=2)<12
                        if np.mean((delta>18)&survived)>.012:
                            text.mark("Visible blooms",i)
                    text.samples[str(i)]=cv2.cvtColor(thumb,cv2.COLOR_BGR2GRAY).tobytes().hex()
                if writing is not None:
                    writing.result()
                sink=segments.proc if segments else enc
                writing=pool.submit(sink.stdin.write,np.ascontiguousarray(frame))
                if segments and i+1==segments.next:
                    writing.result()
                    writing=None
                    segments.checkpoint()
                if i%90==0:
                    if i and render_compute.psutil.virtual_memory().available<768*2**20:
                        if cv2.getNumThreads()>1:
                            cv2.setNumThreads(1)
                        budget["throttled"]=True
                        time.sleep(.15)
                    print(f"Rendering {i}/{len(schedule_rows)} frames",flush=True)
            if writing is not None:
                writing.result()
        finally:
            # Complete pending IO before closing either pipe, including error paths.
            pool.shutdown(wait=True)
            if enc:
                enc.stdin.close()
            dec.stdout.close()
        if segments:
            segments.finish()
        elif enc.wait():
            raise EncodingError("FFmpeg encoder exited early.")
        if dec.wait() and "-hwaccel" in decode:
            raise EncodingError("Hardware decoding stopped.")
        if dec.returncode or text.checked!=decision["render_frames"]:
            raise SystemExit("Video assembly failed. No new files exported.")
    return dict(source_frames_checked=len(schedule_rows),pixel_samples=text.samples,resources=budget,coverage=text.coverage,gpu_operations=sorted(camera.compute.enabled),gpu_comparison=camera.compute.metrics,
                gpu_status=camera.compute.status,
                decoder="cuda" if "-hwaccel" in decode else "software",hidden_cards=getattr(fx,"hidden_cards",0),
                resumed_frames=begin,segments=segments,tracking_stops=region.failures,frames=text.checked,unstable_captions=sorted(text.unstable),corrections=text.corrections(),layout_checks=text.checked,caption_positions=text.adjustments,
                unplaced_frames=text.hidden,tracking_fallback_frames=tracking.missing,tracking_detections=tracking.detections,
                encoder=encoder,cutaway_frames=fx.count,detected_faces=camera.seen, face_checks=camera.probes,
                masked_frames=camera.mask_frames, mask_misses=camera.misses,
                beats=[round(t/FPS,2) for t in beats])
