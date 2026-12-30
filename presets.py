"""Procedural template catalog. Every choice writes ordinary editable plan data."""
from functools import lru_cache
from itertools import product
from pathlib import Path

import accents
import creative
import motion
import render_clock
import tracks

PALETTES={"Lagoon":(87,239,203),"Apricot":(255,179,92),"Ice":(132,207,255),"Blush":(255,146,163),
          "Lemon":(250,230,94),"Lilac":(195,167,255),"Cloud":(234,246,255),"Fern":(176,234,125),
          "Clay":(255,152,110),"Orchid":(247,156,253)}
CARDS=("Rail","Ticket","Outline","Pill","Banner","Notch","Ribbon","Index","Stripe","Glass","Newsroom","Showcase","Chapter","Versus")
CURVES={"Push":[0,1],"Pull":[1,0],"Breath":[0,1,0],"Beat":[0,1,.45],"Settle":[1,.2,0],
        "Double":[0,1,.35,1,0],"Hold":[0,1,1,0]}
CATEGORIES={
    "Captions":list(product((*creative.MOTIONS,"pulse","settle"),PALETTES)),
    "Transition":list(product((*motion.REVEALS,*motion.DIRECTIONS,*motion.EFFECTS[:7]),("Quick","Medium","Long"))),
    "Graphic":list(product(accents.SHAPES,tuple(accents.COLORS)[1:],accents.ENTRIES[:3])),
    "Lower third":list(product(CARDS,tuple(PALETTES)[:5])),
    "Hook":list(product(CARDS,tuple(PALETTES)[5:])),
    "End card":list(product(CARDS[:8],tuple(PALETTES)[:5])),
    "Statistic":list(product(CARDS,tuple(PALETTES)[::2])),
    "Split screen":list(product(("Top","Bottom","Left","Right","Inset left","Inset right"),(25,33,40,50,60))),
    "Color":list(product(creative.GRADES,(50,80,110,140))),
    "Camera":list(product(CURVES,(4,7,10,13,16))),
}
TEXT=("Hook","Lower third","End card","Statistic")


def suggest(data):
    plan,style=data["timeline"],data["style"]
    pace=style.get("shot",3)
    scores={"Camera":2+(not plan.get("events"))*2,"Captions":3 if plan["captions"] else -1,
            "Transition":2+2*(pace<2)-len(plan["events"])*.25,
            "Color":2+int(bool(style.get("color_reference"))),"Graphic":2+int(not plan["callouts"])}
    kind=max(scores,key=scores.get)
    return kind,f"Suggested from {pace:.1f}s shot pacing, {len(plan['captions'])} caption groups and {len(plan['events'])} transitions."


def apply(data,kind,choice,seconds,label="",media=()):
    plan,style=data["timeline"],data["style"]
    tick=render_clock.original(plan,seconds)
    if tick>=plan["frames"] and kind not in ("Color","Captions","End card"):
        raise ValueError("Move the playhead inside the reel.")
    first,second,*rest=choice
    if kind=="Captions":
        style.update(caption_motion=first,accent=list(PALETTES[second]))
    elif kind=="Color":
        style.update(grade_name=first,grade_amount=second/100)
        plan.setdefault("grade",{})
        if plan["grade"] is None:
            plan["grade"]={}
    elif kind=="Transition":
        plan["events"]=[e for e in plan["events"] if abs(e["frame"]-tick)>.25]
        plan["events"].append(dict(frame=tick,kind=first,duration={"Quick":4,"Medium":8,"Long":15}[second],reason="manual"))
        plan["events"].sort(key=lambda e:e["frame"])
    elif kind=="Graphic":
        plan["callouts"].append(dict(frame=tick,end=min(plan["frames"],tick+29),shape=first,color=second,
                                     entry=rest[0],slot="Low"))
    elif kind=="Camera":
        length=min(60,plan["frames"]-tick-.001)
        if length<3:
            raise ValueError("Move the playhead earlier.")
        keys=[k for k in plan.get("zoom_keys",[]) if not tick<=k[0]<=tick+length]
        curve=CURVES[first]
        if tick>0 and not any(k[0]<tick for k in keys):
            keys.append([0,0])
        plan.pop("template_zoom",None)
        plan["zoom_keys"]=sorted(keys+[[tick+length*j/(len(curve)-1),z*second/100] for j,z in enumerate(curve)])
    elif kind=="Split screen":
        if len(media)!=2:
            raise ValueError("Choose two videos or images.")
        a=second
        if first.startswith("Inset"):
            # The central talking-head exclusion zone ends at y=1040 on a 1920 canvas.
            rects=[(0,0,100,100),(7 if first=="Inset left" else 86-a,56,a,min(a,37))]
        elif first in ("Top","Bottom"):
            y=0 if first=="Top" else 100-a
            rects=[(0,y,100,a),(0,a if not y else 0,100,100-a)]
        else:
            x=0 if first=="Left" else 100-a
            rects=[(x,0,a,100),(a if not x else 0,0,100-a,100)]
        lanes=[]
        for path,(x,y,w,h) in zip(media,rects):
            clip=dict(path=str(Path(path).resolve()),offset=0,start=seconds,length=min(3,data["output_seconds"]-seconds),
                      x=x,y=y,width=w,height=h,level=100,protect=bool(lanes and first.startswith("Inset")),
                      auto_place=bool(lanes and first.startswith("Inset")))
            lanes.append(dict(kind="Video",clips=[clip]))
        tracks.validate(lanes)
        plan.setdefault("tracks",[]).extend(lanes)
    else:
        if not label.strip() or len(label)>44:
            raise ValueError("Enter 1 to 44 characters.")
        label=label.strip()
        if kind=="Statistic" and not (label.removesuffix("%").isdecimal() and 0<=int(label.removesuffix("%"))<=100):
            raise ValueError("Enter a percentage from 0 to 100.")
        if kind=="End card":
            tick=render_clock.original(plan,max(0,data["output_seconds"]-2))
        if kind=="Hook":
            tick=0
        plan["callouts"].append(dict(frame=tick,end=min(plan["frames"],tick+60),card=first,palette=second,
                                     category=kind,label=label.strip()))


