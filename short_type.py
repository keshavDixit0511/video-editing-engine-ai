"""Render shaped, animated type with FFmpeg/libass. No cloud fonts or scripts."""
from functools import lru_cache
from PIL import ImageFont
import subprocess
import unicodedata

import numpy as np

from short_timeline import FPS
from render_clock import shifted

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


def srt_cue(index, start, end, text):
    def timestamp(seconds):
        secs, ms = divmod(round(seconds*1000), 1000)
        return f"{secs//3600:02}:{secs//60%60:02}:{secs%60:02},{ms:03}"
    text = text.strip().replace("-->", "->")
    return f"{index}\n{timestamp(start)} --> {timestamp(end)}\n{text}\n\n"


def clock(frame):
    secs, sub = divmod(round(frame*100/FPS), 100)
    return f"{secs//3600}:{secs//60%60:02}:{secs%60:02}.{sub:02}"


def event(start, end, tags, text):
    return f"Dialogue: 0,{clock(start)},{clock(end)},Main,,0,0,0,,{{{tags}}}{text}\n"


@lru_cache(maxsize=12)
def metrics(font):
    from creative import FONT_DIR, FONT_FILES
    name=str(FONT_DIR/(FONT_FILES.get(font,"segoeuib")+".ttf"))
    try:
        if font=="Nirmala UI" and (FONT_DIR/"Nirmala.ttc").is_file():
            return ImageFont.truetype(str(FONT_DIR/"Nirmala.ttc"),160,index=1)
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
        choices=[]
        for j in range(1,len(parts)):
            left,right=measure(parts[:j]),measure(parts[j:])
            pair=parts[j-1][-1:].isdigit() and parts[j].lower().strip(".,!?।") in {"%","kg","km","fps","ms","seconds","लाख","करोड़","प्रतिशत"}
            dangling=parts[j-1].lower() in {"a","an","the","of","and","to","for","और","का","के"}
            # Prefer a balanced bilingual break and keep Hindi postpositions with their noun.
            link=parts[j].casefold() in {"mein","ki","ke","ka","se","par","\u0915\u093e","\u0915\u0940","\u0915\u0947","\u0938\u0947","\u092e\u0947\u0902"}
            cost=max(left,right)+.12*abs(left-right)+1.5*pair+.45*dangling+.65*link
            choices.append((cost,max(left,right),j))
        _,longest,split=min(choices)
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
    a,b=0,FPS
    name,role=safe(item["name"]),safe(item["role"])
    size=min(74, int(726/max(.01,width(name,"Segoe UI"))))
    sub=min(45, int(726/max(.01,width(role,"Segoe UI"))))
    w=round(max(size*width(name,"Segoe UI"),sub*width(role,"Segoe UI")))+84
    y,h=(128,164) if role else (156,108)
    lines=[plate(a,b,82,y,w,h,"211913","08"), plate(a,b,82,y,9,h,color)]
    for label,fs,cy,ink in [(name,size,y+53,"FFFFFF"),(role,sub,y+115,color)]:
        if label:
            tags=rf"\an4\pos(105,{cy})\fnSegoe UI\fs{fs}\shad0\bord0\1c&H{ink}&"
            lines.append(event(a,b,tags,label))
    return lines


def surviving_words(group,plan):
    return [w for w in timed_words(group)
            if shifted(plan,w["end"])-shifted(plan,w["start"])>1e-7]


