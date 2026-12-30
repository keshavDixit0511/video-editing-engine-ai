"""Non-destructive timeline controls. Keep history compressed and scoped to a project."""
import json
import zlib
from tkinter import simpledialog
from fractions import Fraction
import render_clock as clock
import projects


def snapshot(data):
    return zlib.compress(json.dumps(data,ensure_ascii=False).encode(),1)


def edit_signature(data):
    """Ignore target pace and descriptive metadata when comparing rendered decisions."""
    import hashlib
    style=data["style"]
    design={k:style[k] for k in ("look","caption_motion","font","typeface","accent","strong_outline","grade_name") if k in style}
    plan=data["timeline"]
    timeline={k:v for k,v in plan.items() if k not in ("waveform","template_slots","events","rhythm_review")}
    timeline["events"]=[{k:v for k,v in e.items() if k!="reason"} for e in plan.get("events",[]) if isinstance(e,dict)]
    if any(e.get("kind")=="push" for e in timeline["events"]):
        design["punch"]=style.get("punch")
        design["motion"]=[s["punch"] for s in style.get("sections",[])]
    recipe=data.get("recipe",{})
    return hashlib.sha256(json.dumps([timeline,design,recipe.get("music")],sort_keys=True).encode()).hexdigest()


def preview_key(root,data,video,precise):
    """Reuse only the live, unchanged preview and its original media inputs."""
    from pathlib import Path
    try:
        import hashlib
        recipe=data["recipe"]
        paths=[Path(video),Path(recipe["take"]),root/"Brand assets"/"logo.png"]
        paths.extend(Path(a["path"]) for a in recipe.get("assets",[]))
        if recipe.get("music"):
            paths.append(Path(recipe["music"]))
        for shot in data["timeline"]["cutaways"]:
            paths.append(Path(recipe["broll"])/shot["asset"])
        if recipe.get("sfx"):
            paths.extend(sorted((root/"Sound effects").glob("*")))
        for lane in data["timeline"].get("tracks",[]):
            paths.extend(Path(c["path"]) for c in lane["clips"])
        def stamp(path):
            info=path.stat()
            return str(path),info.st_size,info.st_mtime_ns
        paths.extend(sorted(root.glob("*.py")))
        clean={k:v for k,v in data.items() if k not in ("checks","performance")}
        raw=json.dumps([precise,clean,[stamp(p) for p in paths if p.is_file()]],sort_keys=True).encode()
        return hashlib.sha256(raw).hexdigest()
    except (OSError,KeyError,TypeError):
        return None


def snap(plan,seconds):
    rate=float(Fraction(plan.get("full_rate","30")))
    end=clock.shifted(plan,plan["frames"])/30
    return min(max(0,end-1/rate),max(0,round(seconds*rate)/rate))


def cue(plan,seconds,length,text):
    rate=Fraction(plan.get("full_rate","30"))
    first=round(snap(plan,seconds)*rate)
    if not length>0:
        raise ValueError("Caption duration must be positive.")
    count=max(1,round(length*rate))
    def boundary(index):
        return round(clock.original(plan,float(index/rate)),8)
    a=boundary(first)
    b=min(plan["frames"],boundary(first+count))
    if b<=a or any(c["frame"]<b-1e-7 and c["end"]>a+1e-7 for c in plan["captions"]):
        raise ValueError("Choose an empty range on the caption track.")
    item=dict(frame=a,end=b,text=text,exact=True,y=.68,words=[dict(start=a,end=b,word=text)])
    plan["captions"].append(item)
    plan["captions"].sort(key=lambda c:c["frame"])
    return item


def disk_preview(root,key,entry=None):
    cache=root/".studio"/"preview-index.json"
    if not key:
        return
    try:
        records=json.loads(cache.read_text("utf8")) if cache.is_file() else {}
        if not isinstance(records,dict):
            return
        if entry:
            from studio_update import atomic
            report,movie,stamp=entry
            records[key]=[report.name,movie.name,stamp]
            atomic(cache,json.dumps(dict(list(records.items())[-12:])).encode())
        elif key in records:
            from pathlib import Path
            report,movie,stamp=records[key]
            if all(Path(n).name==n for n in (report,movie)) and report.endswith(".edit.json") and movie.endswith(".mp4"):
                return root/"export"/report,root/"export"/movie,stamp
    except (OSError,TypeError,ValueError):
        return


