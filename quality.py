import json
from fractions import Fraction
import re
import subprocess
import threading
import time

import psutil


class Meter:
    def __enter__(self):
        self.start=time.monotonic()
        self.stop=threading.Event()
        self.peak=0
        self.low=psutil.virtual_memory().available
        def watch():
            process=psutil.Process()
            while not self.stop.is_set():
                rss=0
                for p in [process]+process.children(recursive=True):
                    try:
                        rss+=p.memory_info().rss
                    except psutil.Error:
                        pass
                self.peak=max(self.peak,rss)
                self.low=min(self.low,psutil.virtual_memory().available)
                self.stop.wait(.4)
        self.thread=threading.Thread(target=watch,daemon=True)
        self.thread.start()
        return self

    def __exit__(self,*args):
        self.stop.set()
        self.thread.join()

    def results(self):
        return dict(seconds=round(time.monotonic()-self.start,2),sampled_process_tree_mib=round(self.peak/2**20),
                    min_free_mib=round(self.low/2**20))


def encoder(force_cpu):
    if force_cpu:
        return "cpu"
    try:
        p=subprocess.run(["ffmpeg","-nostdin","-v","error","-f","lavfi","-i","color=size=1080x1920:rate=30",
                          "-frames:v","2","-c:v","h264_nvenc","-f","null","-"],
                          capture_output=True,timeout=12)
        if p.returncode==0:
            return "nvenc"
    except subprocess.TimeoutExpired:
        pass
    return "cpu"


def probe(path):
    command = ["ffprobe","-v","error","-show_streams","-of","json",str(path)]
    streams = json.loads(subprocess.check_output(command))["streams"]
    video = next((s for s in streams if s["codec_type"]=="video" and not s["disposition"]["attached_pic"]),None)
    audio = next((s for s in streams if s["codec_type"]=="audio"),None)
    if not video:
        raise SystemExit(f"{path.name} needs a video track.")
    return video,audio


def dimensions(v,width=1080):
    w,h = v["width"],v["height"]
    rotation = next((s["rotation"] for s in v.get("side_data_list",[]) if "rotation" in s),0)
    if abs(rotation)%180 == 90:
        w,h = h,w
    scale = min(1,1920*(width/1080)/h,3456*(width/1080)/w)
    return round(w*scale/2)*2,round(h*scale/2)*2