@lru_cache(maxsize=12)
def card_image(kind,design,palette,label,width):
    """Rasterize original vector elements directly at output resolution."""
    from PIL import Image, ImageDraw, ImageFont
    import numpy as np
    scale=width/1080
    w,h=round(794*scale),round(174*scale)
    image=Image.new("RGBA",(w,h))
    d=ImageDraw.Draw(image)
    accent=PALETTES[palette]
    dark=(15,22,35,235)
    light=(248,249,254)
    r=round(scale*{"Pill":84,"Ticket":24,"Glass":38}.get(design,6))
    ink=dark if design in ("Banner","Ticket","Notch") else light
    def box(x,y,a,b):
        return tuple(round(n*scale) for n in (x,y,a,b))
    d.rounded_rectangle((0,0,w-1,h-1),radius=r,fill=accent if ink==dark else dark,
                        outline=accent if design=="Outline" else None,width=round(5*scale))
    if design=="Ticket":
        for x in (0,794):
            d.ellipse(box(x-22,65,x+22,109),fill=(0,0,0,0))
    if design=="Notch":
        d.polygon([box(0,0,0,0)[:2],box(45,0,0,0)[:2],box(0,45,0,0)[:2]],fill=(0,0,0,0))
    if design in ("Rail","Stripe","Ribbon"):
        coords={"Rail":(0,0,12,173),"Stripe":(0,0,793,10),"Ribbon":(36,155,758,163)}
        d.rectangle(box(*coords[design]),fill=accent)
    if design=="Index":
        for j in range(3):
            d.ellipse(box(14,60+j*22,26,72+j*22),fill=accent)
    if design=="Glass":
        d.line(box(46,8,748,8),fill=(255,255,255,110),width=round(3*scale))
    if design=="Newsroom":
        d.rectangle(box(1,1,792,172),fill=light)
        d.rectangle(box(1,1,792,12),fill=accent)
        d.line(box(18,154,776,154),fill=dark,width=max(1,round(3*scale)))
        ink=dark
    elif design=="Showcase":
        for k in range(1,25):
            d.line(box(794-8*k,0,794,8*k),fill=(*accent,95),width=max(1,round(3*scale)))
        d.rounded_rectangle(box(9,9,784,164),radius=round(10*scale),outline=accent,width=max(1,round(2*scale)))
    elif design=="Chapter":
        for x in (10,767):
            d.rectangle(box(x,10,x+16,164),fill=accent)
            for y in range(17,156,20):
                d.rectangle(box(x+4,y,x+12,y+8),fill=dark)
    elif design=="Versus":
        d.polygon([(0,h),(0,0),(round(w*.52),0),(round(w*.46),h)],fill=(38,52,74,255))
        d.line(box(370,170,416,4),fill=(*accent,150),width=max(2,round(3*scale)))
    if kind=="Statistic":
        label=label.rstrip("%")+"%"
    lines=label.split("|",1)
    if len(lines)==1 and len(label)>21 and " " in label:
        mid=min((i for i,c in enumerate(label) if c==" "),key=lambda i:abs(i-len(label)/2))
        lines=[label[:mid],label[mid+1:]]
    hindi=any("\u0900"<=c<="\u097f" for c in label)
    filename=creative.FONT_DIR/("Nirmala.ttc" if hindi else "segoeuib.ttf")
    if not filename.exists():
        filename=creative.FONT_DIR/("NirmalaB.ttf" if hindi else "arialbd.ttf")
    for i,line in enumerate(lines):
        fs=round(scale*((54 if i==0 else 39) if len(lines)>1 else 76))
        font=ImageFont.truetype(str(filename),fs)
        size=font.getlength(line)
        if size>710*scale:
            font=font.font_variant(size=max(1,int(fs*710*scale/size)))
        left=kind=="Lower third"
        y=(54+i*64 if len(lines)>1 else 79 if kind=="Statistic" else 84)
        d.text(((38 if left else 397)*scale,y*scale),line,font=font,anchor="lm" if left else "mm",
               fill=accent if i and ink!=dark else ink)
    return np.array(image)[:,:,[2,1,0,3]].copy()


