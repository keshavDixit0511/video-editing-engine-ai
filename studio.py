"""A local desktop review screen. No server, cloud sign-in or uploads."""
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog

from PIL import Image,ImageTk
from decisions import favorite

ROOT=Path(__file__).resolve().parent
BG="#12161c"
PANEL="#1b222d"
TEXT="#f4f6fb"
MUTED="#aeb9cc"
ACCENT="#9de4cb"


class Studio:
    def __init__(self,win):
        self.win=win
        win.title("Reels Studio   /   Auto Mix")
        win.configure(bg=BG)
        win.geometry(f"{min(1170,win.winfo_screenwidth()-50)}x{min(800,win.winfo_screenheight()-96)}")
        win.minsize(900,615)
        win.option_add("*Font","{Segoe UI} 10")
        style=ttk.Style()
        style.theme_use("clam")
        style.configure("TCombobox",fieldbackground="#273142",foreground=TEXT,arrowcolor=ACCENT,background=PANEL)
        style.map("TCombobox",fieldbackground=[("readonly","#273142")],foreground=[("readonly",TEXT)])
        style.configure("Treeview",rowheight=29,fieldbackground=PANEL,background=PANEL,
                        foreground=TEXT,borderwidth=0,font=("Segoe UI",10))
        style.configure("Treeview.Heading",background="#273142",foreground=MUTED,font=("Segoe UI",9,"bold"))
        style.map("Treeview",background=[("selected","#255247")])
        style.configure("Horizontal.TProgressbar",background=ACCENT,troughcolor="#293447",thickness=5)
        self.queue=queue.Queue()
        self.busy=False
        self.report=None
        self.video=None
        self.data=None
        self.inputs={}
        self.buttons=[]
        def panel(parent,bg=BG):
            return tk.Frame(parent,bg=bg)
        self.panel=panel
        bar=panel(win)
        bar.pack(fill="x",padx=22,pady=(12,8))
        self.label(bar,"Reels Studio",20,TEXT,True).pack(side="left")
        self.label(bar,"    /    ON-CAMERA EDITOR",9,ACCENT,True).pack(side="left",pady=(8,0))
        self.button(bar,"Open exports",lambda:os.startfile(ROOT/"export")).pack(side="right")
        self.button(bar,"References",lambda:os.startfile(ROOT/"style reference")).pack(side="right",padx=6)
        self.button(bar,"Load edit",self.load).pack(side="right",padx=8)
        if (ROOT/"Auto Mix Guide.html").is_file():
            self.button(bar,"Guide",lambda:os.startfile(ROOT/"Auto Mix Guide.html")).pack(side="right")
        action=panel(win)
        action.pack(side="bottom",fill="x",padx=22,pady=10)
        self.status=self.label(action,"Choose a take. Add at least two videos to References, then build your plan.",10,MUTED)
        self.status.pack(anchor="w",fill="x")
        self.progress=ttk.Progressbar(action,mode="indeterminate")
        self.progress.pack(fill="x",pady=5)
        for title,fn,accent in [("1   Build plan",lambda:self.run("plan"),False),
                ("2   Preview",lambda:self.run("preview"),False),
                ("3   Export 1080p",lambda:self.run("render"),True),
                ("Play video",self.play,False),("Save favorite",self.like,False)]:
            self.button(action,title,fn,accent).pack(side="left",padx=(0,7))
        main=panel(win)
        main.pack(fill="both",expand=True,padx=22)
        left=panel(main,PANEL)
        left.pack(side="left",fill="y",padx=(0,14))
        right=panel(main,PANEL)
        right.pack(side="left",expand=True,fill="both")
        self.label(left,"SOURCE & STYLE",10,ACCENT,True).pack(anchor="w",padx=14,pady=(11,5))
        for key,folder,hint in [("take","raw videos","Newest recording"),("ref","style reference","All reference videos"),
                                ("music","Music","Automatic soundtrack")]:
            row=panel(left,PANEL)
            row.pack(fill="x",padx=12,pady=3)
            self.inputs[key]=tk.StringVar()
            entry=self.entry(row,self.inputs[key],26)
            entry.pack(side="left",expand=True,fill="x",ipady=5)
            self.button(row,{"take":"Take","ref":"Styles","music":"Music"}[key],lambda k=key,f=folder:self.pick(k,f)).pack(side="left",padx=(5,0))
        self.label(left,"Blank Styles = auto mix from your library.",9,MUTED).pack(anchor="w",padx=14)
        for title,key,value,choices in [
            ("Pace","pace","balanced",["balanced","energetic","quiet","learned"]),
            ("Language","language","auto",["auto","en","hi"]),
            ("Start (s)","start","0",None),("Max length (s)","seconds","60",None),
            ("Remove (s)","remove","",None),("Word fixes","fix","",None)]:
            row=panel(left,PANEL)
            row.pack(fill="x",padx=12,pady=3)
            self.label(row,title,10,TEXT).pack(side="left")
            var=self.inputs[key]=tk.StringVar(value=value)
            ctl=(ttk.Combobox(row,textvariable=var,values=choices,width=16,state="readonly")
                 if choices else self.entry(row,var,19))
            ctl.pack(side="right",ipady=2)
        self.label(left,"Examples   4-6, 10-12    •    drill=reel",9,MUTED).pack(anchor="w",padx=14)
        toggles=panel(left,PANEL)
        toggles.pack(fill="x",padx=8,pady=6)
        for i,(k,title) in enumerate([("best","Find opening"),("tight","Trim fillers"),("sfx","Sound effects"),
                            ("no-broll","Skip B-roll"),("no-titles","Hide titles"),("mute","No music")]):
            v=self.inputs[k]=tk.BooleanVar()
            tk.Checkbutton(toggles,text=title,variable=v,bg=PANEL,fg=TEXT,activebackground=PANEL,
                    activeforeground=ACCENT,selectcolor=BG).grid(row=i//2,column=i%2,sticky="w")
        header=panel(right,PANEL)
        header.pack(fill="x",padx=14,pady=(8,2))
        self.label(header,"EDIT REVIEW",10,ACCENT,True).pack(side="left")
        self.why_button=self.button(header,"Why these?",self.why)
        self.why_button.pack(side="right")
        self.summary=self.label(right,"Double-click a caption or transition to edit.",10,MUTED)
        self.summary.pack(anchor="w",padx=14)
        self.sheet=tk.Label(right,bg=PANEL)
        self.sheet.pack(pady=3)
        frame=panel(right,PANEL)
        frame.pack(fill="both",expand=True,padx=12,pady=(0,10))
        self.tree=ttk.Treeview(frame,columns=("time","kind","info"),show="headings",height=8)
        for key,label,width in [("time","Seconds",70),("kind","Track",96),("info","Decision",370)]:
            self.tree.heading(key,text=label)
            self.tree.column(key,width=width,minwidth=55,stretch=(key=="info"))
        scrollbar=ttk.Scrollbar(frame,command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right",fill="y")
        self.tree.pack(side="left",expand=True,fill="both")
        self.tree.bind("<Double-1>",self.change)
        self.win.after(120,self.poll)
        self.win.protocol("WM_DELETE_WINDOW",self.close)

    def label(self,p,text,size,fg,bold=False):
        return tk.Label(p,text=text,font=("Segoe UI",size,"bold" if bold else "normal"),
                        bg=p["bg"],fg=fg,anchor="w")

    def button(self,p,title,cmd,accent=False):
        b=tk.Button(p,text=title,command=cmd,bg=ACCENT if accent else "#2c394b",
             fg=BG if accent else TEXT,padx=10,pady=5,relief="flat",cursor="hand2",bd=0,
             activebackground="#82cfb4",activeforeground=BG)
        self.buttons.append(b)
        return b

    def entry(self,p,var,width):
        return tk.Entry(p,textvariable=var,bg="#293447",fg=TEXT,insertbackground=TEXT,
                        width=width,relief="flat",highlightthickness=1,highlightbackground="#36445a")

    def pick(self,key,folder):
        if key=="ref":
            paths=filedialog.askopenfilenames(initialdir=ROOT/folder,title="Choose two or more references, or leave blank for auto mix",
                                             filetypes=[("Videos","*.mp4 *.mov *.webm *.mkv *.avi *.m4v *.mts")])
            if paths:
                self.inputs[key].set("|".join(paths))
                self.status.configure(text=f"{len(paths)} candidates selected. Clear Styles to use the full library." if len(paths)>1
                                      else "One clip added to the candidate library. Studio will look for other references too.")
            return
        name=filedialog.askopenfilename(initialdir=ROOT/folder)
        if name:
            self.inputs[key].set(name)

    def load(self):
        path=filedialog.askopenfilename(initialdir=ROOT/"export",filetypes=[("Edit plan","*.edit.json")])
        if path:
            try:
                self.show(Path(path))
            except (OSError,ValueError,KeyError):
                messagebox.showerror("Edit report","Select a current Reels Studio plan.")

    def show(self,path):
        data=json.loads(path.read_text(encoding="utf8"))
        timeline=data["timeline"]
        self.data,self.report=data,path
        self.settings={k:v.get() for k,v in self.inputs.items()}
        self.tree.delete(*self.tree.get_children())
        self.rows={}
        def add(t,kind,text,item=None):
            row=self.tree.insert("","end",values=("" if t is None else f"{t:.2f}",kind,text))
            if item is not None:
                self.rows[row]=item
        for role,choice in data["style"].get("sources",{}).items():
            add(None,role,choice["reference"])
        for t,why in data["review_source_seconds"]:
            add(t,"Check raw",why)
        for why in data.get("checks",{}).get("issues",[]):
            add(0,"Check edit",why)
        for t,end,why in data["removed_source_seconds"]:
            add(t,"Cut raw",f"Until {end:.2f}s   ·   {why}")
        for line in timeline["captions"]:
            add(line["frame"]/30,"Caption",line["text"],line)
        for ev in timeline["events"]:
            add(ev["frame"]/30,"Transition",ev["kind"],ev)
        for s in timeline["cutaways"]:
            add(s["frame"]/30,"B-roll",s["asset"])
        for h in data["story"]["hook_options"]:
            add(h["start"],"Hook raw",h["text"])
        for note in data["story"]["notes"]:
            add(0,"Suggestion",note)
        mix=data["style"]
        count=f"{len(mix['measurements'])} of {mix['reference_count']} references" if "reference_count" in mix else data['source'][:30]
        self.summary.configure(text=f"{data['output_seconds']:.1f}s    /    {count}    /    Double-click a caption or transition")
        self.sheet.configure(image="")
        base=str(path)[:-len(".edit.json")]
        self.video=Path(base+".mp4")
        jpg=Path(base+".review.jpg")
        if jpg.is_file():
            with Image.open(jpg) as im:
                im.thumbnail((max(380,self.tree.winfo_width()-20),155))
                self.img=ImageTk.PhotoImage(im)
            self.sheet.configure(image=self.img)

    def why(self):
        style=self.data.get("style",{}) if self.data else {}
        choices=style.get("sources",{})
        if not choices:
            self.status.configure(text="Build a new Auto Mix plan to see the reference choices. Older edits may lack these details.")
            return
        pop=tk.Toplevel(self.win)
        pop.title("Auto Mix   /   Why these references?")
        pop.configure(bg=BG)
        pop.transient(self.win)
        pop.geometry(f"800x{min(695,self.win.winfo_screenheight()-85)}")
        pop.minsize(640,460)
        pop.bind("<Escape>",lambda e:pop.destroy())
        head=self.panel(pop)
        head.pack(fill="x",padx=22,pady=(14,6))
        self.label(head,"Why these references?",16,TEXT,True).pack(side="left")
        tk.Button(head,text="Close",command=pop.destroy,bg=ACCENT,fg=BG,relief="flat",
                  padx=16,pady=4,cursor="hand2").pack(side="right")
        count=len(set(c["reference"] for c in choices.values()))
        self.label(pop,f"{count} of {style.get('reference_count',count)} clips selected   /   Fit measures the match for each role, not video quality.",10,MUTED).pack(anchor="w",padx=22)
        holder=self.panel(pop,PANEL)
        holder.pack(fill="both",expand=True,padx=22,pady=(12,16))
        box=tk.Text(holder,wrap="word",font=("Segoe UI",10),bg=PANEL,fg=TEXT,padx=16,pady=6,
                    bd=0,highlightthickness=0,cursor="arrow",spacing1=1,spacing3=1)
        scroll=ttk.Scrollbar(holder,command=box.yview)
        scroll.pack(side="right",fill="y")
        box.configure(yscrollcommand=scroll.set)
        box.pack(fill="both",expand=True)
        box.tag_configure("role",foreground=ACCENT,font=("Segoe UI",11,"bold"),spacing1=9,spacing3=3)
        box.tag_configure("reason",foreground=TEXT,spacing3=4)
        box.tag_configure("note",foreground=MUTED,spacing1=9)
        for role,c in choices.items():
            fit=f"{c['fit']:.2f}" if "fit" in c else "unavailable"
            box.insert("end",f"{role}    /    {c['reference']}    ·    Fit {fit}\n","role")
            box.insert("end",c.get("why","Rebuild this plan to see detailed measurements.")+"\n","reason")
        box.insert("end","Pacing and captions use different clips. Later choices favor a consistent mix. A clip can serve several roles.","note")
        if not self.data.get("recipe",{}).get("music"):
            box.insert("end"," No music track was used in this plan.","note")
        box.configure(state="disabled")
        return pop

    def change(self,event):
        row=self.tree.identify_row(event.y)
        if self.busy or row not in getattr(self,"rows",{}):
            return
        line=self.rows[row]
        if "kind" in line:
            new=simpledialog.askstring("Transition","Choose push, rack, whip, wipe, match or none",initialvalue=line["kind"])
            if new in {"match","rack","wipe","push","whip","none"}:
                line["kind"]=new
                self.tree.set(row,"info",new)
                self.status.configure(text="Transition changed. Preview or export to apply it.")
                self.video=None
            return
        text=simpledialog.askstring("Edit caption","Wording for the next render",initialvalue=line["text"])
        if text and text.strip():
            line["text"]=text.strip()
            for title in self.data["timeline"]["titles"]:
                if title["frame"]==line["frame"] and title["word"].casefold() not in text.casefold():
                    title["word"]=max(text.strip().split(),key=len).strip(".,?!").upper()
            self.tree.set(row,"info",line["text"])
            self.status.configure(text="Caption changed. Preview or export to apply it.")
            self.video=None

    def like(self):
        if self.report:
            favorite(self.report)
            self.status.configure(text="Style saved locally. Select learned pace for future edits.")

    def play(self):
        if self.video and self.video.is_file():
            os.startfile(self.video)
        else:
            self.status.configure(text="Render a preview first.")

    def command(self,mode):
        args=[sys.executable,"-u",str(ROOT/"engine.py"),"edit","--name",mode]
        settings={k:v.get() for k,v in self.inputs.items()}
        if mode!="plan" and self.data and self.settings!=settings:
            raise ValueError("Settings changed. Build the plan again before rendering.")
        if mode!="plan" and self.data:
            path=ROOT/".studio"/f"review-{os.getpid()}.json"
            path.parent.mkdir(exist_ok=True)
            path.write_text(json.dumps(self.data,ensure_ascii=False),encoding="utf8")
            args+=["--plan",str(path)]
        else:
            for k,v in settings.items():
                if k=="mute" or not v or v=="auto" or (settings["mute"] and k=="music"):
                    continue
                if k=="take":
                    args.append(v)
                elif k=="ref":
                    for path in v.split("|"):
                        if path.strip():
                            args+=["--ref",path.strip()]
                elif v is True:
                    args.append("--"+k)
                elif k in ("remove","fix"):
                    for part in v.split(","):
                        args+=["--"+k,part.strip()]
                else:
                    args+=["--"+k,v]
            if settings["mute"]:
                args+=["--music","off"]
        if mode=="plan":
            args+=["--plan-only"]
        if mode=="preview":
            args+=["--preview"]
        return args

    def run(self,mode):
        try:
            cmd=self.command(mode)
        except ValueError as e:
            self.status.configure(text=str(e))
            return
        self.busy=True
        self.progress.start(18)
        self.status.configure(text="Starting local analysis…")
        for b in self.buttons:
            b.configure(state="disabled")
        def worker():
            last="Could not start the editor."
            path=None
            try:
                with subprocess.Popen(cmd,cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                         text=True,encoding="utf8",errors="replace",creationflags=subprocess.CREATE_NO_WINDOW) as proc:
                    for line in proc.stdout:
                        if line.startswith("INFO:") or not line.strip():
                            continue
                        last=line.strip()
                        if last.endswith(".edit.json"):
                            path=Path(last)
                        self.queue.put(("progress",last))
                self.queue.put(("done",path if proc.returncode==0 and path else None,last))
            except Exception as e:
                self.queue.put(("done",None,str(e)))
        threading.Thread(target=worker,daemon=True).start()

    def poll(self):
        while not self.queue.empty():
            msg=self.queue.get()
            if msg[0]=="progress":
                self.status.configure(text=msg[1][:115])
            else:
                self.progress.stop()
                self.busy=False
                for b in self.buttons:
                    b.configure(state="normal")
                if msg[1]:
                    self.show(msg[1])
                    if self.data.get("checks",{}).get("video")==[1080,1920]:
                        self.status.configure(text="Exported. Your reel and template are also in style reference / Studio edits.")
                    else:
                        self.status.configure(text=f"Saved {msg[1].name}   /   Check the review rows before sharing.")
                else:
                    self.status.configure(text=msg[2][:115])
        self.win.after(120,self.poll)

    def close(self):
        if self.busy:
            self.status.configure(text="A local edit is running. Please wait for it to finish.")
            return
        self.win.destroy()


if __name__=="__main__":
    app=tk.Tk()
    if "--check" in sys.argv:
        app.withdraw()
    studio=Studio(app)
    if "--check" in sys.argv:
        app.update()
        print(studio.command("plan"))
        if len(sys.argv)>2:
            studio.show(Path(sys.argv[2]))
            print(len(studio.tree.get_children()),"review rows",studio.command("preview"))
        app.destroy()
    else:
        app.mainloop()