class Timeline:
    def __init__(self,ui,folder):
        self.ui=ui
        self.path=folder/".studio"/"autosave.edit.json"
        self.position=0
        self.zoom=1
        self.left=0
        self.drag=None
        self.reset()

    def snapshot(self):
        if not self.ui.data:
            return snapshot(None)
        return snapshot(dict(self.ui.data,_draft=dict(base=self.ui.settings,values=self.ui.current_settings())))

    def reset(self):
        self.history=[]
        self.future=[]
        self.position=self.left=0
        self.zoom=1
        self.last=self.snapshot()

    def record(self,remember=True):
        if remember:
            self.history.append(self.last)
            self.future.clear()
            if sum(map(len,self.history))>24*1024*1024:
                self.history.pop(0)
        self.last=self.snapshot()
        try:
            projects.autosave(self.path,zlib.decompress(self.last))
            return "Draft saved locally."
        except OSError:
            return "Autosave failed. Use Save plan."

    def undo(self,redo=False):
        ui=self.ui
        source,dest=(self.future,self.history) if redo else (self.history,self.future)
        if ui.busy or not ui.data or not source:
            return
        dest.append(self.last)
        ui.data=json.loads(zlib.decompress(source.pop()))
        state=ui.data.pop("_draft",None)
        if state:
            ui.restore_controls(state)
        ui.fps_changed()
        ui.edited("Redone." if redo else "Undone.",False)

    def recover(self):
        if self.path.is_file():
            self.ui.load(self.path)
        else:
            self.ui.status.configure(text="No autosaved edits yet.")

    def seek(self,event):
        if not self.ui.data or self.ui.busy:
            return
        duration=self.ui.data["output_seconds"]/self.zoom
        x=(event.x-82)/max(10,self.ui.timeline.winfo_width()-108)
        self.position=snap(self.ui.data["timeline"],self.left+x*duration)
        self.ui.tree.selection_remove(*self.ui.tree.selection())
        self.ui.draw_timeline()

    def magnify(self,scale):
        length=self.ui.data["output_seconds"]
        self.zoom=min(16,max(1,self.zoom*scale))
        window=length/self.zoom
        self.left=min(length-window,max(0,self.position-window/2))
        self.ui.draw_timeline()

    def add_text(self):
        text=simpledialog.askstring("New caption",f"Text at {self.position:.3f}s",parent=self.ui.win)
        if not text or not text.strip():
            return
        fps=float(Fraction(self.ui.data["timeline"].get("full_rate","30")))
        frames=simpledialog.askinteger("Duration",f"Frames at {fps:g} FPS",initialvalue=round(1.5*fps),
                                       minvalue=1,maxvalue=round(30*fps),parent=self.ui.win)
        length=frames/fps if frames else 0
        if length:
            try:
                cue(self.ui.data["timeline"],self.position,length,text.strip())
            except ValueError as err:
                self.ui.status.configure(text=str(err))
                return
            self.ui.edited("Caption added.")

    def zoom_key(self):
        plan=self.ui.data["timeline"]
        t=clock.original(plan,self.position)
        value=simpledialog.askfloat("Zoom keyframe",f"Extra zoom at {self.position:.3f}s (%)\nUse 0 for normal framing or −1 to clear all keys.",
                                     initialvalue=10,minvalue=-1,maxvalue=100,parent=self.ui.win)
        if value is None:
            return
        keys=[k for k in plan.get("zoom_keys",[]) if abs(k[0]-t)>.001]
        plan.pop("template_zoom",None)
        plan["zoom_keys"]=sorted(keys+[[t,value/100]]) if value>=0 else []
        self.ui.edited("Zoom curve updated.")

    def art(self,item=None):
        import tkinter as tk
        from tkinter import ttk
        import accents
        ui=self.ui
        plan=ui.data["timeline"]
        pop=tk.Toplevel(ui.win,bg="#1c1f2c")
        pop.title("Motion graphic")
        pop.transient(ui.win)
        pop.grab_set()
        pop.bind("<Escape>",lambda e:pop.destroy())
        fields={}
        for key,choices in (("shape",accents.SHAPES),("color",tuple(accents.COLORS)),
                            ("entry",accents.ENTRIES),("slot",tuple(accents.SLOTS))):
            ui.label(pop,key.title(),10,"white").pack(anchor="w",padx=20,pady=(10,3))
            field=ttk.Combobox(pop,values=choices,state="readonly")
            field.set((item or {}).get(key,choices[0]))
            field.pack(padx=20)
            fields[key]=field
        def apply():
            graphic=item
            if graphic is None:
                tick=clock.original(plan,self.position)
                graphic=dict(frame=tick,end=min(plan["frames"],tick+29))
                plan["callouts"].append(graphic)
            graphic.update({k:v.get() for k,v in fields.items()})
            pop.destroy()
            ui.edited("Graphic added. Hidden over inserts and protected areas.")
        ui.button(pop,"Apply",apply,True).pack(pady=16)

    def effect(self,item=None):
        import tkinter as tk
        from tkinter import ttk
        import motion
        ui=self.ui
        plan=ui.data["timeline"]
        tick=clock.original(plan,self.position) if item is None else item["frame"]
        if item is None:
            item=next((e for e in plan["events"] if abs(e["frame"]-tick)<.01),None)
        popup=tk.Toplevel(ui.win,bg="#1c1f2c")
        popup.title("Transition")
        popup.transient(ui.win)
        popup.grab_set()
        popup.bind("<Escape>",lambda e:popup.destroy())
        ui.label(popup,f"Transition at {clock.shifted(plan,tick)/30:.3f}s",12,"white",True).pack(padx=22,pady=12)
        choice=ttk.Combobox(popup,values=motion.KINDS,state="readonly")
        choice.set(item["kind"] if item else "dissolve")
        choice.pack(padx=24,pady=8)
        span=tk.Scale(popup,from_=2,to=30,orient="horizontal",label="Duration in 1/30 s",length=215)
        span.set((item or {}).get("duration",8))
        span.pack(pady=6)
        strength=tk.Scale(popup,from_=1,to=100,orient="horizontal",label="Intensity (%)",length=215)
        strength.set((item or {}).get("strength",1)*100)
        strength.pack(pady=6)
        def options(event=None):
            kind=choice.get()
            span.configure(state="normal" if kind not in motion.CLASSIC else "disabled")
            strength.configure(state="normal" if kind in motion.EFFECTS else "disabled")
        choice.bind("<<ComboboxSelected>>",options)
        options()
        def save():
            cue=item if item is not None else dict(frame=tick)
            cue.update(kind=choice.get(),duration=span.get(),strength=strength.get()/100,reason="manual")
            if item is None:
                plan["events"].append(cue)
                plan["events"].sort(key=lambda e:e["frame"])
            popup.destroy()
            ui.edited("Transition updated.")
        ui.button(popup,"Apply",save,True).pack(pady=14)

    def begin(self,event,row):
        if self.ui.busy:
            return
        item=self.ui.rows[row]
        self.drag=(event.x,row)
        self.ui.jump(row)
        self.position=clock.shifted(self.ui.data["timeline"],item["frame"])/30
        self.ui.draw_timeline()

    def end(self,event):
        if not self.drag or self.ui.busy:
            return
        x,row=self.drag
        self.drag=None
        ui=self.ui
        if abs(x-event.x)<5 or row not in ui.rows:
            return
        plan=ui.data["timeline"]
        item=ui.rows[row]
        if "asset" not in item and "text" not in item:
            return
        dt=(event.x-x)*ui.data["output_seconds"]/self.zoom/max(10,ui.timeline.winfo_width()-108)
        pos=snap(plan,self.position+dt)
        start=clock.original(plan,pos)
        delta=start-item["frame"]
        end=item["end"]+delta
        track=plan["cutaways" if "asset" in item else "captions"]
        if end>plan["frames"] or any(c is not item and c["frame"]<end and c["end"]>start for c in track):
            ui.status.configure(text="Move the clip to a free space within this track.")
            return
        for word in item.get("words",[]):
            word["start"]+=delta
            word["end"]+=delta
        if "asset" in item:
            item["reason"]="manual"
        else:
            for call in plan["callouts"]:
                if call["frame"]==item["frame"] and ("card" not in call or call.get("linked")) and "shape" not in call:
                    call["frame"]=start
                    if "end" in call:
                        call["end"]=min(plan["frames"],call["end"]+delta)
            for title in plan["titles"]:
                if title.get("caption_frame")==item["frame"] and not title.get("custom"):
                    title.update(frame=start,caption_frame=start)
        item.update(frame=start,end=end)
        track.sort(key=lambda c:c["frame"])
        self.position=pos
        ui.edited("Moved clip.")