def paint(frame,call,t,free):
    import cv2
    import numpy as np
    kind=call["category"]
    age=t-call["frame"]
    u=min(1,(age+1)/8,(call["end"]-t)/6)
    if u<=0:
        return
    positions={"Hook":(250,1070,1280),"Lower third":(1270,1070,250),
               "End card":(1080,1280,250),"Statistic":(1080,250,1280)}
    for top in positions[kind]:
        bounds=(90,top,884,top+174)
        if not free(bounds):
            continue
        label=call["label"]
        if kind=="Statistic" and call["card"] in ("Chapter","Showcase"):
            label=str(round(int(label.rstrip("%"))*min(1,age/max(1,min(18,call["end"]-call["frame"]-5)))))
        tile=card_image(kind,call["card"],call["palette"],label,frame.shape[1])
        h,w=tile.shape[:2]
        x,y=round(frame.shape[1]*90/1080),round(top*frame.shape[1]/1080)
        dest=frame[y:y+h,x:x+w]
        alpha=tile[:,:,3].astype(np.float32)*(u/255)
        cv2.blendLinear(tile[:,:,:3],dest,alpha,1-alpha,dst=dest)
        if kind=="Statistic":
            fraction=int(call["label"].rstrip("%"))/100*min(1,age/max(1,min(18,call["end"]-call["frame"]-5)))
            color=tuple(reversed(PALETTES[call["palette"]]))
            if call["card"]=="Versus":
                cv2.line(dest,(w//14,int(.83*h)),(w*13//14,int(.83*h)),(95,95,95),max(2,h//24),cv2.LINE_AA)
            if call["card"]=="Chapter":
                for j in range(10):
                    x=round(w*(1/14+j*6/70))
                    fill=max(0,min(1,10*fraction-j))
                    if fill:
                        cv2.rectangle(dest,(x,int(.81*h)),(x+round(w*.078*fill),int(.88*h)),color,-1)
                return bounds
            if fraction:
                cv2.line(dest,(w//14,int(.83*h)),(int(w*(1/14+fraction*6/7)),int(.83*h)),color,max(2,h//24),cv2.LINE_AA)
        return bounds


def picker(ui,item=None):
    import tkinter as tk
    from tkinter import ttk,messagebox,filedialog
    import render_clock
    from PIL import Image,ImageTk
    pop=tk.Toplevel(ui.win,bg="#181e29")
    pop.title("Template library")
    pop.transient(ui.win)
    pop.grab_set()
    suggested,why=suggest(ui.data)
    ui.label(pop,"Template library",16,"white",True).pack(pady=12)
    ui.label(pop,why,9,"#9de4cb").pack(padx=16)
    category=ttk.Combobox(pop,values=TEXT if item else list(CATEGORIES),width=42,state="readonly")
    category.set(item["category"] if item else suggested)
    category.pack(pady=6)
    style=ttk.Combobox(pop,width=42,state="readonly")
    style.pack()
    label=tk.StringVar(value=item["label"] if item else "")
    entry=tk.Entry(pop,textvariable=label,width=44)
    entry.pack(pady=10)
    preview=tk.Label(pop,bg="#131720",fg="white",wraplength=364,padx=10,pady=10)
    preview.pack(padx=18,pady=10)
    def refresh(*args):
        kind=category.get()
        if kind in TEXT:
            entry.configure(state="normal")
            value=label.get().strip()[:44] or ("75" if kind=="Statistic" else "Your text")
            design,palette=CATEGORIES[kind][style.current()]
            pic=card_image(kind,design,palette,value,540)
            preview.img=ImageTk.PhotoImage(Image.fromarray(pic[:,:,[2,1,0,3]]))
            preview.configure(image=preview.img,text="")
        else:
            entry.configure(state="disabled")
            preview.configure(image="",text={"Captions":"Apply motion and highlight color across all captions.",
                "Color":"Apply to the main recording. Choose a grade and strength.",
                "Split screen":"Choose two media files. Edit their timing in Tracks.",
                "Camera":"Create a two-second zoom curve at the playhead."}.get(kind,"Place at the playhead. Preview to see it in motion."))
    def change(event=None):
        rows=CATEGORIES[category.get()]
        style.configure(values=["  /  ".join(map(str,row)) for row in rows])
        style.current(rows.index((item["card"],item["palette"])) if item and category.get()==item["category"] else 0)
        refresh()
    def save():
        kind=category.get()
        media=()
        if kind=="Split screen":
            media=filedialog.askopenfilenames(parent=pop,title="Choose two images or video clips")
            if not media:
                return
        try:
            if item:
                at=render_clock.shifted(ui.data["timeline"],item["frame"])/30
            else:
                at=ui.editor.position
            apply(ui.data,kind,CATEGORIES[kind][style.current()],at,label.get(),media)
        except ValueError as err:
            messagebox.showerror("Template",str(err),parent=pop)
            return
        if item:
            ui.data["timeline"]["callouts"].remove(item)
        pop.destroy()
        ui.edited(kind+" template applied.")
    category.bind("<<ComboboxSelected>>",change)
    style.bind("<<ComboboxSelected>>",refresh)
    label.trace_add("write",refresh)
    change()
    ui.button(pop,"Apply template",save,True).pack(pady=12)


def polish(plan,style,observations):
    """Score literal cues and motion opportunities without inventing copy or numbers."""
    import re
    from render_clock import shifted
    events=plan["events"]
    rhythm=style.get("rhythm") or [1]
    interval=max(27,round(style["shot"]*30))
    busy=[(s["frame"]-7,s["end"]+7) for s in plan["cutaways"]]
    busy.extend((c["frame"]-5,c["frame"]+32) for c in plan["callouts"])
    busy.extend((h["frame"]-4,h["frame"]+42) for h in plan["titles"])
    candidates=[]
    for line in plan["captions"]:
        t=line["frame"]
        if any(a<=t<b for a,b in busy) or t<20 or plan["frames"]-t<18:
            continue
        sample=min(observations,key=lambda s:abs(s["t"]*30-line.get("source_frame",t)),default={})
        beat=min(plan.get("music_beats",[]),key=lambda x:abs(x-t),default=None)
        onbeat=beat is not None and abs(beat-t)<=4
        strength=(1.4*line.get("emphasis",False)+.9*onbeat+.7*sample.get("quality",0)
                  -.9*sample.get("turn",False)+.6*bool(re.search(r"[!?]$",line["text"])))
        if strength>=1.2:
            candidates.append((strength,beat if onbeat else t,onbeat))
    count=0
    for _score,t,beat in sorted(candidates,reverse=True):
        local=next((row["shot"]*30 for row in style.get("sections",[]) if row["frame"]<=t<row["end"]),interval)
        spacing=max(26,local*rhythm[count%len(rhythm)]*.85)
        if any(abs(ev["frame"]-t)<spacing for ev in events):
            continue
        if any(a<=t<b for a,b in busy):
            continue
        events.append(dict(frame=t,kind="push",reason="beat and phrase" if beat else "clear emphasis"))
        count+=1
    events.sort(key=lambda e:e["frame"])
    recent=[]
    for event in events:
        if event.get("reason") in ("manual","saved reference") or event["kind"] in ("match","none"):
            continue
        recent=[r for r in recent if event["frame"]-r[0]<90]
        if len(recent)>=3 or sum(k==event["kind"] for _,k in recent)>=2:
            event.update(kind="match",reason="reduce repeated motion")
        else:
            recent.append((event["frame"],event["kind"]))
    accents_added=0
    for cue in plan["callouts"]:
        if cue.get("percent") is None:
            continue
        t=cue["frame"]
        if any(t<s["end"] and s["frame"]<t+36 for s in plan["cutaways"]):
            continue
        palette=min(tuple(PALETTES)[::2],key=lambda p:sum((a-b)**2 for a,b in zip(PALETTES[p],style["accent"])))
        cue.update(category="Statistic",card="Rail" if style.get("look")=="clean" else "Outline",
                   palette=palette,label=str(cue["percent"]),end=min(t+38,plan["frames"]),linked=True)
        accents_added+=1
    if observations:
        light=sum(s.get("light",128) for s in observations)/len(observations)
        if light>175 and style.get("look") not in ("impact","editorial"):
            style["strong_outline"]=True
    duration=shifted(plan,plan["frames"])/30
    return f"Rule-based polish added {count} camera accents and styled {accents_added} literal percentages in {duration:.1f}s."
