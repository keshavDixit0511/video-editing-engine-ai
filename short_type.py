"""Render shaped, animated type with FFmpeg/libass. No cloud fonts or scripts."""
from functools import lru_cache
import re
from PIL import ImageFont
import subprocess
import unicodedata

import numpy as np

from short_timeline import FPS

HEADER = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: {height}
ScaledBorderAndShadow: yes
WrapStyle: 0
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Main,{font},{size},&H00FFFFFF,&H00FFFFFF,&H00100B0B,&H80000000,-1,0,0,0,100,100,0,0,1,{outline},{shadow},5,32,32,0,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def safe(s):
    return s.replace("\\", " ").replace("{", "(").replace("}", ")").replace("\n"," ").replace("\r"," ")


def clock(frame, srt=False):
    scale = 1000 if srt else 100
    secs, sub = divmod(round(frame*scale/FPS),scale)
    if srt:
        return f"{secs//3600:02}:{secs//60%60:02}:{secs%60:02},{sub:03}"
    return f"{secs//3600}:{secs//60%60:02}:{secs%60:02}.{sub:02}"


def event(start, end, tags, text):
    return f"Dialogue: 0,{clock(start)},{clock(end)},Main,,0,0,0,,{{{tags}}}{text}\n"


@lru_cache(maxsize=12)
def metrics(font):
    name={"Segoe UI Black":"seguibl.ttf","Segoe UI":"segoeuib.ttf","Impact":"impact.ttf",
          "Arial":"arialbd.ttf","Arial Black":"ariblk.ttf","Nirmala UI":"NirmalaB.ttf",
          "Georgia":"georgiaz.ttf"}.get(font,"segoeuib.ttf")
    try:
        return ImageFont.truetype(name,160)
    except OSError:
        return None


def width(text,font):
    # libass defines size as ascent + descent, unlike Pillow's em square.
    face=metrics(font)
    if not face:
        return len(text)*.64
    return face.getlength(text)/sum(face.getmetrics())


def layout(parts,font,size):
    def measure(items):
        return width(" ".join(items),font)
    split=None
    longest=measure(parts)
    if longest*size>806 and len(parts)>1:
        longest,split=min((max(measure(parts[:j]),measure(parts[j:])),j) for j in range(1,len(parts)))
    size=min(size,int(806/max(.01,longest)))
    if size<32:
        raise SystemExit("A caption is too long for two lines. Shorten it or split the phrase.")
    return size,split,round(longest*size)


def timed_words(group):
    """Preserve speech boundaries. Only interpolate within a corrected multi-word token."""
    result=[]
    for token in group:
        parts=token["word"].split()
        start,end=token["start"],token["end"]
        if len(parts)<2 or len(parts)>end-start:
            result.append(token)
            continue
        weight=sum(map(len,parts))
        used=0
        a=start
        for j,part in enumerate(parts):
            used+=len(part)
            b=max(a+1,min(end-len(parts)+j+1,start+round((end-start)*used/weight)))
            result.append(dict(word=" "+part,start=a,end=b))
            a=b
    return result


def plate(start,end,x,y,w,h,color,alpha="00",motion=""):
    tags=rf"\an7\pos({x},{y})\bord0\shad0\1c&H{color}&\1a&H{alpha}&{motion}\p1"
    return event(start,end,tags,f"m 0 0 l {w} 0 {w} {h} 0 {h}")


def nameplate(item,color):
    a,b=item["frame"],item["end"]
    name,role=safe(item["name"]),safe(item["role"])
    size=min(74, int(726/max(.01,width(name,"Segoe UI"))))
    sub=min(45, int(726/max(.01,width(role,"Segoe UI"))))
    w=round(max(size*width(name,"Segoe UI"),sub*width(role,"Segoe UI")))+84
    y,h=(914,164) if role else (945,108)
    reveal=r"\fad(65,150)\fscx12\t(0,255,0.5,\fscx100)"
    lines=[plate(a,b,82,y,w,h,"211913","16",reveal),
           plate(a,b,82,y,9,h,color,"00",r"\fad(60,120)")]
    for label,fs,cy,ink in [(name,size,y+53,"FFFFFF"),(role,sub,y+115,color)]:
        if label:
            tags=rf"\an4\move(105,{cy},122,{cy},0,165)\fnSegoe UI\fs{fs}\shad0\bord0\1c&H{ink}&\fad(95,135)"
            lines.append(event(a+3,b,tags,label))
    return lines


