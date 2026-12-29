"""Saved plans use 30 units per second. Output frames use a separate exact rational clock."""
from fractions import Fraction
from short_timeline import FPS

RATES = (24,25,30,50,60,90,120)
SIZES = (720,1080,1440,2160)


def configure(plan, video, rate, width, preview, precise=False):
    try:
        source = Fraction(video.get("avg_frame_rate","0"))
    except (ValueError,ZeroDivisionError):
        source = Fraction(0)
    rate = rate or plan.get("export_fps",30)
    width = int(width or plan.get("export_width",1080))
    if str(rate) == "source":
        actual = source if 1 <= source <= 120 else Fraction(120 if source>120 else 30)
    elif str(rate) in map(str,RATES):
        actual = Fraction(int(rate))
    else:
        raise SystemExit("Choose source FPS or a supported frame rate up to 120.")
    if width not in SIZES:
        raise SystemExit("Unsupported export resolution.")
    plan.update(export_fps=str(rate), export_width=width, source_fps=float(source))
    plan["source_rate"]=str(source)
    plan["full_rate"]=str(actual)
    if preview:
        actual, width = actual if precise else min(actual,Fraction(30)), 540
    plan.update(render_rate=str(actual), render_size=[width,width*16//9],
                render_frames=max(1,round(plan["frames"]*actual/FPS)))
    plan["frame_cuts"]=merge_cuts(plan.get("frame_cuts",[]),plan["frames"])
    plan["render_frames"]-=len(excluded_frames(plan))
    if plan["render_frames"] < max(1,float(actual)*.24):
        raise SystemExit("Frame cuts leave less than a quarter second. Clear or shorten the cuts.")


def manual_edges(spans,cuts):
    """Map any fractional source-cut edges left after whole-tick planning."""
    result=[]
    offset=0
    for a,b in spans:
        for x,y in cuts:
            first,last=max(a,x*FPS),min(b,y*FPS)
            if last-first>1e-7:
                result.append([offset+first-a,offset+last-a])
        offset+=b-a
    return merge_cuts(result,offset)


def all_cuts(plan):
    """Padding is internal and cannot be restored by clearing user cuts."""
    cuts=plan.get("frame_cuts",[])
    if not plan.get("pad_samples"):
        return cuts
    from short_timeline import STEP
    end=plan["frames"]
    return merge_cuts([*cuts,[end-plan["pad_samples"]/STEP,end]],end)


def excluded_frames(plan):
    # Quantize cumulative removed time so many sub-frame cuts cannot drift
    # from audio when a 120 fps plan is reviewed or exported at a lower rate.
    cuts=all_cuts(plan)
    if not cuts:
        return set()
    rate=Fraction(plan["render_rate"])/FPS
    total=round(plan["frames"]*rate)
    removed=0.
    last=0
    excluded=set()
    for a,b in cuts:
        removed+=b-a
        target=total-round((plan["frames"]-removed)*float(rate))
        count=target-len(excluded)
        start=max(last,round(a*float(rate)))
        stop=min(total,start+count)
        excluded.update(range(start,stop))
        last=stop
    # A cut at the very end may have rounded past the final frame.
    i=total-1
    while len(excluded)<target:
        excluded.add(i)
        i-=1
    return excluded


def merge_cuts(cuts,total):
    result=[]
    for a,b in sorted(cuts):
        if not 0<=a<b<=total:
            raise SystemExit("Frame cut outside this plan.")
        if result and a<=result[-1][1]+1e-8:
            result[-1][1]=max(result[-1][1],b)
        else:
            result.append([a,b])
    return result


def shifted(plan,tick):
    return tick-sum(max(0,min(b,tick)-a) for a,b in all_cuts(plan))


def original(plan,seconds):
    tick=seconds*FPS
    for a,b in plan.get("frame_cuts",[]):
        if tick+1e-7>=a:
            tick+=b-a
    return tick


def trim_audio(plan,path):
    import wave
    import numpy as np
    from short_timeline import RATE
    cuts=all_cuts(plan)
    if not cuts:
        return
    with wave.open(str(path),"rb") as src:
        channels=src.getnchannels()
        data=np.frombuffer(src.readframes(src.getnframes()),"<i2").reshape(-1,channels)
    with wave.open(str(path),"wb") as out:
        out.setparams((channels,2,RATE,0,"NONE",""))
        for chunk in kept_samples(plan,data):
            out.writeframesraw(chunk)


def kept_samples(plan,data):
    """Short fades at speech joins, before adding any continuous audio lanes."""
    import numpy as np
    from short_timeline import STEP
    first=0
    for a,b in all_cuts(plan)+[[plan["frames"],plan["frames"]]]:
        chunk=data[first:round(a*STEP)].copy()
        n=min(120,len(chunk)//2)
        if n:
            ramp=np.linspace(0,1,n)[:,None]
            chunk[:n]=chunk[:n]*ramp
            chunk[-n:]=chunk[-n:]*ramp[::-1]
        if len(chunk):
            yield chunk
        first=round(b*STEP)


def presentation_frame(plan,tick):
    """First visible output frame at a 30-unit timeline boundary after all cuts."""
    import math
    rate=Fraction(plan["render_rate"])
    return max(0,min(plan["render_frames"],math.ceil(shifted(plan,tick)*float(rate)/FPS-1e-6)))


def caption_ranges(plan):
    """Allocate an ordered nonempty output range for every surviving cue."""
    lines=plan.get("captions",[])
    count=plan["render_frames"]
    if len(lines)>count:
        raise SystemExit("More captions than output frames. Raise FPS or combine short captions.")
    result=[]
    previous=0
    for i,line in enumerate(lines):
        a=presentation_frame(plan,line["frame"])
        b=presentation_frame(plan,line["end"]+(0 if line.get("exact") else 6))
        # Reserve a frame for every later cue even for a dense run at the end.
        first=min(max(a,previous),count-len(lines)+i)
        if result:
            result[-1]=(result[-1][0],min(result[-1][1],first))
        result.append((first,min(count,max(first+1,b))))
        previous=first+1
    return result


def schedule(plan):
    """Map kept source intervals to output without accumulating rounding error at cuts."""
    rate = Fraction(plan["render_rate"])
    count = plan["render_frames"]
    base = plan["spans"][0][0]
    excluded=excluded_frames(plan)
    offset = previous = 0
    for a,b in plan["spans"]:
        end = round((offset+b-a)*rate/FPS)
        first = round((a-base)*rate/FPS)
        for k in range(previous,end):
            if k in excluded:
                continue
            tick = min(b-a-1e-6,max(0,k*FPS/float(rate)-offset))
            yield first+k-previous, round(offset+tick,8), round(a+tick,8), k==previous or k-1 in excluded
        offset += b-a
        previous = end
    if previous-len(excluded) != count:
        raise SystemExit("Frame schedule does not match the timeline.")
