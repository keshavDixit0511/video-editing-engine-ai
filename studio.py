"""A local desktop review screen. No server, cloud sign-in or uploads."""
import json
import os
from pathlib import Path
import queue
import shutil
import art_direction as art
import render_clock
import timeline_tools
import projects
import short_type
import creative
import studio_update as updates
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog

from PIL import Image,ImageTk
from decisions import favorite

ROOT=Path(__file__).resolve().parent
BG="#11131b"
PANEL="#1c1f2c"
FIELD="#2a2f42"
TEXT="#f6f5fc"
MUTED="#b0b6cc"
ACCENT="#b8a4ff"
MINT="#76dfcd"
PEACH="#ffbf93"


def export_message(data):
    return {"saved":"Exported. Reel and template saved in Studio edits.",
            "pending review":"Exported. Review flags first, then use Save favorite to approve for Auto Mix.",
            "failed":"Exported. Reference copy failed. Check the export log."}.get(
                data.get("archive_status"),"Exported without a reference copy.")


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
        self.studio.dirty=False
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
        stable=tk.BooleanVar(value=self.updater.stable.exists())
        def channel():
            try:
                if self.checking:
                    raise updates.UpdateError("Wait for the current check to finish.")
                self.updater.select_channel(stable.get())
                self.summary.set("Stable only. Updates wait for a published stable build." if stable.get() else "Preview updates from main enabled.")
            except (OSError,updates.UpdateError) as error:
                stable.set(self.updater.stable.exists())
                self.summary.set(str(error))
        tk.Checkbutton(pop,text="Stable releases only (wait for the stable branch)",variable=stable,
            command=channel,bg=BG,fg=TEXT,selectcolor=PANEL,activebackground=BG,
            activeforeground=ACCENT).pack(anchor="w",padx=16)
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
        win.title("Reels Studio 3.2 Preview   /   Auto Mix")
        win.configure(bg=BG)
        win.geometry(f"{min(1170,win.winfo_screenwidth()-50)}x{min(800,win.winfo_screenheight()-96)}")
        win.minsize(900,615)
        win.option_add("*Font","{Segoe UI} 10")
        style=ttk.Style()
        style.theme_use("clam")
        style.configure(".",bordercolor=FIELD,lightcolor=FIELD,darkcolor=FIELD,focuscolor=ACCENT)
        style.configure("TCombobox",fieldbackground=FIELD,foreground=TEXT,arrowcolor=ACCENT,background=FIELD,
                        padding=3,bordercolor=FIELD,lightcolor=FIELD,darkcolor=FIELD)
        style.map("TCombobox",bordercolor=[("focus",ACCENT)],arrowcolor=[("active",TEXT)])
        style.map("TCombobox",fieldbackground=[("readonly",FIELD)],foreground=[("readonly",TEXT)])
        style.configure("Treeview",rowheight=29,fieldbackground=PANEL,background=PANEL,
                        foreground=TEXT,borderwidth=0,font=("Segoe UI",10))
        style.configure("Treeview.Heading",background="#273142",foreground=MUTED,font=("Segoe UI",9,"bold"))
        style.map("Treeview",background=[("selected","#514571")],foreground=[("selected",TEXT)])
        style.configure("Vertical.TScrollbar",background=FIELD,troughcolor=PANEL,borderwidth=0,arrowcolor=MUTED,arrowsize=12)
        style.configure("Treeview.Heading",padding=(4,6),borderwidth=0)
        style.map("Treeview.Heading",background=[("active",FIELD)])
        style.configure("Horizontal.TProgressbar",background=ACCENT,troughcolor="#293447",thickness=3,borderwidth=0)
        self.queue=queue.Queue()
        self.busy=False
        self.dirty=False
        self.report=None
        self.video=None
        self.data=None
        self.preview_cache={}
        self.editor=timeline_tools.Timeline(self,ROOT)
        self.inputs={}
        self.buttons=[]
        def panel(parent,bg=BG):
            return tk.Frame(parent,bg=bg)
        self.panel=panel
        bar=panel(win)
        bar.pack(fill="x",padx=20,pady=12)
        logo=tk.Canvas(bar,width=36,height=34,bg=BG,highlightthickness=0)
        logo.pack(side="left",padx=(0,7))
        for x,y,c in [(1,5,MINT),(9,2,ACCENT)]:
            logo.create_polygon(x,y,x+8,y,x+25,y+13,x+8,y+26,x,y+26,x+16,y+13,fill=c)
        self.label(bar,"Reels Studio",16,TEXT,True).pack(side="left")
        if updates.managed(ROOT) and "--check" not in sys.argv:
            self.updates=UpdatePanel(self,bar)
        for title,fn in [("Open exports",lambda:os.startfile(ROOT/"export")),
                         ("References",lambda:os.startfile(ROOT/"style reference")),
                         ("B-roll",lambda:os.startfile(ROOT/"B-roll")),
                         ("Batch",lambda:self.run('batch')),
                         ("Load edit",self.load)]:
            self.button(bar,title,fn).pack(side="right",padx=(6,0))
        if (ROOT/"Auto Mix Guide.html").is_file():
            self.button(bar,"Guide",lambda:os.startfile(ROOT/"Auto Mix Guide.html")).pack(side="right",padx=2)
        action=panel(win)
        action.pack(side="bottom",fill="x",padx=20,pady=(10,13))
        meter=panel(action,FIELD)
        meter.configure(height=3)
        meter.pack(fill="x",pady=(0,9))
        self.progress=ttk.Progressbar(meter,mode="indeterminate")
        self.pause_path=ROOT/".work"/f"pause-{os.getpid()}"
        self.pause_button=tk.Button(action,text="Pause",command=self.toggle_pause,bg=FIELD,fg=MINT,bd=0,padx=9,pady=7)
        self.steps={}
        for name,title in [("render","Export video"),("preview","Preview"),("plan","Build plan")]:
            btn=self.button(action,title,lambda mode=name:self.run(mode),name=="plan")
            btn.configure(padx=18,pady=8)
            btn.pack(side="right",padx=(8,0))
            self.steps[name]=btn
        self.status=self.label(action,"Select a recording or build from the newest file in raw videos.",10,MUTED)
        self.status.configure(justify="left",height=2)
        self.status.pack(side="left",fill="x",expand=True)
        self.status.bind("<Configure>",lambda e:self.status.configure(wraplength=max(100,e.width-10)))
        main=panel(win)
        main.pack(fill="both",expand=True,padx=20)
        sidebar=panel(main,PANEL)
        sidebar.pack(side="left",fill="y",padx=(0,12))
        tabs=panel(sidebar,PANEL)
        tabs.pack(fill="x",padx=14,pady=(14,5))
        canvas=tk.Canvas(sidebar,bg=PANEL,bd=0,highlightthickness=0,width=312)
        scroll=ttk.Scrollbar(sidebar,command=canvas.yview)
        canvas.configure(yscrollcommand=scroll.set)
        canvas.pack(side="left",fill="y")
        left=panel(canvas,PANEL)
        canvas.create_window((0,0),anchor="nw",window=left,width=312)
        def resize(event):
            height=left.winfo_reqheight()
            canvas.configure(scrollregion=(0,0,312,height))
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
        setup,details=panel(left,PANEL),panel(left,PANEL)
        def switch(page):
            for i,section in enumerate((setup,details)):
                section.pack_forget()
                tab_buttons[i].configure(bg=FIELD if i==page else PANEL,fg=ACCENT if i==page else MUTED)
            (setup,details)[page].pack(fill="x")
            canvas.yview_moveto(0)
        tab_buttons=[]
        for i,title in enumerate(("Media & style","Fine tune")):
            b=self.button(tabs,title,lambda i=i:switch(i))
            b.pack(side="left",fill="x",expand=True)
            tab_buttons.append(b)
        switch(0)
        def section(parent,title):
            self.label(parent,title,12,TEXT,True).pack(anchor="w",padx=16,pady=(16,6))
        section(setup,"Source files")
        self.sources={}
        for key,folder,title in [("take","raw videos","Take"),("ref","style reference","Refs"),("music","Music","Music")]:
            row=panel(setup,FIELD)
            row.pack(fill="x",padx=16,pady=4)
            self.inputs[key]=tk.StringVar()
            pick=self.button(row,title,lambda k=key,f=folder:self.pick(k,f))
            pick.configure(fg=ACCENT,width=6,padx=2,pady=9,anchor="w")
            pick.pack(side="left",padx=(8,0))
            clear=self.button(row,"×",lambda k=key:self.inputs[k].set(""))
            clear.configure(padx=6,fg=MUTED)
            clear.pack(side="right")
            name=self.button(row,"",pick.invoke)
            name.configure(width=1,anchor="w",font=("Segoe UI",9),padx=0,fg=TEXT)
            name.pack(side="left",fill="x",expand=True)
            self.sources[key]=(name,clear)
            self.inputs[key].trace_add("write",self.source_changed)
        hint=self.mode_hint=self.label(setup,"",9,MUTED)
        hint.configure(wraplength=278,justify="left")
        hint.pack(anchor="w",padx=16,pady=(5,2))
        section(setup,"Editing style")
        section(details,"Timing & text")
        for title,key,value,choices in [
            ("Style","look","auto",art.LOOKS),
            ("Pace","pace","balanced",["balanced","energetic","quiet","learned"]),
            ("Language","language","auto",["auto","en","hi"]),
            ("Content","preset","auto",["auto",*creative.PROFILES]),
            ("Caption font","font","auto",["auto",*creative.FONTS]),
            ("Text motion","motion","auto",["auto",*creative.MOTIONS]),
            ("Color","grade","auto",["auto",*creative.GRADES]),
            ("Flowers","flowers","auto",["auto","on","off"]),
            ("Template mode","template-mode","preserve",["preserve","merge","replace"]),
            ("Caption area","platform","auto",["auto","reels","shorts","tiktok"]),
            ("Export FPS","fps","30",["source","24","25","30","50","60","90","120"]),
            ("Width (px)","width","1080",["720","1080","1440","2160"]),
            ("Start (s)","start","0",None),("Max length (s)","seconds","60",None),
            ("Name | Role","speaker","",None),("Remove (s)","remove","",None),("Word fixes","fix","",None)]:
            row=panel(setup if key in ("look","pace","language") else details,PANEL)
            row.pack(fill="x",padx=16,pady=5)
            self.label(row,title,10,TEXT).pack(side="left")
            var=self.inputs[key]=tk.StringVar(value=value)
            ctl=(ttk.Combobox(row,textvariable=var,values=choices,width=15,state="readonly")
                 if choices else self.entry(row,var,16))
            ctl.pack(side="right",ipady=4)
        self.label(details,"Remove     4-6, 10-12\nWord fixes     drill=reel",9,MUTED).pack(anchor="w",padx=16,pady=4)
        self.inputs["fps"].trace_add("write",self.fps_changed)
        self.button(details,"Projects and revisions",lambda:projects.manage(self,ROOT)).pack(fill="x",padx=16,pady=4)
        self.button(details,"Compare 3 paces",lambda:self.run("variations")).pack(fill="x",padx=16,pady=4)
        section(details,"Editing options")
        toggles=panel(details,PANEL)
        toggles.pack(fill="x",padx=12,pady=6)
        for i,(k,title) in enumerate([("best","Find opening"),("tight","Trim fillers"),("sfx","Sound effects"),
                            ("no-broll","Skip B-roll"),("no-titles","Hide titles"),("mute","No music"),
                            ("interpolate","Smooth FPS"),("ramp","B-roll ramp"),("model-free","Skip models"),
                            ("benchmark-gpu","Test GPU"),("stabilize","Stabilize"),("polish","Auto polish"),("preserve-speech","Flower speech")]):
            v=self.inputs[k]=tk.BooleanVar()
            tk.Checkbutton(toggles,text=title,variable=v,bg=PANEL,fg=TEXT,activebackground=PANEL,
                    activeforeground=ACCENT,selectcolor=BG).grid(row=i//2,column=i%2,sticky="w",pady=4)
        self.label(details,"Skip models uses a center crop and text\nfrom a matching .srt beside your video.\nUse Frames to protect the speaker.",9,MUTED).pack(anchor="w",padx=16,pady=4)
        self.inputs["blueprint"]=tk.BooleanVar()
        for key in ("look","flowers","preset"):
            self.inputs[key].trace_add("write",self.source_changed)
        self.proxy=tk.BooleanVar()
        tk.Checkbutton(details,text="Cache lossless preview source",variable=self.proxy,bg=PANEL,fg=TEXT,
                       activebackground=PANEL,activeforeground=ACCENT,selectcolor=BG).pack(anchor="w",padx=12,pady=3)
        self.precise=tk.BooleanVar()
        tk.Checkbutton(details,text="Preview at export FPS",variable=self.precise,bg=PANEL,fg=TEXT,
                       activebackground=PANEL,activeforeground=ACCENT,selectcolor=BG).pack(anchor="w",padx=12,pady=3)
        self.label(details,"Preview uses 540p. Higher resolutions\nuse more memory and render time.",9,MUTED).pack(anchor="w",padx=16,pady=8)
        right=panel(main,PANEL)
        right.pack(side="left",expand=True,fill="both")
        self.defaults=self.current_settings()
        for var in self.inputs.values():
            var.trace_add("write",self.settings_changed)
        self.home=panel(right,PANEL)
        self.home.pack(fill="both",expand=True)
        self.poster_request=0
        self.welcome()
        self.source_changed()
        self.workspace=panel(right,PANEL)
        right=self.workspace
        header=panel(right,PANEL)
        header.pack(fill="x",padx=14,pady=(12,4))
        self.label(header,"Review",11,TEXT,True).pack(side="left")
        self.button(header,"New reel",self.new_reel).pack(side="left",padx=4)
        import style_layout
        self.button(header,"Template",lambda:style_layout.edit(self)).pack(side="left")
        self.why_button=self.button(header,"Why these?",self.why)
        self.why_button.configure(fg=MINT)
        self.why_button.pack(side="right")
        self.button(header,"+ Insert",self.insert,True).pack(side="right",padx=6)
        self.button(header,"Save plan",self.save).pack(side="right")
        summary_row=panel(right,PANEL)
        summary_row.pack(fill="x",padx=14)
        self.summary=self.label(summary_row,"",10,MUTED)
        self.summary.pack(side="left")
        controls=panel(right,PANEL)
        controls.pack(fill="x",padx=14,pady=(5,0))
        for title,fn in [("Tracks",self.open_tracks),("Library",self.open_styles),("Undo",self.editor.undo),("Redo",lambda:self.editor.undo(True)),
                         ("+ Text",self.editor.add_text),("Art",self.editor.art),("FX",self.editor.effect),("Zoom",self.editor.zoom_key),("−",lambda:self.editor.magnify(.5)),
                         ("+",lambda:self.editor.magnify(2)),("Recover",self.editor.recover)]:
            button=self.button(controls,title,fn)
            button.configure(padx=4,font=("Segoe UI",9))
            button.pack(side="left",padx=(0,4))
        self.cursor=self.label(summary_row,"",9,MINT)
        self.cursor.pack(side="right")
        self.timeline=tk.Canvas(right,height=113,bg=BG,bd=0,highlightthickness=0)
        self.timeline.pack(fill="x",padx=14,pady=(10,7))
        self.timeline.bind("<Configure>",self.draw_timeline)
        self.timeline.bind("<Button-1>",lambda e:None if self.editor.drag else self.editor.seek(e))
        self.timeline.bind("<ButtonRelease-1>",self.editor.end)
        win.bind("<Control-z>",lambda e:self.editor.undo())
        win.bind("<Control-y>",lambda e:self.editor.undo(True))
        self.treebar=panel(right,PANEL)
        self.treebar.pack(fill="x",padx=14,pady=(0,6))
        self.track=tk.StringVar(value="All tracks")
        self.filter_box=ttk.Combobox(self.treebar,textvariable=self.track,state="readonly",width=13)
        self.filter_box.pack(side="left",ipady=3)
        self.filter_box.bind("<<ComboboxSelected>>",lambda e:self.filter_rows())
        for title,fn in [("Frames",self.frame_review),("Save favorite",self.like),("Cover",self.cover),("Play video",self.play)]:
            self.button(self.treebar,title,fn).pack(side="right",padx=(5,0))
        self.sheet=tk.Label(right,bg=PANEL,bd=0)
        self.sheet.pack(pady=1)
        frame=panel(right,PANEL)
        frame.pack(fill="both",expand=True,padx=12,pady=(0,10))
        self.tree=ttk.Treeview(frame,columns=("time","kind","info"),show="headings",height=8)
        for key,label,width in [("time","Seconds",78),("kind","Track",105),("info","Decision",180)]:
            self.tree.heading(key,text=label,anchor="w")
            self.tree.column(key,width=width,minwidth=55,stretch=(key=="info"))
        scrollbar=ttk.Scrollbar(frame,command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right",fill="y")
        self.tree.pack(side="left",expand=True,fill="both")
        self.tree.bind("<Double-1>",self.change)
        self.tree.bind("<<TreeviewSelect>>",self.draw_timeline)
        self.tree.bind("<ButtonRelease-1>",lambda e:self.status.configure(text=self.tree.set(self.tree.focus(),"info")) if self.tree.focus() and not self.busy else None)
        self.tree.bind("<Delete>",self.remove_selected)
        self.tree.bind("<Return>",lambda e:self.change(None))
        self.tree.tag_configure("Caption",foreground="#d3c8ff")
        self.tree.tag_configure("Transition",foreground=MINT)
        self.tree.tag_configure("B-roll",foreground=PEACH)
        self.tree.tag_configure("stripe",background="#222636")
        self.show_setup=lambda:switch(0)
        self.win.bind("<Control-o>",lambda e:None if self.busy else self.load())
        self.win.bind("<Control-s>",lambda e:None if self.busy else self.save())
        self.win.after(120,self.poll)
        self.win.protocol("WM_DELETE_WINDOW",self.close)

    def current_settings(self):
        return {key:value.get() for key,value in self.inputs.items()}

    def new_reel(self):
        if self.busy or not messagebox.askokcancel("New reel","Return to the start screen? Unsaved changes will be lost."):
            return
        self.dirty=False
        self.data=self.video=self.report=None
        self.precise.set(False)
        for key,value in self.defaults.items():
            self.inputs[key].set(value)
        self.workspace.pack_forget()
        self.show_setup()
        for child in self.home.winfo_children():
            child.destroy()
        self.home.pack(fill="both",expand=True)
        self.welcome()
        self.source_changed()
        self.highlight_step("plan")
        self.status.configure(text="Choose your next recording.")

    def highlight_step(self,step):
        for mode,b in self.steps.items():
            b.configure(bg=ACCENT if mode==step else FIELD,fg=BG if mode==step else TEXT)

    def welcome(self):
        p=self.home
        recent=sorted((ROOT/"export").glob("*.edit.json"),key=lambda path:path.stat().st_mtime,reverse=True)[:3]
        if self.editor.path.is_file():
            recent=[self.editor.path,*recent[:2]]
        pending=ROOT/".studio"/"Resume export.edit.json"
        if pending.is_file():
            recent=[pending,*recent[:2]]
        if recent:
            shelf=self.panel(p,PANEL)
            shelf.pack(side="bottom",fill="x",padx=20,pady=(5,18))
            self.label(shelf,"Recent edits",11,TEXT,True).pack(anchor="w",pady=(0,8))
            row=self.panel(shelf,PANEL)
            row.pack(fill="x")
            for i,path in enumerate(recent):
                row.columnconfigure(i,weight=1,uniform="recent")
                b=self.button(row,path.name[:-10],lambda f=path:self.load(f))
                b.configure(width=1,anchor="w",font=("Segoe UI",9),pady=8)
                b.grid(row=0,column=i,sticky="ew",padx=(0,5))
                b.bind("<Configure>",lambda e,t=path.name[:-10]:self.recent_title(e,t))
                jpg=path.with_name(path.name[:-10]+".cover.jpg")
                if jpg.is_file():
                    try:
                        with Image.open(jpg) as im:
                            im.thumbnail((36,52))
                            b.photo=ImageTk.PhotoImage(im)
                        b.configure(image=b.photo,compound="left",text="   "+b["text"],height=50,pady=3)
                    except OSError:
                        pass
        center=self.panel(p,PANEL)
        center.pack(expand=True)
        artboard=tk.Canvas(center,width=320,height=172,highlightthickness=0,bg=PANEL)
        artboard.pack()
        self.artboard=artboard
        # Three staggered portrait frames for picture, sound and titles.
        artboard.create_polygon(37,37,116,21,140,141,61,157,fill="#475975")
        artboard.create_polygon(44,42,111,29,132,136,65,149,fill="#243950")
        for i in range(18):
            x=57+i*3
            y=98-i*.6
            a=(4,8,16,9,14,25,19,11,17,31,26,15,6,11,15,6,3,7)[i]
            artboard.create_line(x-a*.19,y-a,x+a*.19,y+a,fill=MINT,width=2)
        artboard.create_polygon(204,21,283,37,259,157,180,141,fill="#705796")
        artboard.create_polygon(209,29,276,42,255,149,188,136,fill="#493863")
        artboard.create_text(236,86,text="Aa",angle=-11,font=("Georgia",25,"bold"),fill="#ebd3ff")
        artboard.create_rectangle(110,5,210,165,fill=PANEL,outline=PANEL,width=5)
        artboard.create_rectangle(113,8,207,162,fill="#ffb88c",outline="")
        artboard.create_oval(135,32,185,82,fill="#ffebbc",outline="")
        for color,points in [("#df746e",(113,75,137,55,177,95,207,63)),
                             ("#805181",(113,104,158,72,185,98,207,86)),
                             ("#483874",(113,120,137,103,166,123,207,92)),
                             ("#302952",(113,137,167,114,207,139))]:
            artboard.create_polygon(*points,207,162,113,162,fill=color)
        artboard.create_polygon(151,71,151,99,174,85,fill="white")
        self.headline=self.label(center,"Start a new reel",21,TEXT,True)
        self.headline.pack(pady=(12,0))
        self.intro=self.label(center,"Choose a recording. Auto Mix will plan your cuts and captions.",10,MUTED)
        self.intro.pack(pady=(2,15))
        self.begin=self.button(center,"Choose recording",self.begin_edit,True)
        self.begin.configure(padx=22,pady=9)
        self.begin.pack()

    def recent_title(self,event,title):
        button=event.widget
        space=event.width-24
        prefix=""
        if hasattr(button,"photo"):
            space-=button.photo.width()
            prefix="   "
        def measure(s):
            return int(button.tk.call("font","measure",button["font"],prefix+s))
        text=title
        if measure(title)>space:
            while len(text)>1 and measure(text+"…")>space:
                text=text[:-1]
            text+="…"
        if button["text"]!=prefix+text:
            button.configure(text=prefix+text)

    def begin_edit(self):
        if self.inputs["take"].get():
            self.run("plan")
        else:
            self.pick("take","raw videos")

    def source_changed(self,*args):
        refs=self.inputs["ref"].get()
        selected=self.inputs["look"].get()!="auto" or self.inputs["preset"].get()!="auto" or self.inputs["flowers"].get()=="on"
        self.mode_hint.configure(text="Style only. References are inactive." if selected else
            "Auto Mix uses only the selected references." if "|" in refs else
            "Single reference. Only this clip guides the edit." if refs else "Auto Mix searches your reference library.")
        for k,default in [("take","Newest recording"),("ref","Auto Mix"),("music","Automatic")]:
            value=self.inputs[k].get()
            name,clear=self.sources[k]
            title=Path(value).name if value else default
            if k=="ref" and "|" in value:
                title=f"{len(value.split('|'))} references"
            name.configure(text=title if len(title)<23 else title[:14]+"…"+title[-7:])
            clear.configure(text="×" if value else "+",command=(lambda k=k:self.inputs[k].set("")) if value else name.invoke)
        path=self.inputs["take"].get()
        take=Path(path).name
        if getattr(self,"last_take",None)!=path:
            self.last_take=path
            self.poster_request+=1
            self.artboard.delete("poster")
            if path and not self.data and not getattr(self,"loading",False):
                self.poster(path,self.poster_request)
        self.begin.configure(text="Build plan" if take else "Choose recording")
        self.headline.configure(text="Ready to edit" if take else "Start a new reel")
        self.intro.configure(text=(take if len(take)<52 else take[:30]+"…"+take[-18:]) or
                             "Choose a recording. Auto Mix will plan your cuts and captions.")

    def poster(self,path,request):
        # Decode only the chosen local recording, off Tk's event loop.
        def worker():
            try:
                if not Path(path).is_file():
                    return
                result=subprocess.run(["ffmpeg","-loglevel","error","-nostdin","-ss","0.1","-i",path,
                                       "-frames:v","1","-vf","scale=316:168:force_original_aspect_ratio=decrease",
                                       "-f","image2pipe","-vcodec","png","-"],
                                      capture_output=True,timeout=10,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
                if result.returncode==0 and result.stdout:
                    self.queue.put(("poster",request,result.stdout))
            except (OSError,subprocess.TimeoutExpired):
                pass
        threading.Thread(target=worker,daemon=True).start()

    def filter_rows(self,select=None):
        kind=self.track.get()
        for row in self.all_rows:
            if kind=="All tracks" or self.tree.set(row,"kind")==kind:
                self.tree.move(row,"","end")
            else:
                self.tree.detach(row)
        if select:
            self.tree.selection_set(select)
            self.tree.focus(select)
            self.tree.see(select)
        else:
            self.tree.selection_remove(*self.tree.selection())
            self.tree.yview_moveto(0)
        self.draw_timeline()

    def draw_timeline(self,event=None):
        if not self.data or not hasattr(self,"rows"):
            return
        c=self.timeline
        c.delete("all")
        width=max(10,c.winfo_width()-108)
        duration=max(.01,self.data["output_seconds"])
        left=self.editor.left
        duration/=self.editor.zoom
        self.cursor.configure(text=f"{self.editor.position:.3f}s   {self.editor.zoom:g}×")
        def at(frame):
            return 82+round(min(1,max(0,(render_clock.shifted(self.data["timeline"],frame)/30-left)/duration))*width)
        for i in range(6):
            x=82+width*i/5
            c.create_text(x,12,text=f"{left+duration*i/5:.2f}s",font=("Segoe UI",8),fill=MUTED)
            c.create_line(x,23,x,86,fill=FIELD)
        for i,(title,color) in enumerate([("Caption",ACCENT),("Graphics",MINT),("B-roll",PEACH)]):
            c.create_text(10,32+i*21,text=title,font=("Segoe UI",9),fill=color,anchor="w")
        for row,item in self.rows.items():
            lane={"Caption":0,"B-roll":2}.get(self.tree.set(row,"kind"),1)
            x=at(item["frame"])
            end=at(item.get("end",item["frame"]+3))
            if end<=82 or x>=82+width:
                continue
            y=25+21*lane
            clip=c.create_rectangle(x,y,max(x+3,end-2),y+14,fill=(ACCENT,MINT,PEACH)[lane],
                                    outline=TEXT if row in self.tree.selection() else "",width=2)
            c.tag_bind(clip,"<Enter>",lambda e:c.configure(cursor="hand2"))
            c.tag_bind(clip,"<Leave>",lambda e:c.configure(cursor=""))
            c.tag_bind(clip,"<Button-1>",lambda e,r=row:self.editor.begin(e,r))
        c.create_text(10,98,text="Audio",font=("Segoe UI",9),fill=MUTED,anchor="w")
        plan=self.data["timeline"]
        points=[]
        peaks=plan.get("waveform",[])
        for px in range(0,width,3):
            t=render_clock.original(plan,left+duration*px/width)
            amp=peaks[int(t)] if 0<=int(t)<len(peaks) else 0
            points.extend([82+px,98-amp,82+px,98+amp])
        c.create_line(*points,fill="#7298ba")
        x=82+width*(self.editor.position-left)/duration
        if 82<=x<=82+width:
            c.create_line(x,21,x,112,fill=TEXT,width=2)

    def jump(self,row):
        self.track.set("All tracks")
        self.filter_rows(row)
        self.status.configure(text="Double-click the selected row to edit it.")

    def label(self,p,text,size,fg,bold=False):
        return tk.Label(p,text=text,font=("Segoe UI",size,"bold" if bold else "normal"),
                        bg=p["bg"],fg=fg,anchor="w")

    def button(self,p,title,cmd,accent=False):
        b=tk.Button(p,text=title,command=cmd,bg=ACCENT if accent else FIELD,
             fg=BG if accent else TEXT,padx=10,pady=5,relief="flat",cursor="hand2",bd=0,
             font=("Segoe UI Semibold",10),activebackground="#e1d8ff",activeforeground=BG)
        b.bind("<Enter>",lambda e:b.configure(state="active") if b["state"]!="disabled" else None)
        b.bind("<Leave>",lambda e:b.configure(state="normal") if b["state"]!="disabled" else None)
        self.buttons.append(b)
        b.bind("<Destroy>",lambda e:self.buttons.remove(b) if b in self.buttons else None)
        return b

    def entry(self,p,var,width):
        return tk.Entry(p,textvariable=var,bg="#293447",fg=TEXT,insertbackground=TEXT,
                        width=width,relief="flat",highlightthickness=1,highlightbackground="#36445a")

    def pick(self,key,folder):
        if key=="ref":
            paths=filedialog.askopenfilenames(initialdir=ROOT/folder,title="Choose one for Frame Blueprint or multiple for Auto Mix",
                                             filetypes=[("Videos","*.mp4 *.mov *.webm *.mkv *.avi *.m4v *.mts")])
            if paths:
                self.inputs[key].set("|".join(paths))
                self.status.configure(text=self.mode_hint.cget("text"))
            return
        name=filedialog.askopenfilename(initialdir=ROOT/folder)
        if name:
            self.inputs[key].set(name)
            if key=="take":
                self.status.configure(text="Choose Refs for specific references, or leave Auto Mix on and build your plan.")

    def settings_changed(self,*args):
        if not self.data or getattr(self,"loading",False) or not hasattr(self,"settings"):
            return
        self.dirty=True
        self.preview_stamp=None
        self.status.configure(text=self.editor.record())

    def restore_controls(self,state):
        self.loading=True
        try:
            self.settings=state["base"]
            for key,value in state["values"].items():
                if key in self.inputs:
                    self.inputs[key].set(value)
        finally:
            self.loading=False

    def replace_allowed(self):
        changed=self.dirty or (self.data is not None and self.current_settings()!=self.settings)
        return not changed or messagebox.askokcancel("Unsaved changes","Discard unsaved timeline and setting changes?")

    def load(self,path=None):
        path=path or filedialog.askopenfilename(initialdir=ROOT/"export",filetypes=[("Edit plan","*.edit.json")])
        if path and self.replace_allowed():
            try:
                self.loading=True
                self.show(Path(path),loaded=True)
            except (OSError,ValueError,KeyError):
                messagebox.showerror("Edit report","Select a current Reels Studio plan.")
            finally:
                self.loading=False

    def show(self,path,loaded=False):
        data=projects.resolve(json.loads(path.read_text(encoding="utf8")),path,recover=True)
        draft=data.pop("_draft",None)
        projects.identify(data)
        if loaded:
            recipe=data["recipe"]
            for key in ("ramp","interpolate","benchmark-gpu","stabilize"):
                self.inputs[key].set(data["timeline"].get(key,False))
            self.inputs["platform"].set(data["timeline"].get("platform","auto"))
            self.inputs["fps"].set(data["timeline"].get("export_fps","30"))
            self.inputs["width"].set(data["timeline"].get("export_width",1080))
            for k in ("take","start","seconds","speaker"):
                self.inputs[k].set(recipe.get(k,""))
            self.inputs["look"].set(recipe.get("controls",{}).get("look","auto"))
            self.inputs["music"].set(recipe.get("music") or "")
            self.inputs["mute"].set(not recipe.get("music"))
            self.inputs["sfx"].set(recipe.get("sfx",False))
            self.inputs["ref"].set("|".join(recipe.get("refs",[])))
            for k,default in (("flowers","auto"),("preset","auto"),("font","auto"),("motion","auto"),("grade","auto"),
                              ("language","auto"),("pace","balanced"),("remove",""),("fix",""),
                              ("model-free",False),("preserve-speech",False),("polish",False),("blueprint",False),("no-broll",False),("no-titles",False),("tight",False),("best",False)):
                self.inputs[k].set(recipe.get("controls",{}).get(k,default))
            self.status.configure(text="Loaded "+path.name+"   /   Select a caption or double-click a row to edit.")
        self.home.pack_forget()
        self.workspace.pack(fill="both",expand=True)
        self.data,self.report=data,path
        self.settings=self.current_settings()
        if draft:
            self.restore_controls(draft)
        if loaded or not getattr(self,'reuse_history',False):
            self.editor.reset()
        else:
            self.editor.last=self.editor.snapshot()
        self.dirty=bool(draft)
        self.review()
        if draft:
            self.fps_changed()
        absent=projects.missing(data)
        if absent:
            self.status.configure(text=f"{len(absent)} missing file(s). Open Projects and revisions to relink.")
        base=str(path)[:-len(".edit.json")]
        self.video=Path(base+".mp4")
        self.preview_stamp=None
        self.highlight_step("render" if self.video.is_file() else "preview")
        jpg=Path(base+".review.jpg")
        if jpg.is_file():
            with Image.open(jpg) as im:
                im.thumbnail((max(380,self.tree.winfo_width()-20),88))
                self.img=ImageTk.PhotoImage(im)
            self.sheet.configure(image=self.img)

    def review(self):
        data=self.data
        timeline=data["timeline"]
        self.video=None
        self.highlight_step("preview")
        self.sheet.configure(image="")
        self.tree.delete(*getattr(self,"all_rows",()))
        self.all_rows=[]
        self.rows={}
        def add(t,kind,text,item=None):
            row=self.tree.insert("","end",values=("" if t is None else f"{t:.2f}",kind,text),tags=(kind,"stripe" if len(self.all_rows)%2 else "plain"))
            self.all_rows.append(row)
            if item is not None:
                self.rows[row]=item
        for role,choice in data["style"].get("sources",{}).items():
            add(None,role,choice["reference"])
        if "rhythm_review" in timeline:
            rhythm=timeline["rhythm_review"]
            for choice in rhythm["choices"]:
                if choice.get("same_as"):
                    add(None,"Pacing",f"{choice['name']} matches {choice['same_as']} for this take")
                    continue
                add(None,"Pacing",f"{choice['name']} {'(selected)' if rhythm['selected']==choice['name'] else ''} · {choice['score']} points · {choice['aligned']} accents · {choice['busy']} busy moments")
        if timeline.get("render_rate"):
            add(None,"Design",f"Export {timeline['export_width']} px at {timeline['export_fps']} FPS")
        for note in data.get("graphics_notes",[]):
            add(None,"Design",note)
        for t,why in data["review_source_seconds"]:
            add(t,"Check raw",why)
        checks=data.get("checks",{})
        if checks.get("reused_video"):
            add(None,"Design","Reused verified video frames and rebuilt audio.")
        if checks.get("full_decode"):
            add(None,"Design",f"Decoded all frames · {checks['fps']:.3f} fps · audio duration difference {checks['duration_difference_ms']} ms")
            if checks.get("source_frames_checked"):
                add(None,"Design",f"Validated {checks['source_frames_checked']} source positions · "+("Review flagged moments" if checks.get("review_required") else "Review timing before posting"))
            if checks.get("decoded_samples"):
                add(None,"Design",f"Compared {checks['decoded_samples']} decoded frames against the composite.")
            if checks.get("integrated_lufs") is not None:
                add(None,"Design",f"{checks['integrated_lufs']} LUFS · {checks.get('true_peak_dbtp')} dBTP · {checks.get('normalization','')}")
        for why in checks.get("issues",[]):
            add(0,"Check edit",why)
        for t,end,why in data["removed_source_seconds"]:
            add(t,"Cut raw",f"Until {end:.2f}s   ·   {why}")
        def stamp(item):
            return render_clock.shifted(timeline,item["frame"])/30
        for a,b in timeline.get("frame_cuts",[]):
            add(render_clock.shifted(timeline,a)/30,"Frame cut",f"Removed {(b-a)/30:.4f} s")
        for line in timeline["captions"]:
            line.setdefault("words",[dict(start=line["frame"],end=line["end"],word=line["text"])])
            visible=short_type.surviving_words(line["words"],timeline)
            if visible:
                add(render_clock.shifted(timeline,visible[0]["start"])/30,"Caption",
                    " ".join(w["word"].strip() for w in visible),line)
        for title in timeline["titles"]:
            hidden="  ·  hidden by insert" if title.get("end")==title["frame"] else ""
            add(stamp(title),"Headline",title["word"]+hidden,title)
        if timeline.get("lower_third"):
            item=timeline["lower_third"]
            add(stamp(item),"Speaker",item["name"]+"   "+item["role"])
        for tick,amount in timeline.get("zoom_keys",[]):
            add(render_clock.shifted(timeline,tick)/30,"Zoom",f"{amount*100:.0f}% extra zoom")
        for displayed,ev in render_clock.visible_events(timeline,with_source=True):
            add(stamp(displayed),"Transition",ev["kind"]+("  ·  covered" if ev.get("covered") else ""),ev)
        for s in timeline["cutaways"]:
            info=f"{s['asset']}  ·  {(s['end']-s['frame'])/30:.1f}s  ·  {s.get('placement','auto')}  ·  {s.get('reason','')}"
            add(stamp(s),"B-roll",info,s)
        for graphic in timeline.get("callouts",[]):
            if "card" in graphic:
                add(stamp(graphic),"Art",graphic["category"]+" · "+graphic["label"],graphic)
            if "shape" in graphic:
                add(stamp(graphic),"Art"," · ".join(graphic[k] for k in ("shape","color","entry","slot")),graphic)
        for n,lane in enumerate(timeline.get("tracks",[]),1):
            for clip in lane["clips"]:
                state=" (off)" if lane.get("off") else ""
                add(clip["start"],f"{lane['kind']} {n}",f"{Path(clip['path']).name}  ·  {clip['length']:.3f}s{state}  ·  Edit in Tracks")
        for h in data["story"]["hook_options"]:
            add(h["start"],"Hook raw",h["text"]+("   ·   "+h["reason"] if h.get("reason") else ""))
        for note in data["story"]["notes"]:
            add(0,"Suggestion",note)
        mix=data["style"]
        count=(f"{len(mix['measurements'])} of {mix['reference_count']} refs" if mix.get("reference_count") else "Template")
        kinds=list(dict.fromkeys(self.tree.set(r,"kind") for r in self.all_rows))
        self.filter_box.configure(values=["All tracks",*kinds])
        self.track.set("All tracks")
        self.draw_timeline()
        self.summary.configure(text=f"{data['output_seconds']:.1f}s   /   {count}   /   {mix.get('look','classic').title()}")

    def edited(self,message,remember=True):
        self.dirty=True
        plan=self.data["timeline"]
        length=round(render_clock.shifted(plan,plan['frames'])/30,5)
        self.data['output_seconds']=length
        self.editor.position=timeline_tools.snap(plan,self.editor.position)
        self.editor.left=min(self.editor.left,max(0,length-length/self.editor.zoom))
        plan.pop("caption_anchors",None)
        self.data.pop("checks",None)
        self.data["graphics_notes"]=[]
        art.arrange_graphics(plan,self.data["recipe"].get("speaker",""))
        self.review()
        self.status.configure(text=message+"   "+self.editor.record(remember))

    def save(self):
        if not self.data:
            self.status.configure(text="Build or load a plan first.")
            return
        settings=self.current_settings()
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
            updates.atomic(out,json.dumps(plan,indent=2,ensure_ascii=False).encode("utf8"))
            self.reuse_history=True
            self.show(out)
            self.status.configure(text="Saved "+out.name)

    def open_styles(self):
        import presets
        presets.picker(self)

    def open_tracks(self):
        import track_editor
        track_editor.open_editor(self)

    def frame_review(self):
        if not self.video or not self.video.is_file():
            self.status.configure(text="Preview or export first to step through frames.")
            return
        import frame_review
        frame_review.open_viewer(self)

    def cover(self):
        if self.video and self.video.with_suffix(".cover.jpg").is_file():
            os.startfile(self.video.with_suffix(".cover.jpg"))
        else:
            self.status.configure(text="Render a preview or final video to make a cover.")

    def insert(self,row=None):
        if row is None:
            row=next(iter(self.tree.selection()),None)
        cue=getattr(self,"rows",{}).get(row,{})
        plan=self.data["timeline"]
        frame=cue.get("frame",render_clock.original(plan,self.editor.position))
        start=render_clock.shifted(plan,frame)/30
        old=next((s for s in plan["cutaways"] if s["frame"]<=frame<s["end"]),None)
        folder=Path(self.data["recipe"]["broll"])
        pop=tk.Toplevel(self.win,bg=BG)
        pop.title("Insert an image or clip")
        pop.transient(self.win)
        pop.grab_set()
        pop.bind("<Escape>",lambda e:pop.destroy())
        self.label(pop,f"Insert at {start:.3f}s",15,TEXT,True).pack(anchor="w",padx=20,pady=(16,6))
        self.label(pop,"Keep the recorded voice. Overlapping inserts will be replaced.",10,MUTED).pack(anchor="w",padx=20)
        path=tk.StringVar(value=str(folder/old["asset"]) if old else "")
        length=tk.StringVar(value=str(round(render_clock.shifted(plan,old['end'])/30-start,3)) if old else "1.8")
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
                art.place(plan,frame,source.name,seconds,mode.get(),render_clock.original(plan,start+seconds))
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
            self.status.configure(text=style.get("flower_reason") or style.get("look_reason","Build a new Auto Mix plan to see the reference choices."))
            return
        pop=tk.Toplevel(self.win)
        pop.title(style.get("mode","Auto Mix")+"   /   Why these references?")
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
        count=len(style.get("measurements",[])) or len(set(c["reference"] for c in choices.values()))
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
        box.insert("end",style.get("mode","Auto Mix")+"\n","role")
        if style.get("flower_skip"):
            box.insert("end",style["flower_skip"]+"\n","note")
        if style.get("look_reason"):
            box.insert("end",style["look"].title()+"   /   "+style["look_reason"]+"\n","note")
        if self.data["timeline"].get("flowers"):
            flowers=self.data["timeline"]["flowers"]
            box.insert("end","Flowers   /   "+style.get("flower_reason","Manual selection")+"\n","role")
            box.insert("end",f"{len(flowers['ticks'])-1} blooms, {flowers['aligned']} aligned to {flowers['timing']} accents.\n","reason")
        if style.get("blueprint"):
            bp=style["blueprint"]
            box.insert("end",f"Frame Blueprint   /   {bp['frames']} frames, {bp['active']:.2f}s active, {len(bp['cues'])} changes\n","role")
            for e in render_clock.visible_events(self.data["timeline"]):
                if "reference_time" in e:
                    if e.get("motion_source"):
                        strength=e.get("confidence")
                        evidence=f" / evidence {strength:.0%}" if strength is not None else ""
                        box.insert("end",e["motion_source"]+evidence+"\n","note")
                    box.insert("end",f"{e['reference_time']:.2f}s to {render_clock.shifted(self.data['timeline'],e['frame'])/30:.2f}s   {e['kind']}   /   {e['reason']}\n","reason")
        for role,c in choices.items():
            fit=f"{c['fit']:.2f}" if "fit" in c else "unavailable"
            box.insert("end",f"{role}    /    {c['reference']}    ·    Fit {fit}\n","role")
            box.insert("end",c.get("why","Rebuild this plan to see detailed measurements.")+"\n","reason")
        for part in style.get("sections",[]):
            a=render_clock.shifted(self.data["timeline"],part["frame"])/30
            box.insert("end",f"{a:.1f}s   {part['name']}   /   {part['reference']}\n","role")
            box.insert("end",f"{part['why']} · target {part['shot']:.2f}s per shot · {part['transition']}\n","reason")
        box.insert("end","A clip can serve several roles. Evidence measures frame changes, not visual quality.","note")
        if not self.data.get("recipe",{}).get("music"):
            box.insert("end"," No music track was used in this plan.","note")
        box.configure(state="disabled")
        return pop

    def remove_selected(self,event):
        if self.busy or not self.tree.selection():
            return
        item=self.rows.get(self.tree.selection()[0])
        if not item:
            return
        plan=self.data["timeline"]
        for track in ("captions","events","titles","cutaways","callouts"):
            if item in plan[track]:
                plan[track].remove(item)
                if track=="captions":
                    plan["captions_disabled"]=not plan[track]
                    plan["titles"]=[x for x in plan["titles"] if x.get("custom") or x.get("caption_frame",x["frame"])!=item["frame"]]
                    plan["callouts"]=[x for x in plan["callouts"] if "shape" in x or ("card" in x and not x.get("linked")) or x["frame"]!=item["frame"]]
                self.edited("Removed selection. Undo to restore.")
                return

    def change(self,event):
        row=self.tree.identify_row(event.y) if event else self.tree.focus()
        if self.busy or row not in getattr(self,"rows",{}):
            return
        line=self.rows[row]
        if "card" in line:
            import presets
            return presets.picker(self,line)
        if "shape" in line:
            return self.editor.art(line)
        if "asset" in line:
            return self.insert(row)
        if "word" in line:
            text=simpledialog.askstring("Behind the speaker","Short headline, up to 20 characters",initialvalue=line["word"])
            if text and 0<len(text.strip())<=20:
                line.update(word=text.strip(),custom=True)
                self.edited("Headline changed.")
            return
        if "kind" in line:
            self.editor.effect(line)
            return
        words=short_type.timed_words(line["words"])
        visible=short_type.surviving_words(words,self.data["timeline"])
        text=simpledialog.askstring("Edit caption","Wording for the next render",
                                    initialvalue=" ".join(w["word"].strip() for w in visible))
        if text and text.strip():
            if len(visible)!=len(words) and len(text.split())!=len(visible):
                messagebox.showinfo("Caption timing","Keep one replacement per visible word or undo the cut first.")
                return
            if len(visible)==len(text.split()):
                for word,part in zip(visible,text.split()):
                    word["word"]=" "+part
                line["words"]=words
                line["text"]=" ".join(w["word"].strip() for w in words)
            else:
                line["text"]=text.strip()
                line["words"]=[dict(start=line["frame"],end=line["end"],word=text.strip())]
            for title in self.data["timeline"]["titles"]:
                if not title.get("custom") and title.get("caption_frame",title["frame"])==line["frame"] and title["word"].casefold() not in text.casefold():
                    title["word"]=max(text.strip().split(),key=len).strip(".,?!").upper()
            # Old automatic statistics must not survive a correction to the spoken number.
            plan=self.data["timeline"]
            plan["callouts"]=[c for c in plan["callouts"] if c["frame"]!=line["frame"]
                              or "shape" in c or ("card" in c and not c.get("linked"))]
            self.edited("Caption changed.")

    def like(self):
        if self.report:
            checks=self.data.get("checks",{})
            if checks.get("review_digest") and self.data.get("archive_status")!="saved" and self.video and self.video.is_file():
                if messagebox.askyesno("Reviewed export","Have you reviewed the flagged export and want to add it to Auto Mix?"):
                    import reference_library as library
                    try:
                        saved=library.archive(self.video,self.report,ROOT/"style reference"/library.SAVED,approved=True)
                    except (OSError,ValueError,KeyError) as error:
                        messagebox.showerror("Save reference",str(error))
                        return
                    if not saved:
                        messagebox.showerror("Save reference","The video no longer matches the checked export. Export again.")
                        return
                    persisted=updates.load(self.report)
                    persisted["archive_status"]="saved"
                    updates.store(self.report,persisted)
                    self.data["archive_status"]="saved"
            favorite(self.report)
            self.status.configure(text="Style saved locally. Select learned pace for future edits.")

    def play(self):
        if self.video and self.video.is_file():
            os.startfile(self.video)
        else:
            self.status.configure(text="Render a preview first.")

    def fps_changed(self,*args):
        if not self.data or getattr(self,"loading",False):
            return
        from fractions import Fraction
        plan=self.data["timeline"]
        rate=self.inputs["fps"].get()
        if rate=="source":
            source=Fraction(str(plan.get("source_rate",plan.get("source_fps",30)))).limit_denominator(1000000)
            rate=str(min(120,source) if source>=1 else 30)
        if not rate:
            return
        plan["full_rate"]=rate
        self.editor.position=timeline_tools.snap(plan,self.editor.position)
        self.draw_timeline()

    def prepared(self,settings):
        return projects.prepare(self.data,self.settings,settings)

    def command(self,mode):
        args=[sys.executable,"-u",str(ROOT/"engine.py"),"edit","--name",mode]
        settings=self.current_settings()
        if mode!="plan" and self.data:
            plan=self.prepared(settings)
            path=ROOT/".studio"/f"review-{os.getpid()}.json"
            path.parent.mkdir(exist_ok=True)
            payload=json.dumps(plan,ensure_ascii=False).encode()
            updates.atomic(path,payload)
            if mode=="render" and plan["output_seconds"]>=9:
                self.resume_data=payload
                updates.atomic(ROOT/".studio"/"Resume export.edit.json",payload)
            args+=["--plan",str(path)]
        else:
            for k,v in settings.items():
                if k in ("mute","template-mode") or not v or v=="auto" or (settings["mute"] and k=="music"):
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
            if hasattr(self,"proxy") and self.proxy.get():
                args+=["--proxy"]
            if self.precise.get():
                args+=["--precise-preview"]
        return args

    def toggle_pause(self):
        if self.pause_path.exists():
            self.pause_path.unlink()
            self.pause_button.configure(text="Pause")
            self.status.configure(text="Resuming render...")
        else:
            self.pause_path.parent.mkdir(exist_ok=True)
            self.pause_path.touch()
            self.pause_button.configure(text="Resume")
            self.status.configure(text="Pause requested at the next render frame.")

    def run(self,mode):
        if self.busy or (mode=="plan" and not self.replace_allowed()):
            return
        if (mode=="preview" and self.video and self.video.is_file() and getattr(self,"preview_stamp",None)
                and self.settings==self.current_settings()
                and self.preview_stamp==timeline_tools.preview_key(ROOT,self.data,self.video,self.precise.get())):
            self.status.configure(text="Preview unchanged. Reusing your last render.")
            self.play()
            return
        try:
            if mode=="variations":
                commands=[]
                for pace in ("quiet","balanced","energetic"):
                    cmd=self.command("plan")
                    cmd[cmd.index("--name")+1]="compare-"+pace
                    if "--pace" in cmd:
                        cmd[cmd.index("--pace")+1]=pace
                    else:
                        cmd+=["--pace",pace]
                    commands.append(cmd)
            elif mode=="batch":
                queue_file=ROOT/".studio"/"pending-batch.json"
                paths=[]
                if queue_file.exists():
                    saved=json.loads(queue_file.read_text("utf8"))
                    if isinstance(saved,list) and saved and all(isinstance(x,str) and x.endswith(".edit.json") for x in saved):
                        choice=messagebox.askyesnocancel("Batch queue",f"Resume {len(saved)} unfinished plans? Choose No to select a new batch.")
                        if choice is None:
                            return
                        if choice:
                            paths=saved
                paths=paths or filedialog.askopenfilenames(title="Export saved plans in sequence",initialdir=ROOT/"export",
                                                 filetypes=[("Edit plans","*.edit.json")])
                if not paths:
                    return
                remaining=list(paths)
                updates.atomic(queue_file,json.dumps(remaining).encode())
                commands=[[sys.executable,"-u",str(ROOT/"engine.py"),"edit","--name",Path(path).name[:-10]+"-final","--plan",path]
                          for path in paths]
            else:
                self.resume_data=None
                commands=[self.command(mode)]
                self.pending_preview=None
                if mode=="preview" and self.data:
                    source=Path(self.data["recipe"]["take"])
                    self.pending_preview=timeline_tools.preview_key(ROOT,self.prepared(self.current_settings()),source,self.precise.get())
                    cached=self.preview_cache.get(self.pending_preview) or timeline_tools.disk_preview(ROOT,self.pending_preview)
                    if cached:
                        report,movie,stamp=cached
                        if report.is_file() and movie.is_file() and stamp==timeline_tools.preview_key(ROOT,json.loads(report.read_text("utf8")),movie,self.precise.get()):
                            self.reuse_history=True
                            self.show(report)
                            self.preview_stamp=stamp
                            self.status.configure(text="Restored a matching preview from this session.")
                            return
        except (ValueError,OSError) as e:
            self.status.configure(text=str(e))
            return
        self.running_mode=mode
        self.running_precise=self.precise.get()
        self.busy=True
        self.pause_path.unlink(missing_ok=True)
        if mode not in ("plan","variations"):
            self.pause_button.configure(text="Pause")
            self.pause_button.pack(side="right",before=self.steps["render"],padx=4)
        self.reuse_history=bool(self.data and mode!='plan')
        self.running_settings=self.current_settings()
        self.progress.place(x=0,y=0,relwidth=1,height=3)
        self.progress.start(18)
        self.status.configure(text="Starting local analysis…")
        for b in self.buttons:
            b.configure(state="disabled")
        def worker():
            last="Could not start the editor."
            completed=0
            errors=[]
            signatures={}
            duplicates=[]
            for index,cmd in enumerate(commands,1):
                path=None
                self.queue.put(("progress",f"Rendering {index} of {len(commands)}"))
                try:
                    env=dict(os.environ,REELS_PAUSE=str(self.pause_path))
                    if mode=="variations":
                        env["REELS_COMPARE"]=json.dumps(signatures)
                    with subprocess.Popen(cmd,cwd=ROOT,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                             text=True,encoding="utf8",errors="replace",creationflags=subprocess.CREATE_NO_WINDOW) as proc:
                        for line in proc.stdout:
                            if line.startswith("INFO:") or not line.strip():
                                continue
                            last=line.strip()
                            if last.endswith(".edit.json"):
                                path=Path(last)
                            self.queue.put(("progress",last))
                    if mode=="variations" and not proc.returncode and last.startswith("Same edit as "):
                        duplicates.append(cmd[cmd.index("--pace")+1]+" matches "+last[13:])
                        continue
                    if proc.returncode or not path:
                        path=None
                        errors.append(f"{Path(cmd[-1]).name} — {last}")
                    else:
                        if mode=="variations":
                            key=timeline_tools.edit_signature(json.loads(path.read_text("utf8")))
                            signatures[key]=cmd[cmd.index("--pace")+1]
                        if mode=="batch":
                            remaining.remove(cmd[-1])
                            updates.atomic(queue_file,json.dumps(remaining).encode())
                            checks=json.loads(path.read_text("utf8")).get("checks",{})
                            if checks.get("review_required"):
                                errors.append(f"{path.name} — open the report to review flagged moments.")
                        completed+=1
                except Exception as e:
                    last=str(e)
                    path=None
                    errors.append(last)
            if mode=="variations":
                note=", ".join(duplicates) or "Load a compare plan to preview."
                self.queue.put(("batch",None,f"Saved {completed} distinct plans in export. {note}",errors))
            elif mode=="batch":
                self.queue.put(("batch",None,f"Exported {completed} of {len(commands)} saved plans.",errors))
            else:
                self.queue.put(("done",path,last))
        threading.Thread(target=worker,daemon=True).start()

    def poll(self):
        while not self.queue.empty():
            msg=self.queue.get()
            if msg[0]=="poster":
                if msg[1]==self.poster_request and not self.data:
                    self.poster_image=tk.PhotoImage(data=msg[2])
                    self.artboard.create_rectangle(0,0,320,172,fill=PANEL,outline="",tags="poster")
                    self.artboard.create_image(160,86,image=self.poster_image,tags="poster")
                continue
            if msg[0]=="progress":
                self.status.configure(text=msg[1][:115])
            else:
                self.pause_button.pack_forget()
                self.pause_path.unlink(missing_ok=True)
                self.progress.stop()
                self.progress.place_forget()
                self.busy=False
                for b in self.buttons:
                    b.configure(state="normal")
                if msg[0]=="batch":
                    self.status.configure(text=msg[2])
                    if msg[3]:
                        messagebox.showwarning("Batch review","\n".join(msg[3]))
                elif msg[1]:
                    if self.running_mode=="render" and getattr(self,"resume_data",None):
                        pending=ROOT/".studio"/"Resume export.edit.json"
                        try:
                            if pending.read_bytes()==self.resume_data:
                                pending.unlink()
                        except OSError:
                            pass
                    self.show(msg[1])
                    self.settings=self.running_settings
                    self.editor.last=self.editor.snapshot()
                    if self.current_settings()!=self.settings:
                        self.settings_changed()
                    if self.running_mode=="preview":
                        self.preview_stamp=timeline_tools.preview_key(ROOT,self.data,self.video,self.running_precise)
                        if self.pending_preview and self.preview_stamp:
                            self.preview_cache[self.pending_preview]=(msg[1],self.video,self.preview_stamp)
                            timeline_tools.disk_preview(ROOT,self.pending_preview,self.preview_cache[self.pending_preview])
                            if len(self.preview_cache)>8:
                                self.preview_cache.pop(next(iter(self.preview_cache)))
                    if self.data.get("checks",{}).get("video",[0])[0]>=720:
                        self.status.configure(text=export_message(self.data))
                    else:
                        self.status.configure(text=f"Saved {msg[1].name}   /   Check the review rows before sharing.")
                else:
                    self.status.configure(text=msg[2][:115])
        self.win.after(120,self.poll)

    def close(self):
        if self.busy:
            self.status.configure(text="A local edit is running. Please wait for it to finish.")
            return
        if self.replace_allowed():
            self.win.destroy()
        else:
            self.exit_code=0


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
