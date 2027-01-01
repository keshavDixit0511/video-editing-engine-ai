"""Portable timeline geometry. No original dialogue, media locations or user labels."""
from copy import deepcopy
import json
from pathlib import Path

import render_clock as clock
import tracks

DESIGN=("typeface","font","accent","look","caption_motion","grade_name","grade_amount","strong_outline")


def capture(plan):
    total=clock.shifted(plan,plan["frames"])
    def at(frame):
        return min(1,max(0,clock.shifted(plan,frame)/total))
    def cues(name,fields):
        result=[]
        for item in plan.get(name,[]):
            start=at(item["frame"])
            if start>=1 or item.get("covered") or any(a<=item["frame"]<b for a,b in clock.all_cuts(plan)) and "end" not in item:
                continue
            row={k:item[k] for k in fields if k in item}
            row["at"]=start
            if "end" in item:
                row["until"]=at(item["end"])
                if row["until"]<=start:
                    continue
            result.append(row)
        return result
    zoom={at(t):z for t,z in plan.get("zoom_keys",[])}
    layout=dict(version=2,zoom_keys=sorted(zoom.items()),
                events=cues("events",("kind","duration","strength","curve")),
                captions=cues("captions",("y",)),
                callouts=cues("callouts",("category","palette","card","shape","color","slot","entry")),
                cutaways=cues("cutaways",("placement",)),tracks=[])
    for lane in plan.get("tracks",[]):
        clips=[]
        for clip in lane["clips"]:
            a=clip["start"]*30/total
            b=min(1,(clip["start"]+clip["length"])*30/total)
            if b<=a:
                continue
            row={k:clip[k] for k in (*tracks.FIELDS,"protect","blend","placement","fade","auto_place") if k in clip}
            row.update(at=a,until=b,keys=[[key[0]/clip["length"],*key[1:]] for key in clip.get("keys",[])])
            clips.append(row)
        layout["tracks"].append(dict(kind=lane["kind"],off=lane.get("off",False),lock=lane.get("lock",False),clips=clips))
    return layout


def adapt(plan,layout,graphics=True,explicit=False,mode="preserve"):
    import motion
    if not layout or layout.get("version")!=2:
        return 0
    seconds=clock.shifted(plan,plan["frames"])/30
    def tick(f):
        return min(plan["frames"]-1e-6,clock.original(plan,seconds*f))
    zoom=sorted({tick(t):z for t,z in layout["zoom_keys"] if 0<=t<=1 and 0<=z<=1}.items())
    if mode not in ("replace","merge","preserve"):
        raise ValueError("Unknown template mode.")
    existing=plan.get("zoom_keys",[])
    if explicit and mode=="replace":
        plan.pop("zoom_keys",None)
    elif explicit and mode=="merge":
        zoom=sorted(dict([*zoom,*existing]).items())
    elif explicit and existing and not plan.get("template_zoom"):
        zoom=[]
    elif explicit:
        plan.pop("zoom_keys",None)
    if zoom:
        plan["template_zoom"]=True
        plan["zoom_keys"]=[list(pair) for pair in zoom]
    if explicit:
        if mode!="merge":
            plan["events"]=[e for e in plan["events"] if mode=="preserve" and e.get("reason")=="manual"]
        else:
            plan["events"]=[e for e in plan["events"] if e.get("reason")!="saved reference"]
        plan["callouts"]=[item for item in plan.get("callouts",[]) if not item.get("from_template")]
        for lane in plan.get("tracks",[]):
            if lane.get("template_id"):
                lane["clips"]=[c for c in lane["clips"] if not c.get("from_template")]
        plan["tracks"]=[lane for lane in plan.get("tracks",[]) if lane["clips"] or not lane.get("template_id")]
    for row in layout["events"]:
        t=tick(row["at"])
        if row["kind"] not in motion.KINDS or any(abs(e["frame"]-t)<18 for e in plan["events"] if not explicit or e.get("reason")!="saved reference"):
            continue
        plan["events"].append(dict(frame=t,reason="saved reference",**{k:row[k] for k in ("kind","strength","duration","curve") if k in row}))
    plan["events"].sort(key=lambda e:e["frame"])
    if explicit and mode!="merge":
        for line in plan["captions"]:
            if mode=="preserve" and line.get("manual_position"):
                continue
            f=clock.shifted(plan,line["frame"])/(30*seconds)
            if layout["captions"]:
                ref=min(layout["captions"],key=lambda c:abs(f-c["at"]))
                line.update({k:ref[k] for k in ("y",) if k in ref})
    slots=[]
    if graphics:
        for row in layout["callouts"]:
            t=tick(row["at"])
            end=min(plan["frames"],clock.original(plan,seconds*row["until"])) if "until" in row else min(plan["frames"],t+29)
            if end<=t:
                continue
            if "shape" in row:
                plan["callouts"].append(dict(frame=t,end=end,from_template=True,**{k:row[k] for k in ("shape","entry","slot","color")}))
            elif "card" in row:
                slots.append(dict(frame=t,end=end,from_template=True,**{k:row[k] for k in ("category","palette","card")}))
    for index,lane in enumerate(layout["tracks"]):
        for row in lane["clips"]:
            length=seconds*(row["until"]-row["at"])
            clip={k:row[k] for k in (*tracks.FIELDS,"protect","blend","placement","fade","auto_place") if k in row}
            clip.update(start=seconds*row["at"],length=length,offset=0,keys=[[k[0]*length,*k[1:]] for k in row["keys"]])
            slots.append(dict(kind=lane["kind"],clip=clip,group=index,off=lane.get("off",False),lock=lane.get("lock",False)))
    for row in layout["cutaways"]:
        if "until" in row:
            slots.append(dict(kind="Video",clip=dict(start=seconds*row["at"],offset=0,placement=row.get("placement","auto"),
                         length=seconds*(row["until"]-row["at"]))))
    plan["template_slots"]=slots
    return len(slots)