def captions(work,groups,profile,duration,lines_plan=None,speaker=None,plan=None):
    font=profile.get("typeface","Segoe UI Black")
    look=profile.get("look","clean")
    # Lift low-luminance colors against the dark plate, retaining the reference hue.
    rgb=profile["accent"]
    lift=max(0,152-sum(a*b for a,b in zip(rgb,(.2126,.7152,.0722))))
    color="".join(f"{min(255,round(x+lift)):02X}" for x in reversed(rgb))
    border=0 if look=="editorial" else 7 if profile.get("strong_outline") else 5
    # Rasterize one transparent tile per distinct word highlight. The compositor
    # places these at the real output frame rate without ASS time quantization.
    tiles=[]
    lines=[HEADER.format(height=420,font=font,size=profile["font"],outline=border,shadow=3 if border else 0)]
    if speaker:
        lines.extend(nameplate(speaker,color))
        tiles.append(None)
    from render_clock import caption_ranges, presentation_frame
    from fractions import Fraction
    ranges=caption_ranges(plan) if plan and plan.get("render_frames") and lines_plan else []
    subs=[]
    for i,raw_group in enumerate(groups):
        group=surviving_words(raw_group,plan or {})
        if not group:
            continue
        setting=lines_plan[i] if lines_plan else {}
        start=group[0]["start"]
        end=min(duration,group[-1]["end"]+(0 if setting.get("exact") else 6),groups[i+1][0]["start"] if i+1<len(groups) else duration)
        phrase=" ".join(w["word"].strip() for w in group)
        begin,finish=shifted(plan or {},start),shifted(plan or {},end)
        if ranges and ranges[i]!=(presentation_frame(plan,start),presentation_frame(plan,end)):
            begin,finish=(frame*FPS/float(Fraction(plan["render_rate"])) for frame in ranges[i])
        if finish-begin>.03:
            subs.append(srt_cue(len(subs)+1, begin/FPS, finish/FPS, phrase))
        parts=[safe(w["word"].strip()) for w in group]
        if look=="impact":
            # Expanding an acronym inside mixed Devanagari text can change line breaks.
            parts=[s.upper() if s.isascii() else s for s in parts]
        face="Nirmala UI" if any("\u0900"<=c<="\u097f" for c in phrase) else font
        size,split,w=layout(parts,face,profile["font"]+8*setting.get("emphasis",False))
        h=size*(2 if split else 1)
        x,y=540,210
        target=setting.get("render_y",setting.get("y",profile["caption_y"]))
        for j,word in enumerate(group):
            t=word["start"]
            stop=group[j+1]["start"] if j+1<len(group) else end
            text=""
            for k,part in enumerate(parts):
                if k:
                    text+=r"\N" if k==split else " "
                text+=(r"{\1c&H"+color+"&}"+part+r"{\1c&HFFFFFF&}") if k==j else part
            a=len(tiles)*FPS
            b=a+FPS
            if look=="editorial":
                lines.append(plate(a,b,x-w//2-31,y-h//2-5,w+62,h+14,"211711","08"))
                lines.append(plate(a,b,x-w//2-31,y-h//2-5,6,h+14,color))
            elif look=="impact":
                lines.append(plate(a,b,x-w//2,y+h//2+7,w,8,color))
            tags=rf"\pos({x},{y})\q2\fn{face}\fs{size}"
            lines.append(event(a,b,tags,text))
            tiles.append((t,stop,target,i,start,end))
    (work/"words.ass").write_text("".join(lines),encoding="utf-8-sig")
    (work/"short.srt").write_text("".join(subs),encoding="utf-8")
    return tiles


def title_masks(work, profile, selected, canvas=1080):
    """Rasterize each visible planned title once for the entire animation."""
    titles = [item for item in selected if item["end"] > item["frame"]]
    if not titles:
        return []
    face={"editorial":"Georgia","clean":"Segoe UI"}.get(profile.get("look"),"Impact")
    ass = HEADER.format(height=400,font=face,size=240,outline=0,shadow=0)
    for i,item in enumerate(titles):
        word = item["word"]
        if face=="Georgia" and word.isupper() and len(word)>3:
            word=word.capitalize()
        size = min(325,int(960/max(.01,width(word,face))))
        italic=r"\i1" if face=="Georgia" else ""
        if any("DEVANAGARI" in unicodedata.name(c,"") for c in word):
            size = min(size,200)
        ass += event(i*FPS,(i+1)*FPS,rf"\an5\pos(540,200)\q2\fs{size}{italic}",safe(word))
    (work/"titles.ass").write_text(ass,encoding="utf-8-sig")
    w=max(1080,canvas)
    h=round(w*400/1080)
    data = subprocess.check_output(["ffmpeg","-v","error","-f","lavfi","-i",
        f"color=black:s={w}x{h}:r=1","-vf","ass=titles.ass","-frames:v",str(len(titles)),
        "-pix_fmt","gray","-f","rawvideo","pipe:1"],cwd=work)
    result = []
    for item,image in zip(titles,np.frombuffer(data,np.uint8).reshape(len(titles),h,w)):
        ys,xs = np.where(image>20)
        if len(ys):
            mask = image[ys.min():ys.max()+1,xs.min():xs.max()+1].copy()
            result.append((item["frame"],mask,item["end"]))
    return result
