"""Edit independent lanes in a transaction. The parent owns undo and autosave."""
from copy import deepcopy
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from fractions import Fraction

import tracks

BG="#131720"
PANEL="#222837"
INK="#eaf1ff"
MINT="#8ce8ca"


def open_editor(ui):
    plan=ui.data["timeline"]
    duration=ui.data["output_seconds"]
    fps=float(Fraction(plan.get("full_rate","30")))
    lanes=deepcopy(plan.get("tracks",[]))
    pop=tk.Toplevel(ui.win,bg=BG)
    pop.title("Reels Studio   /   Independent tracks")
    pop.geometry("950x570")
    pop.minsize(780,490)
    pop.transient(ui.win)
    pop.grab_set()
    lane=0
    selected=None
    drag=None
    cursor=ui.editor.position

    def bar():
        row=tk.Frame(pop,bg=BG)
        row.pack(fill="x",padx=12,pady=5)
        return row

    def button(row,label,fn):
        tk.Button(row,text=label,command=fn,bg=PANEL,fg=INK,bd=0,padx=9,pady=6).pack(side="left",padx=2)

    top=bar()
    tk.Label(top,text="Main mix %",bg=BG,fg=INK).pack(side="left")
    volume=tk.IntVar(value=plan.get("base_volume",100))
    tk.Spinbox(top,from_=0,to=200,textvariable=volume,width=4).pack(side="left",padx=6)
    info=tk.Label(pop,bg=BG,fg=MINT,anchor="w")
    info.pack(fill="x",padx=16)
    bottom=bar()
    bottom.pack_configure(side="bottom")
    tools=bar()
    tools.pack_configure(side="bottom")
    area=tk.Frame(pop,bg=BG)
    area.pack(fill="both",expand=True,padx=14)
    scrollbar=ttk.Scrollbar(area)
    scrollbar.pack(side="right",fill="y")
    canvas=tk.Canvas(area,bg=BG,highlightthickness=0,yscrollcommand=scrollbar.set)
    scrollbar.configure(command=canvas.yview)
    canvas.pack(fill="both",expand=True)
    canvas.bind("<MouseWheel>",lambda e:canvas.yview_scroll(-int(e.delta/120),"units"))

    def scale():
        return max(10,canvas.winfo_width()-150)/duration

    def draw(event=None):
        canvas.delete("all")
        canvas.configure(scrollregion=(0,0,canvas.winfo_width(),50+58*len(lanes)))
        for j in range(9):
            x=118+scale()*duration*j/8
            canvas.create_text(x,16,text=f"{duration*j/8:.2f}",fill=INK)
        for j,row in enumerate(lanes):
            y=36+j*58
            canvas.create_rectangle(0,y,canvas.winfo_width(),y+54,fill="#303852" if lane==j else PANEL)
            label=f"{j+1}   {row['kind']}" + ("  OFF" if row.get("off") else "")
            canvas.create_text(8,y+25,text=label+("\nLocked" if row.get("lock") else ""),anchor="w",fill=INK)
            for clip in row["clips"]:
                x=118+clip["start"]*scale()
                w=clip["length"]*scale()
                color="#837edf" if row["kind"]=="Video" else "#429789"
                canvas.create_rectangle(x,y+4,x+w,y+50,fill=color,outline="white" if clip is selected else BG,width=2)
                if w>45:
                    canvas.create_text(x+5,y+25,text=Path(clip["path"]).name[:int((w-10)/9)],anchor="w",fill="white")
                for k in clip.get("keys",[]):
                    px=x+k[0]*scale()
                    canvas.create_line(px,y+39,px,y+49,fill="#fff188",width=3)
        x=118+cursor*scale()
        canvas.create_line(x,26,x,max(canvas.winfo_height(),36+58*len(lanes)),fill=MINT,width=2)
        info.configure(text=f"{cursor:.3f} s     ·     Click a lane to place media. Drag clips or double-click to trim. Later video lanes appear on top.")

    def snap(v):
        return min(duration,max(0,round(v*fps)/fps))

    def down(e):
        nonlocal cursor,lane,selected,drag
        cursor=snap((e.x-118)/scale())
        j=int((canvas.canvasy(e.y)-36)//58)
        selected=drag=None
        if 0<=j<len(lanes):
            lane=j
            selected=next((c for c in lanes[j]["clips"] if c["start"]<=cursor<c["start"]+c["length"]),None)
            if selected and not lanes[lane].get("lock"):
                drag=(e.x,selected["start"])
        draw()

    def release(e):
        nonlocal drag
        if drag and selected and abs(e.x-drag[0])>4:
            old=drag[1]
            selected["start"]=snap(old+(e.x-drag[0])/scale())
            if not valid():
                selected["start"]=old
        drag=None
        draw()

    def valid():
        try:
            tracks.validate(lanes)
            if any(c["start"]+c["length"]>duration+.0001 for row in lanes for c in row["clips"]):
                raise ValueError("Trim or move the clip inside the reel.")
            if not 0<=volume.get()<=200:
                raise ValueError("Main volume must be 0 to 200%.")
            return True
        except (ValueError,tk.TclError) as err:
            messagebox.showerror("Track settings",str(err),parent=pop)
            return False

    def add(kind):
        nonlocal lane,selected
        lanes.append(dict(kind=kind,clips=[]))
        lane=len(lanes)-1
        selected=None
        draw()
        canvas.yview_moveto(1)

    def toggle(key):
        if lanes:
            lanes[lane][key]=not lanes[lane].get(key)
            draw()

    def bridge():
        from tkinter import simpledialog
        import quality
        import subprocess
        if not selected or lanes[lane]["kind"]!="Video" or Path(selected["path"]).suffix.lower() not in tracks.MOVIES:
            messagebox.showinfo("J / L cut","Select a video clip with sound first.",parent=pop)
            return
        value=simpledialog.askfloat("J / L cut","Audio extension in seconds. Negative starts earlier (J), positive ends later (L).",
                                    parent=pop,initialvalue=-.3,minvalue=-30,maxvalue=30)
        if value is None:
            return
        try:
            _,audio=quality.probe(Path(selected["path"]))
            if not audio:
                raise ValueError("This clip has no audio.")
            extra=tracks.split_audio(selected,max(0,-value),max(0,value),duration,float(audio.get("duration",0)))
        except (OSError,ValueError,SystemExit,subprocess.CalledProcessError) as error:
            messagebox.showerror("J / L cut",str(error),parent=pop)
            return
        lanes.append(extra)
        draw()
        canvas.yview_moveto(1)

    def change(action):
        nonlocal selected,lane
        if not lanes or lanes[lane].get("lock"):
            return
        row=lanes[lane]
        clips=row["clips"]
        if action=="remove lane":
            if not clips or messagebox.askyesno("Remove track","Remove this lane and its clips?",parent=pop):
                lanes.pop(lane)
                lane=max(0,lane-1)
                selected=None
        elif action=="add":
            path=filedialog.askopenfilename(parent=pop,title="Choose local media",filetypes=[("Media"," ".join("*"+ext for ext in
                sorted(tracks.MOVIES|(tracks.IMAGES if row["kind"]=="Video" else tracks.SOUNDS))))])
            if path:
                edit(dict(path=path,start=cursor,offset=0,length=min(3,max(.01,duration-cursor))),True)
        elif selected:
            if action=="delete":
                clips.remove(selected)
                selected=None
            elif action=="split":
                try:
                    a,b=tracks.split(selected,cursor-selected["start"])
                except ValueError as err:
                    messagebox.showinfo("Split",str(err),parent=pop)
                    return
                clips[clips.index(selected):clips.index(selected)+1]=[a,b]
                selected=b
            elif action=="duplicate":
                edit(dict(deepcopy(selected),start=selected["start"]+selected["length"]),True)
            else:
                edit(selected,False)
        draw()

    def edit(item,new):
        dialog=tk.Toplevel(pop,bg=BG)
        dialog.title(Path(item["path"]).name)
        dialog.transient(pop)
        dialog.grab_set()
        video=lanes[lane]["kind"]=="Video"
        fields={}
        for i,(key,label,default) in enumerate([("start","Reel start (s)",0),("offset","Source in (s)",0),
                ("length","Duration (s)",1),("level","Opacity %" if video else "Volume %",100),
                ("x","Left %",0),("y","Top %",0),("width","Width %",100),("height","Height %",100)]):
            if not video and i>=4:
                break
            tk.Label(dialog,text=label,bg=BG,fg=INK).grid(row=i,column=0,padx=12,pady=3)
            fields[key]=tk.StringVar(value=str(round(item.get(key,default),8)))
            tk.Entry(dialog,textvariable=fields[key]).grid(row=i,column=1,padx=10)
        mode=tk.StringVar(value=item.get("blend","Normal"))
        protect=tk.BooleanVar(value=item.get("protect",False))
        if video:
            ttk.Combobox(dialog,values=tracks.MODES,textvariable=mode,state="readonly").grid(row=8,column=1)
            tk.Checkbutton(dialog,text="Keep captions away",variable=protect).grid(row=8,column=0)
        label="seconds, left, top, width, height, opacity" if video else "seconds, volume"
        tk.Label(dialog,text="Optional keys from clip start, one per line\n"+label,bg=BG,fg=MINT).grid(row=9,columnspan=2,pady=6)
        keys=tk.Text(dialog,height=4,width=47)
        keys.grid(row=10,columnspan=2,padx=14)
        for k in item.get("keys",[]):
            keys.insert("end",", ".join(str(round(v,8)) for v in (k if video else [k[0],k[-1]]))+"\n")

        def save():
            nonlocal selected
            try:
                candidate=dict(item,**{k:float(v.get()) for k,v in fields.items()},keys=[],blend=mode.get(),protect=protect.get())
                if any(abs(item.get(k,0)-candidate[k])>1e-6 for k in ("x","y","width","height") if k in fields):
                    candidate.pop("auto_place",None)
                for line in keys.get("1.0","end").splitlines():
                    if line.strip():
                        row=[float(v) for v in line.split(",")]
                        if len(row)!=(6 if video else 2):
                            raise ValueError
                        candidate["keys"].append(row if video else [row[0],0,0,100,100,row[1]])
            except ValueError:
                messagebox.showerror("Clip","Enter numbers in the indicated order.",parent=dialog)
                return
            clips=lanes[lane]["clips"]
            if not new:
                clips.remove(item)
            clips.append(candidate)
            if not valid():
                clips.remove(candidate)
                if not new:
                    clips.append(item)
                return
            selected=candidate
            dialog.destroy()
            pop.grab_set()
            draw()

        tk.Button(dialog,text="Apply clip",command=save).grid(row=11,columnspan=2,pady=12)
        dialog.protocol("WM_DELETE_WINDOW",lambda:(dialog.destroy(),pop.grab_set()))

    def commit():
        if valid():
            plan.update(tracks=lanes,base_volume=volume.get())
            ui.editor.position=cursor
            pop.destroy()
            ui.edited("Tracks saved. Preview to check the mix.")

    for kind in ("Video","Audio"):
        button(top,"+ "+kind+" lane",lambda k=kind:add(k))
    button(top,"Lock / unlock",lambda:toggle("lock"))
    button(top,"Hide / mute",lambda:toggle("off"))
    button(top,"Remove lane",lambda:change("remove lane"))
    for action in ("add","edit","split","duplicate","delete"):
        button(tools,action.title()+" clip",lambda a=action:change(a))
    button(tools,"J / L cut",bridge)
    button(bottom,"Save tracks",commit)
    button(bottom,"Cancel",pop.destroy)
    canvas.bind("<Configure>",draw)
    canvas.bind("<Button-1>",down)
    canvas.bind("<ButtonRelease-1>",release)
    canvas.bind("<Double-1>",lambda e:change("edit"))
    if not lanes:
        add("Video")
        add("Audio")
        lane=0
    draw()
