"""A local desktop review screen. No server, cloud sign-in or uploads."""
import json
import os
from pathlib import Path
from copy import deepcopy
import queue
import shutil
import art_direction as art
import studio_update as updates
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


class UpdatePanel:
    """Keep network activity off Tk's event loop and leave render progress alone."""
    def __init__(self, studio, bar):
        self.studio=studio
        self.updater=updates.Updater(ROOT)
        self.checking=False
        self.result=queue.Queue()
        self.summary=tk.StringVar()
        self.auto=tk.BooleanVar(value=not self.updater.paused.exists())
        self.ready=tk.StringVar(value="Updates")
        self.window=None
        self.button=tk.Button(bar,textvariable=self.ready,command=self.open,bg=BG,fg=ACCENT,
                              activebackground=PANEL,activeforeground=TEXT,relief="flat",cursor="hand2")
        self.button.pack(side="left",padx=10)
        if self.updater.notice.exists():
            self.summary.set(self.updater.notice.read_text("utf8"))
        else:
            self.summary.set("Automatic checks are on." if self.auto.get() else "Automatic checks are paused.")
        studio.win.after(1400,self.scheduled)
        studio.win.after(300,self.poll)

    def scheduled(self):
        if self.auto.get():
            self.check(automatic=True)
        self.studio.win.after(4*60*60*1000,self.scheduled)

    def check(self,automatic=False):
        if self.checking:
            return
        if self.updater.pending.exists():
            self.summary.set("Restart Studio to apply the pending change.")
            return
        self.checking=True
        self.ready.set("Checking…")
        self.summary.set("Checking GitHub for changed application files…")
        def worker():
            try:
                result=self.updater.check(automatic=automatic)
            except updates.UpdateError as error:
                result=str(error)
            except Exception as error:
                result="Update check unavailable. You can keep editing and try again later."
                try:
                    self.updater.note(result+" ("+type(error).__name__+")")
                except OSError:
                    pass
            self.result.put(result)
        threading.Thread(target=worker,daemon=True).start()

    def poll(self):
        try:
            text=self.result.get_nowait()
        except queue.Empty:
            pass
        else:
            self.checking=False
            self.summary.set(text)
            self.ready.set("Update ready" if self.updater.pending.exists() else "Updates")
        self.studio.win.after(300,self.poll)

    def toggle(self):
        if self.checking:
            self.auto.set(not self.auto.get())
            self.summary.set("Wait for the current check to finish, then change this setting.")
            return
        if self.auto.get():
            self.updater.paused.unlink(missing_ok=True)
            self.check()
        else:
            self.updater.paused.touch()
            self.updater.pending.unlink(missing_ok=True)
            self.ready.set("Updates")
            self.summary.set("Automatic checks paused. Check now still works.")

    def restart(self,restore=False):
        if self.checking or self.studio.busy:
            self.summary.set("Wait for the current check or render to finish.")
            return
        if restore and not self.updater.rollback.exists():
            self.summary.set("No previous version is available yet.")
            return
        if not restore and not self.updater.pending.exists():
            self.summary.set("No update is waiting. Choose Check now.")
            return
        action="Restore the previous version and pause automatic updates" if restore else "Apply the update"
        if not messagebox.askokcancel("Restart Studio",action+" and restart Studio? Save your plan first. Unsaved edits will be lost.",parent=self.window):
            return
        if restore:
            self.updater.request_restore()
        self.studio.exit_code=updates.RESTART
        self.studio.close()

    def open(self):
        if self.window is not None and self.window.winfo_exists():
            self.window.lift()
            return
        pop=self.window=tk.Toplevel(self.studio.win,bg=BG)
        pop.title("Reels Studio updates")
        pop.transient(self.studio.win)
        pop.resizable(False,False)
        pop.bind("<Escape>",lambda e:pop.destroy())
        version=self.updater.info()["revision"][:8] or "installer build"
        self.studio.label(pop,"Updates   /   "+version,16,TEXT,True).pack(anchor="w",padx=20,pady=(16,8))
        tk.Label(pop,textvariable=self.summary,bg=BG,fg=ACCENT,anchor="w",justify="left",
                 wraplength=476,height=3).pack(anchor="w",padx=20,fill="x")
        tk.Checkbutton(pop,text="Automatically download updates from GitHub",variable=self.auto,
            command=self.toggle,bg=BG,fg=TEXT,selectcolor=PANEL,activebackground=BG,
            activeforeground=ACCENT).pack(anchor="w",padx=16,pady=(8,2))
        tk.Label(pop,text="Checks run when Studio opens and every four hours. Downloads apply at the next launch. Your videos stay on this PC.",
            bg=BG,fg=MUTED,wraplength=470,justify="left").pack(anchor="w",padx=20,pady=(0,14))
        row=self.studio.panel(pop)
        row.pack(padx=20,pady=(0,20))
        for text,fn in [("Check now",self.check),("Restart & update",self.restart),
                        ("Restore previous",lambda:self.restart(True)),("Log",self.open_log)]:
            tk.Button(row,text=text,command=fn,relief="flat",cursor="hand2",padx=10,pady=6,
                      bg=ACCENT if text=="Restart & update" else PANEL,
                      fg=BG if text=="Restart & update" else TEXT).pack(side="left",padx=3)
        return pop

    def open_log(self):
        if self.updater.log.exists():
            os.startfile(self.updater.log)
        else:
            self.summary.set("There are no installation events yet.")


