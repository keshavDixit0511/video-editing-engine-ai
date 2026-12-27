"""Render shaped, animated type with FFmpeg/libass. No cloud fonts or scripts."""
import re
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
    return s.replace("\\", " ").replace("{", "(").replace("}", ")").replace("\n"," ")


def clock(frame, srt=False):
    scale = 1000 if srt else 100
    secs, sub = divmod(round(frame*scale/FPS),scale)
    if srt:
        return f"{secs//3600:02}:{secs//60%60:02}:{secs%60:02},{sub:03}"
    return f"{secs//3600}:{secs//60%60:02}:{secs%60:02}.{sub:02}"


def event(start, end, tags, text):
    return f"Dialogue: 0,{clock(start)},{clock(end)},Main,,0,0,0,,{{{tags}}}{text}\n"


def captions(work, groups, profile, duration,lines_plan=None):
    font = profile["font"]
    y = int(1920*profile["caption_y"])
    color = "".join(f"{x:02X}" for x in reversed(profile["accent"]))
    lines = [HEADER.format(height=1920,font=profile.get("typeface","Segoe UI Black"),size=font,outline=6,shadow=4)]
    subs = []
    for i, group in enumerate(groups):
        setting=lines_plan[i] if lines_plan else {}
        y=int(1920*setting.get("y",profile["caption_y"]))
        start = group[0]["start"]
        end = min(duration, group[-1]["end"]+6, groups[i+1][0]["start"] if i+1<len(groups) else duration)
        phrase = "".join(w["word"] for w in group).strip()
        subs.append(f"{i+1}\n{clock(start,True)} --> {clock(end,True)}\n{phrase}\n\n")
        # Keep line breaks stable while the active word changes color.
        size = min(font+8*setting.get("emphasis",False),int(1440/max(len(phrase),1)))
        for j,w in enumerate(group):
            t = w["start"]
            stop = group[j+1]["start"] if j+1<len(group) else end
            text = ""
            for k,word in enumerate(group):
                raw = safe(word["word"]).strip()
                if k:
                    text += " "
                text += (r"{\1c&H"+color+"&}"+raw+r"{\1c&HFFFFFF&}") if k==j else raw
            tags = rf"\pos(516,{y})\fs{size}"
            if j==0 and stop-t > 3:
                tags += r"\fscx92\fscy92\t(0,96,\fscx100\fscy100)"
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
    if selected is not None:
        titles=[(item["frame"],item["word"]) for item in selected]
    if not titles:
        return []
    ass = HEADER.format(height=400,font="Impact",size=240,outline=0,shadow=0)
    for i,(_,word) in enumerate(titles):
        size = min(295, int(1710/max(len(word),1)))
        if any("DEVANAGARI" in unicodedata.name(c,"") for c in word):
            size = min(size,200)
        ass += event(i*FPS,(i+1)*FPS,rf"\an5\pos(540,200)\q2\fs{size}",safe(word))
    (work/"titles.ass").write_text(ass,encoding="utf-8-sig")
    data = subprocess.check_output(["ffmpeg","-v","error","-f","lavfi","-i",
        "color=black:s=1080x400:r=1","-vf","ass=titles.ass","-frames:v",str(len(titles)),
        "-pix_fmt","gray","-f","rawvideo","pipe:1"],cwd=work)
    result = []
    for (t,word),image in zip(titles,np.frombuffer(data,np.uint8).reshape(-1,400,1080)):
        ys,xs = np.where(image>20)
        if len(ys):
            result.append((t,word,image[ys.min():ys.max()+1,xs.min():xs.max()+1].copy()))
    return result