def checkpoints(plan):
    from render_clock import caption_ranges,presentation_frame
    import tracks
    count=plan["render_frames"]
    rate=float(Fraction(plan["render_rate"]))
    points={0,count-1,count//2}
    blooms=plan.get("flowers",{}).get("ticks",[])
    for a,b in zip(blooms,blooms[1:]):
        for t in (a,(a+b)/2,b-1):
            points.add(round(t*rate/30) if plan["flowers"].get("continuous") else presentation_frame(plan,t))
    for a,b in caption_ranges(plan):
        points.update((a-1,a,b-1,b))
    for key in ("events","titles","callouts","cutaways"):
        for item in plan.get(key,[]):
            a=presentation_frame(plan,item["frame"])
            b=presentation_frame(plan,item.get("end",item["frame"]+item.get("duration",29)))
            points.update((a-1,a,(a+b)//2,b-1,b))
    for clip in tracks.active(plan,"Video"):
        a=round(clip["start"]*rate)
        b=round((clip["start"]+clip["length"])*rate)
        points.update((a,(a+b)//2,b-1))
    points=sorted(n for n in points if 0<=n<count)
    if len(points)>192:
        points=[points[round(j*(len(points)-1)/191)] for j in range(192)]
    boundaries=set()
    offset=0
    for start,end in plan.get("spans",[])[:-1]:
        offset+=end-start
        boundaries.add(presentation_frame(plan,offset))
    boundaries.update(presentation_frame(plan,a) for a,_ in plan.get("frame_cuts",[]))
    return set(points)|{j for i in boundaries for j in (i-1,i) if 0<=j<count}


def pixel_checks(path,expected):
    import numpy as np
    actual=np.fromfile(path,dtype=np.uint8)
    if len(actual)!=len(expected)*90*160:
        raise SystemExit("Incomplete decoded frame verification.")
    failures=[]
    for n,frame in zip(sorted(map(int,expected)),actual.reshape(-1,160,90)):
        reference=np.frombuffer(bytes.fromhex(expected[str(n)]),np.uint8).reshape(160,90)
        diff=np.abs(frame.astype(np.int16)-reference)
        if diff.mean()>8 or diff.reshape(32,5,18,5).mean(axis=(1,3)).max()>32:
            failures.append(n)
    return failures


def verify(target,plan,preview,expected=None):
    v,a=probe(target)
    if not a:
        raise SystemExit("The exported audio stream is missing.")
    from render_clock import shifted
    duration=shifted(plan,plan["frames"])/30
    skew=abs(float(a["duration"])-duration)
    rate=Fraction(plan.get("render_rate","30"))
    if (a.get("channels")!=plan.get("channels",1) or int(v["nb_frames"])!=plan.get("render_frames",plan["frames"]) or skew>.085
            or abs(float(Fraction(v["avg_frame_rate"])-rate))>.01 or v["codec_name"]!="h264"
            or a["codec_name"]!="aac" or v["pix_fmt"]!="yuv420p"
            or (v["width"],v["height"])!=tuple(plan.get("render_size",[540,960] if preview else [1080,1920]))):
        raise SystemExit("Export failed frame, audio or format checks.")
    # Map the same decoded video to QA and the review sheet. Check progress on
    # the null output so a completed contact sheet cannot hide an early exit.
    sheet=target.with_name("review.jpg")
    extra=[]
    pixels=target.with_name("decoded.gray")
    if expected:
        terms=[f"eq(n,{n})" for n in sorted(map(int,expected))]
        while len(terms)>1:
            terms=["("+"+".join(terms[i:i+16])+")" for i in range(0,len(terms),16)]
        selection=terms[0]
        extra=["-map","0:v:0","-vf",f"select='{selection}',scale=90:160:flags=area:out_range=full,format=gray",
               "-fps_mode","passthrough","-threads","1","-f","rawvideo",str(pixels)]
    if extra and len(extra[3])>12000:
        script=target.with_name("verify.filter")
        script.write_text(extra[3],"ascii")
        extra[2:4]=["-filter_script:v",str(script)]
    test=subprocess.run(["ffmpeg","-nostdin","-progress","pipe:1","-hide_banner","-nostats","-xerror","-threads","3","-i",str(target),
        "-map","0:v:0","-map","0:a:0","-vf","scale=180:320,blackdetect=d=0.10:pix_th=0.075,freezedetect=n=-54dB:d=1.5",
        "-af","ebur128=peak=true:framelog=verbose,volumedetect","-f","null","-",
        "-map","0:v:0","-vf",f"fps={6/round(duration,5)}:round=up,scale=225:400,tile=6x1:padding=4:color=0x101218",
        "-frames:v","1","-q:v","2",str(sheet),*extra],capture_output=True,check=True)
    counts=re.findall(rb"(?m)^frame=\s*(\d+)",test.stdout)
    if not counts or int(counts[-1])!=int(v["nb_frames"]) or not sheet.is_file():
        raise SystemExit("Incomplete export check or missing review sheet.")
    log=test.stderr.decode(errors="replace")
    levels=re.findall(r"max_volume: ([-\d.]+) dB",log)
    if (not levels or float(levels[-1])<-55) and not plan.get("allow_silence"):
        raise SystemExit("Export is silent or too quiet. Check the microphone.")
    issues=[]
    if expected:
        failed=pixel_checks(pixels,expected)
        if failed:
            issues.append(f"Decoded picture differs from the composite at {len(failed)} samples starting at frame {failed[0]}.")
    loud=re.findall(r"\bI:\s+([-\d.]+) LUFS",log)
    peaks=re.findall(r"Peak:\s+([-\d.]+) dBFS",log)
    if loud and not plan.get("allow_silence") and not -20<=float(loud[-1])<=-12:
        issues.append("Speech mix outside the -20 to -12 LUFS review range.")
    if float(levels[-1])>=-.1 or (peaks and float(peaks[-1])>-.5):
        issues.append("Check audio peaks.")
    signal_events=[]
    for label,t in re.findall(r"(black_start|freeze_start):\s*([\d.]+)",log):
        signal_events.append(dict(kind=label,seconds=float(t)))
        issues.append(f"{label} at {t}s")
    for line in plan["captions"]:
        length=shifted(plan,line["end"])-shifted(plan,line["frame"])
        if (not .14<=line.get("render_y",line["y"])<=.76 or length<4 or
                len(line["text"].split())*30>max(length+4,8)*5.5):
            issues.append(f"Caption position or speed at {shifted(plan,line['frame'])/30:.2f}s")
    for shot in plan["cutaways"]:
        if shot["end"]-shot["frame"]<15:
            issues.append(f"Very short insert near {shifted(plan,shot['frame'])/30:.2f}s. Check readability.")
    issues.extend(timeline_checks(plan))
    return dict(signal_events=signal_events,decoded_samples=len(expected or {}),video=[v["width"],v["height"]],fps=float(rate),duration_difference_ms=round(skew*1000,1),
                integrated_lufs=float(loud[-1]) if loud else None,true_peak_dbtp=float(peaks[-1]) if peaks else None,
                peak_dbfs=float(levels[-1]) if levels else None,issues=issues,full_decode=True)


def cover_frame(plan,samples):
    """Prefer a sharp, face-on moment with settled type. Avoid cuts and graphic entrances."""
    source=[i for a,b in plan["spans"] for i in range(a,b)]
    def score(i):
        sample=min(samples,key=lambda s:abs(s["t"]*30-source[i]),default={})
        good_title=any(t["frame"]+9<=i<t["end"]-7 for t in plan["titles"])
        caption=any(c["frame"]+4<=i<c["end"] for c in plan["captions"])
        insert=any(c["frame"]<=i<c["end"] for c in plan["cutaways"])
        moving=any(abs(e["frame"]-i)<8 and e["kind"] not in ("match","none") for e in plan["events"])
        return (sample.get("quality",0)+.6*sample.get("face",False)+.8*good_title+.25*caption
                -2*insert-2*moving-.35*sample.get("turn",False)+min(sample.get("sharp",0)/1200,.2))
    return max(range(min(6,len(source)-1),len(source),4),key=score)


def cover(work,frame):
    out=work/"cover.jpg"
    subprocess.run(["ffmpeg","-v","error","-nostdin","-ss",f"{frame/30:.6f}","-i",str(work/"short.mp4"),
                    "-frames:v","1","-q:v","2","-update","1",str(out)],check=True)
    if not out.is_file():
        raise SystemExit("Could not extract the cover frame.")
    return out


def timeline_checks(plan):
    from render_clock import shifted
    end=shifted(plan,plan["frames"])/30
    issues=[]
    events=sorted(shifted(plan,e["frame"])/30 for e in plan["events"]
                  if not e.get("covered") and e["kind"] not in ("none","match"))
    for i,t in enumerate(events):
        if i>=3 and t-events[i-3]<2:
            issues.append(f"Four transitions within two seconds near {t:.2f}s.")
            break
    for a,b in zip(plan["captions"],plan["captions"][1:]):
        if shifted(plan,a["end"])>shifted(plan,b["frame"])+.01:
            issues.append(f"Overlapping speech cues near {shifted(plan,b['frame'])/30:.2f}s.")
    import tracks
    videos=list(tracks.active(plan,"Video"))
    for lane in plan.get("tracks",[]):
        if lane.get("off"):
            continue
        for clip in lane["clips"]:
            if lane["kind"]=="Video":
                if not is_split_panel(clip,videos):
                    hit=first_collision(plan,clip,end)
                    if hit is not None:
                        issues.append(f"Inset at {hit:.3f}s may obscure the speaker. Check Tracks.")
            if clip["start"]+clip["length"]>end+.001:
                issues.append(f"{lane['kind']} clip at {clip['start']:.2f}s exceeds the end. Trim it in Tracks.")
    for a,_ in plan.get("frame_cuts",[]):
        duration=shifted(plan,a)/30
        if .001<duration<.18 or .001<end-duration<.18:
            issues.append(f"Very short edge after cut at {duration:.3f}s.")
    return issues


def is_split_panel(clip,videos):
    """Exempt two non-overlapping panels that jointly fill the frame."""
    from tracks import value
    from safe_type import overlap
    if clip.get("keys"):
        return False
    x,y,w,h,level=value(clip,0)
    for other in videos:
        if other is clip or other.get("keys") or other["start"]!=clip["start"] or other["length"]!=clip["length"]:
            continue
        a,b,c,d,opacity=value(other,0)
        if min(level,opacity)==100 and abs(w*h+c*d-10000)<.001 and not overlap((x,y,x+w,y+h),(a,b,a+c,b+d)):
            return True
    return False


def first_collision(plan,clip,end):
    """Check the full path on the export clock, including moving protection boxes."""
    import math
    from tracks import value
    from safe_type import overlap
    from render_clock import original
    from motion import key_value
    rate=float(Fraction(plan.get("full_rate",plan.get("render_rate","30"))))
    first=math.ceil(clip["start"]*rate-1e-7)
    last=math.ceil(min(end,clip["start"]+clip["length"])*rate-1e-7)
    fixed=[*plan.get("protected_boxes",[]),(198,304,882,1040)]
    keys=plan.get("area_keys",[])
    if not keys and not clip.get("keys"):
        last=min(last,first+1)
    for i in range(first,last):
        t=i/rate
        x,y,w,h,opacity=value(clip,max(0,t-clip["start"]))
        if not opacity or (w>=99.99 and h>=99.99):
            continue
        rect=(x*10.8,y*19.2,(x+w)*10.8,(y+h)*19.2)
        if any(overlap(rect,box) for box in fixed) or (keys and overlap(rect,key_value(keys,original(plan,t),[]))):
            return t


def coverage_issues(plan,drawn):
    """Compare independent scheduled frame ranges with compositor observations."""
    from bisect import bisect_left
    from render_clock import schedule,caption_ranges
    import tracks
    ticks=[row[1] for row in schedule(plan)]
    rate=float(Fraction(plan["render_rate"]))
    issues=[]
    def compare(name,first,last):
        if last<=first:
            return
        count,start,end=drawn.get(name,[0,-1,-1])
        if (count,start,end)!=(last-first,first,last-1):
            issues.append(f"{name} at {first/rate:.3f}s drawn on {count} of {last-first} expected frames. Check timing or obstruction.")
    def check(name,a,b):
        first,last=bisect_left(ticks,round(a,8)),bisect_left(ticks,round(b,8))
        if first==last and b>a:
            from render_clock import shifted
            if shifted(plan,b)>shifted(plan,a)+1e-7:
                issues.append(f"{name} has no visible frame at this FPS.")
        compare(name,first,last)
    for i,(first,last) in enumerate(caption_ranges(plan)):
        compare(f"Caption {i+1}",first,last)
    if plan.get("flowers"):
        compare("Flowers",0,len(ticks))
        sampled=drawn.get("Bloom samples",[0])[0]
        visible=drawn.get("Visible blooms",[0])[0]
        if not sampled:
            issues.append("Flower visibility was not measured. Review the export before archiving.")
        elif visible<sampled*.6:
            issues.append(f"Flower detail visible at {visible} of {sampled} checks. Review overlay opacity and framing.")
    for e in plan.get("events",[]):
        if e["kind"]=="type-window" and not e.get("covered"):
            check(f"Text window {e['frame']}",e["frame"],e["frame"]+e.get("duration",8))
    for key,label in [("titles","Title"),("cutaways","Insert"),("callouts","Graphic")]:
        for i,c in enumerate(plan.get(key,[])):
            end=c.get("end",c["frame"]+29)
            if key=="callouts" and "card" not in c:
                end=min(end,c["frame"]+29)
            check(f"{label} {i+1}",c["frame"],end)
    if plan.get("lower_third"):
        c=plan["lower_third"]
        check("Speaker",c["frame"],c["end"])
    for i,c in enumerate(tracks.active(plan,"Video")):
        import math
        first=max(0,math.ceil((c["start"]-1e-8)*rate))
        last=min(len(ticks),math.ceil((c["start"]+c["length"]-1e-8)*rate))
        name=f"Overlay {i+1}"
        if c.get("keys"):
            indices=[n for n in range(first,last) if tracks.value(c,max(0,n/rate-c["start"]))[-1]>0]
            if indices and drawn.get(name)!=[len(indices),indices[0],indices[-1]]:
                issues.append(f"{name} coverage differs from its opacity keys. Check Tracks.")
        elif c.get("level",100)>0:
            compare(name,first,last)
    return issues