class Studio:
    def __init__(self,win):
        self.exit_code=0
        self.win=win
        for folder in ("raw videos","style reference","export","B-roll","Music","Sound effects","Brand assets"):
            (ROOT/folder).mkdir(exist_ok=True)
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
        if updates.managed(ROOT) and "--check" not in sys.argv:
            self.updates=UpdatePanel(self,bar)
        else:
            self.label(bar,"    /    ON-CAMERA EDITOR",9,ACCENT,True).pack(side="left",pady=(8,0))
        self.button(bar,"Open exports",lambda:os.startfile(ROOT/"export")).pack(side="right")
        self.button(bar,"References",lambda:os.startfile(ROOT/"style reference")).pack(side="right",padx=6)
        self.button(bar,"B-roll",lambda:os.startfile(ROOT/"B-roll")).pack(side="right")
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
                ("Play video",self.play,False),("Cover",self.cover,False),("Save favorite",self.like,False)]:
            self.button(action,title,fn,accent).pack(side="left",padx=(0,7))
        main=panel(win)
        main.pack(fill="both",expand=True,padx=22)
        sidebar=panel(main,PANEL)
        sidebar.pack(side="left",fill="y",padx=(0,14))
        canvas=tk.Canvas(sidebar,bg=PANEL,bd=0,highlightthickness=0,width=280)
        scroll=ttk.Scrollbar(sidebar,command=canvas.yview)
        canvas.configure(yscrollcommand=scroll.set)
        canvas.pack(side="left",fill="y")
        left=panel(canvas,PANEL)
        canvas.create_window((0,0),anchor="nw",window=left)
        def resize(event):
            width,height=left.winfo_reqwidth(),left.winfo_reqheight()
            canvas.configure(width=width,scrollregion=(0,0,width,height))
            if height>canvas.winfo_height():
                scroll.pack(side="right",fill="y")
            else:
                scroll.pack_forget()
                canvas.yview_moveto(0)
        left.bind("<Configure>",resize)
        canvas.bind("<Configure>",resize)
        def wheel(event):
            if scroll.winfo_ismapped() and str(event.widget).startswith(str(canvas)):
                canvas.yview_scroll(-1 if event.delta>0 else 1,"units")
        win.bind("<MouseWheel>",wheel,add="+")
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
            ("Look","look","auto",art.LOOKS),
            ("Pace","pace","balanced",["balanced","energetic","quiet","learned"]),
            ("Language","language","auto",["auto","en","hi"]),
            ("Start (s)","start","0",None),("Max length (s)","seconds","60",None),
            ("Name | Role","speaker","",None),("Remove (s)","remove","",None),("Word fixes","fix","",None)]:
            row=panel(left,PANEL)
            row.pack(fill="x",padx=12,pady=1)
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
        self.button(header,"+ Insert",self.insert,True).pack(side="right",padx=6)
        self.button(header,"Save plan",self.save).pack(side="right")
        self.summary=self.label(right,"Select a caption to insert an image or video. Double-click rows to edit.",10,MUTED)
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
                self.show(Path(path),loaded=True)
            except (OSError,ValueError,KeyError):
                messagebox.showerror("Edit report","Select a current Reels Studio plan.")

    def show(self,path,loaded=False):
        data=json.loads(path.read_text(encoding="utf8"))
        if loaded:
            recipe=data["recipe"]
            for k in ("take","start","seconds","speaker"):
                self.inputs[k].set(recipe.get(k,""))
            self.inputs["look"].set(data["style"].get("look","auto"))
            self.inputs["music"].set(recipe.get("music") or "")
            self.inputs["mute"].set(not recipe.get("music"))
            self.inputs["sfx"].set(recipe.get("sfx",False))
            self.inputs["ref"].set("|".join(recipe.get("refs",[])))
            for k,default in (("language","auto"),("pace","balanced"),("remove",""),("fix",""),
                              ("no-broll",False),("no-titles",False),("tight",False),("best",False)):
                self.inputs[k].set(recipe.get("controls",{}).get(k,default))
            self.status.configure(text="Loaded "+path.name+"   /   Select a caption or double-click a row to edit.")
        self.data,self.report=data,path
        self.settings={k:v.get() for k,v in self.inputs.items()}
        self.review()
        base=str(path)[:-len(".edit.json")]
        self.video=Path(base+".mp4")
        jpg=Path(base+".review.jpg")
        if jpg.is_file():
            with Image.open(jpg) as im:
                im.thumbnail((max(380,self.tree.winfo_width()-20),150))
                self.img=ImageTk.PhotoImage(im)
            self.sheet.configure(image=self.img)

    def review(self):
        data=self.data
        timeline=data["timeline"]
        self.video=None
        self.sheet.configure(image="")
        self.tree.delete(*self.tree.get_children())
        self.rows={}
        def add(t,kind,text,item=None):
            row=self.tree.insert("","end",values=("" if t is None else f"{t:.2f}",kind,text))
            if item is not None:
                self.rows[row]=item
        for role,choice in data["style"].get("sources",{}).items():
            add(None,role,choice["reference"])
        for note in data.get("graphics_notes",[]):
            add(None,"Design",note)
        for t,why in data["review_source_seconds"]:
            add(t,"Check raw",why)
        for why in data.get("checks",{}).get("issues",[]):
            add(0,"Check edit",why)
        for t,end,why in data["removed_source_seconds"]:
            add(t,"Cut raw",f"Until {end:.2f}s   ·   {why}")
        for line in timeline["captions"]:
            add(line["frame"]/30,"Caption",line["text"],line)
        for title in timeline["titles"]:
            hidden="  ·  hidden by insert" if title.get("end")==title["frame"] else ""
            add(title["frame"]/30,"Headline",title["word"]+hidden,title)
        if timeline.get("lower_third"):
            item=timeline["lower_third"]
            add(item["frame"]/30,"Speaker",item["name"]+"   "+item["role"])
        for ev in timeline["events"]:
            add(ev["frame"]/30,"Transition",ev["kind"]+("  ·  covered" if ev.get("covered") else ""),ev)
        for s in timeline["cutaways"]:
            info=f"{s['asset']}  ·  {(s['end']-s['frame'])/30:.1f}s  ·  {s.get('placement','auto')}  ·  {s.get('reason','')}"
            add(s["frame"]/30,"B-roll",info,s)
        for h in data["story"]["hook_options"]:
            add(h["start"],"Hook raw",h["text"])
        for note in data["story"]["notes"]:
            add(0,"Suggestion",note)
        mix=data["style"]
        count=(f"{len(mix['measurements'])} of {mix['reference_count']} refs" if mix.get("reference_count") else "Template")
        self.summary.configure(text=f"{data['output_seconds']:.1f}s   /   {count}   /   {mix.get('look','classic').title()}   /   Select a caption, then + Insert")

    def edited(self,message):
        plan=self.data["timeline"]
        self.data.pop("checks",None)
        self.data["graphics_notes"]=[]
        art.arrange_graphics(plan,self.data["recipe"].get("speaker",""))
        self.review()
        self.status.configure(text=message+"   Save plan or preview to keep your changes.")

    def save(self):
        if not self.data:
            self.status.configure(text="Build or load a plan first.")
            return
        settings={k:v.get() for k,v in self.inputs.items()}
        try:
            plan=self.prepared(settings)
        except ValueError as e:
            self.status.configure(text=str(e))
            return
        path=filedialog.asksaveasfilename(initialdir=ROOT/"export",initialfile="my-edit.edit.json",
                   defaultextension=".edit.json",filetypes=[("Edit plan","*.edit.json")])
        if path:
            out=Path(path)
            if not out.name.endswith(".edit.json"):
                out=out.with_name(out.name+".edit.json")
                if out.exists():
                    messagebox.showerror("Save plan","Choose a new filename.")
                    return
            if Path(str(out)[:-10]+".mp4").exists():
                messagebox.showerror("Save plan","This name belongs to a rendered video. Choose a new name.")
                return
            plan.pop("checks",None)
            out.write_text(json.dumps(plan,indent=2,ensure_ascii=False),encoding="utf8")
            self.show(out)
            self.status.configure(text="Saved "+out.name)

    def cover(self):
        if self.video and self.video.with_suffix(".cover.jpg").is_file():
            os.startfile(self.video.with_suffix(".cover.jpg"))
        else:
            self.status.configure(text="Render a preview or final video to make a cover.")

    def insert(self,row=None):
        if row is None:
            row=next(iter(self.tree.selection()),None)
        cue=getattr(self,"rows",{}).get(row,{})
        if "text" not in cue and "asset" not in cue:
            self.status.configure(text="Select a caption or B-roll row in the plan first.")
            return
        plan=self.data["timeline"]
        frame=cue["frame"]
        old=next((s for s in plan["cutaways"] if s["frame"]<=frame<s["end"]),None)
        folder=Path(self.data["recipe"]["broll"])
        pop=tk.Toplevel(self.win,bg=BG)
        pop.title("Insert an image or clip")
        pop.transient(self.win)
        pop.grab_set()
        pop.bind("<Escape>",lambda e:pop.destroy())
        self.label(pop,f"Insert at {frame/30:.2f}s",15,TEXT,True).pack(anchor="w",padx=20,pady=(16,6))
        self.label(pop,"Keep the recorded voice. Overlapping inserts will be replaced.",10,MUTED).pack(anchor="w",padx=20)
        path=tk.StringVar(value=str(folder/old["asset"]) if old else "")
        length=tk.StringVar(value=str(round((old["end"]-frame)/30,3)) if old else "1.8")
        mode=tk.StringVar(value=old.get("placement","auto") if old else "auto")
        def browse():
            choice=filedialog.askopenfilename(parent=pop,initialdir=folder,title="Choose local media",
                       filetypes=[("Images and video","*.png *.jpg *.jpeg *.webp *.mp4 *.mov *.mkv *.webm *.avi *.m4v")])
            if choice:
                path.set(choice)
        row=self.panel(pop)
        row.pack(fill="x",padx=20,pady=12)
        self.entry(row,path,42).pack(side="left",ipady=5)
        tk.Button(row,text="Browse",command=browse).pack(side="right")
        row=self.panel(pop)
        row.pack(fill="x",padx=20)
        self.label(row,"Seconds",10,TEXT).pack(side="left")
        self.entry(row,length,7).pack(side="left",ipady=4,padx=10)
        ttk.Combobox(row,textvariable=mode,width=12,values=art.PLACEMENTS,state="readonly").pack(side="right")
        self.label(row,"Framing",10,TEXT).pack(side="right",padx=8)
        self.label(pop,"Frame shows the whole image. Fill crops to portrait.",10,MUTED).pack(anchor="w",padx=20,pady=(8,0))
        note="Other files will be copied to B-roll." if folder.resolve()==(ROOT/"B-roll").resolve() else "Choose a file already in "+str(folder)
        self.label(pop,note,9,MUTED).pack(anchor="w",padx=20)
        def apply():
            try:
                seconds=float(length.get())
                if not .5<=seconds<=15:
                    raise ValueError("Choose a length of 0.5 to 15 seconds.")
                source=Path(path.get()).resolve()
                if not source.is_file() or source.suffix.lower() not in (".png",".jpg",".jpeg",".webp",".mp4",".mov",".mkv",".webm",".avi",".m4v"):
                    raise ValueError("Choose an image or video first.")
                if folder.resolve()!=source.parent:
                    if folder.resolve()!=(ROOT/"B-roll").resolve():
                        raise ValueError("For this custom asset folder, choose a file already in the folder.")
                    with source.open("rb") as src,(folder/source.name).open("xb") as dst:
                        shutil.copyfileobj(src,dst)
                art.place(plan,frame,source.name,seconds,mode.get())
            except FileExistsError:
                messagebox.showerror("Insert","That filename already exists in B-roll. Select that file or rename your new one.",parent=pop)
                return
            except (OSError,ValueError) as e:
                messagebox.showerror("Insert",str(e),parent=pop)
                return
            pop.destroy()
            self.edited("Added "+source.name+".")
        def remove():
            plan["cutaways"].remove(old)
            pop.destroy()
            self.edited("Removed the insert.")
        row=self.panel(pop)
        row.pack(fill="x",padx=20,pady=18)
        if old:
            tk.Button(row,text="Remove",command=remove).pack(side="left")
        tk.Button(row,text="Apply insert",command=apply,bg=ACCENT,padx=12).pack(side="right")
        tk.Button(row,text="Cancel",command=pop.destroy).pack(side="right",padx=8)
        return pop

    def why(self):
        style=self.data.get("style",{}) if self.data else {}
        choices=style.get("sources",{})
        if not choices:
            self.status.configure(text=style.get("look_reason","Build a new Auto Mix plan to see the reference choices."))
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
        if style.get("look_reason"):
            box.insert("end",style["look"].title()+"   /   "+style["look_reason"]+"\n","note")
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
        if "asset" in line:
            return self.insert(row)
        if "word" in line:
            text=simpledialog.askstring("Behind the speaker","Short headline, up to 20 characters",initialvalue=line["word"])
            if text and 0<len(text.strip())<=20:
                line.update(word=text.strip(),custom=True)
                self.edited("Headline changed.")
            return
        if "kind" in line:
            new=simpledialog.askstring("Transition","Choose push, rack, whip, wipe, match or none",initialvalue=line["kind"])
            if new in {"match","rack","wipe","push","whip","none"}:
                line["kind"]=new
                self.edited("Transition changed.")
            return
        text=simpledialog.askstring("Edit caption","Wording for the next render",initialvalue=line["text"])
        if text and text.strip():
            line["text"]=text.strip()
            for title in self.data["timeline"]["titles"]:
                if not title.get("custom") and title.get("caption_frame",title["frame"])==line["frame"] and title["word"].casefold() not in text.casefold():
                    title["word"]=max(text.strip().split(),key=len).strip(".,?!").upper()
            self.edited("Caption changed.")

    def like(self):
        if self.report:
            favorite(self.report)
            self.status.configure(text="Style saved locally. Select learned pace for future edits.")

    def play(self):
        if self.video and self.video.is_file():
            os.startfile(self.video)
        else:
            self.status.configure(text="Render a preview first.")

    def prepared(self,settings):
        changed={k for k in settings if settings[k]!=self.settings[k]}
        if changed-{"look","speaker"}:
            raise ValueError("Source or timing settings changed. Restore the original settings or build a new plan.")
        data=deepcopy(self.data)
        if changed:
            for k in ("look","speaker"):
                if k in changed:
                    art.override(data,k,settings[k])
            data.pop("checks",None)
            try:
                art.arrange_graphics(data["timeline"],data["recipe"].get("speaker",""))
            except SystemExit as e:
                raise ValueError(str(e)) from e
        return data

    def command(self,mode):
        args=[sys.executable,"-u",str(ROOT/"engine.py"),"edit","--name",mode]
        settings={k:v.get() for k,v in self.inputs.items()}
        if mode!="plan" and self.data:
            plan=self.prepared(settings)
            path=ROOT/".studio"/f"review-{os.getpid()}.json"
            path.parent.mkdir(exist_ok=True)
            path.write_text(json.dumps(plan,ensure_ascii=False),encoding="utf8")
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
        self.running_settings={k:v.get() for k,v in self.inputs.items()}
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
                    self.settings=self.running_settings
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
        sys.exit(studio.exit_code)