def fill_media(plan,slot,name):
    lanes=plan.setdefault("tracks",[])
    index=slot.get("lane")
    if index is not None and index<len(lanes) and lanes[index].get("template_id")==slot.get("id") and slot.get("id"):
        lane=deepcopy(lanes[index])
    else:
        from uuid import uuid4
        index=len(lanes)
        lane=dict(kind=slot["kind"],clips=[],off=slot.get("off",False),lock=slot.get("lock",False),template_id=uuid4().hex)
    lane["clips"].append(dict(slot["clip"],path=name,from_template=True))
    tracks.validate([lane])
    lanes[index:index+1]=[lane]
    if "group" in slot:
        for pending in plan["template_slots"]:
            if pending.get("group")==slot["group"]:
                pending.update(lane=index,id=lane["template_id"])


def edit(ui):
    from tkinter import filedialog,messagebox,simpledialog
    data=deepcopy(ui.data)
    plan=data["timeline"]
    slots=plan.get("template_slots",[])
    if not slots or not messagebox.askyesno("Template","Fill remaining template slots? Choose No to open another design.",parent=ui.win):
        path=filedialog.askopenfilename(title="Choose a saved Studio style",initialdir=Path(__file__).parent/"style reference"/"Studio edits",
                                        filetypes=[("Studio styles","*.style.json")])
        if not path:
            return
        try:
            style=json.loads(Path(path).read_text("utf8"))["style"]
            if style.get("layout",{}).get("version")!=2:
                raise ValueError("Choose a style saved by Studio 2.")
            mode=ui.inputs["template-mode"].get() if "template-mode" in ui.inputs else "preserve"
            adapt(plan,style["layout"],explicit=True,mode=mode)
            slots=plan["template_slots"]
            if mode!="merge":
                data["style"].update({k:style[k] for k in DESIGN if k in style})
        except (KeyError,ValueError,TypeError,IndexError,OSError,AttributeError,ArithmeticError) as err:
            messagebox.showerror("Template",str(err),parent=ui.win)
            return
    for slot in list(slots):
        if "clip" in slot:
            clip=slot["clip"]
            name=filedialog.askopenfilename(title=f"{slot['kind']} at {clip['start']:.2f}s — cancel to leave open",parent=ui.win)
            if not name:
                break
            try:
                fill_media(plan,slot,name)
            except ValueError as err:
                messagebox.showerror("Replacement media",str(err),parent=ui.win)
                break
        else:
            label=simpledialog.askstring("Replace template text",slot["category"]+" — enter new text or cancel to leave open",parent=ui.win)
            if not label:
                break
            label=label.strip()
            if not 1<=len(label)<=44 or (slot["category"]=="Statistic" and not (label.removesuffix("%").isdecimal() and int(label.removesuffix("%"))<=100)):
                messagebox.showerror("Template","Use up to 44 characters or a percentage from 0 to 100.",parent=ui.win)
                break
            plan["callouts"].append(dict(slot,label=label))
        slots.remove(slot)
    ui.data=data
    ui.edited(f"Applied layout. {len(slots)} unfilled slots. Undo to restore.")