def captions(work,groups,profile,duration,lines_plan=None,speaker=None):
    font=profile.get("typeface","Segoe UI Black")
    look=profile.get("look","clean")
    # Lift low-luminance colors against the dark plate, retaining the reference hue.
    rgb=profile["accent"]
    lift=max(0,152-sum(a*b for a,b in zip(rgb,(.2126,.7152,.0722))))
    color="".join(f"{min(255,round(x+lift)):02X}" for x in reversed(rgb))
    border=0 if look=="editorial" else 5
    lines=[HEADER.format(height=1920,font=font,size=profile["font"],outline=border,shadow=3 if border else 0)]
    if speaker:
        lines.extend(nameplate(speaker,color))
    subs=[]
    for i,raw_group in enumerate(groups):
        group=timed_words(raw_group)
        setting=lines_plan[i] if lines_plan else {}
        start=group[0]["start"]
        end=min(duration,group[-1]["end"]+6,groups[i+1][0]["start"] if i+1<len(groups) else duration)
        phrase=" ".join(w["word"].strip() for w in group)
        subs.append(f"{i+1}\n{clock(start,True)} --> {clock(end,True)}\n{phrase}\n\n")
        parts=[safe(w["word"].strip()) for w in group]
        if look=="impact":
            parts=[s.upper() for s in parts]
        size,split,w=layout(parts,font,profile["font"]+8*setting.get("emphasis",False))
        h=size*(2 if split else 1)
        y=min(1520-h//2,max(278+h//2,round(1920*setting.get("render_y",setting.get("y",profile["caption_y"])))))
        x=510
        if look=="editorial":
            lines.append(plate(start,end,x-w//2-31,y-h//2-5,w+62,h+14,"211711","10"))
            lines.append(plate(start,end,x-w//2-31,y-h//2-5,6,h+14,color,"00",r"\fscy20\t(0,120,\fscy100)"))
        elif look=="impact":
            lines.append(plate(start,end,x-w//2,y+h//2+7,w,8,color,"00",r"\fscx12\t(0,160,0.55,\fscx100)"))
        for j,word in enumerate(group):
            t=word["start"]
            stop=group[j+1]["start"] if j+1<len(group) else end
            text=""
            for k,part in enumerate(parts):
                if k:
                    text+=r"\N" if k==split else " "
                text+=(r"{\1c&H"+color+"&}"+part+r"{\1c&HFFFFFF&}") if k==j else part
            tags=rf"\pos({x},{y})\q2\fs{size}"
            if j==0 and look=="impact" and stop-t>=4:
                tags+=r"\fscx94\fscy94\t(0,98,\fscx100\fscy100)"
            lines.append(event(t,stop,tags,text))
    (work/"words.ass").write_text("".join(lines),encoding="utf-8-sig")
    (work/"short.srt").write_text("".join(subs),encoding="utf-8")


def title_masks(work, groups, profile,selected=None):
    """Rasterize only one matte per title. Reuse it for every animation frame."""
    titles = []
    skip = {"with","that","your","this","have","from","will","just","they","what","there","about","into","then"}
    for i,g in enumerate(groups):
        t = g[0]["start"]
        if titles and t-titles[-1][0] < profile["title_interval"]*FPS:
            continue
        tokens = [re.sub(r"[\W_]+$","",w["word"].strip()) for w in g]
        options = [x for x in tokens if 3<=len(x)<=14 and x.lower() not in skip]
        if not options:
            continue
        word = max(options,key=len).upper()
        titles.append((t,word))
    ends={}
    if selected is not None:
        ends={item["frame"]:item.get("end",item["frame"]+40) for item in selected}
        titles=[(item["frame"],item["word"]) for item in selected if ends[item["frame"]]>item["frame"]]
    if not titles:
        return []
    face={"editorial":"Georgia","clean":"Segoe UI"}.get(profile.get("look"),"Impact")
    ass = HEADER.format(height=400,font=face,size=240,outline=0,shadow=0)
    for i,(_,word) in enumerate(titles):
        if face=="Georgia" and word.isupper() and len(word)>3:
            word=word.capitalize()
        size = min(325,int(960/max(.01,width(word,face))))
        italic=r"\i1" if face=="Georgia" else ""
        if any("DEVANAGARI" in unicodedata.name(c,"") for c in word):
            size = min(size,200)
        ass += event(i*FPS,(i+1)*FPS,rf"\an5\pos(540,200)\q2\fs{size}{italic}",safe(word))
    (work/"titles.ass").write_text(ass,encoding="utf-8-sig")
    data = subprocess.check_output(["ffmpeg","-v","error","-f","lavfi","-i",
        "color=black:s=1080x400:r=1","-vf","ass=titles.ass","-frames:v",str(len(titles)),
        "-pix_fmt","gray","-f","rawvideo","pipe:1"],cwd=work)
    result = []
    for (t,word),image in zip(titles,np.frombuffer(data,np.uint8).reshape(-1,400,1080)):
        ys,xs = np.where(image>20)
        if len(ys):
            result.append((t,word,image[ys.min():ys.max()+1,xs.min():xs.max()+1].copy(),ends.get(t,t+40)))
    return result
