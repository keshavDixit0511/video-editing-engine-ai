"""Inspect an exported video. All cuts are nondestructive and stored in the plan."""
from fractions import Fraction
import time
import tkinter as tk
from tkinter import ttk
import cv2
from PIL import Image, ImageTk
from render_clock import merge_cuts, original, shifted


class FrameCache:
    """Keep only the last 16 displayed thumbnails for back-and-forth review."""
    def __init__(self,cap,height):
        self.cap=cap
        self.size=(round(height*9/16),height)
        self.next_index=0
        self.frames={}

    def read(self,n):
        if n not in self.frames:
            if hasattr(self.cap,'grab') and self.next_index is not None and self.next_index<n<=self.next_index+8:
                while self.next_index<n and self.cap.grab():
                    self.next_index+=1
            if n!=self.next_index and not self.cap.set(cv2.CAP_PROP_POS_FRAMES,n):
                self.next_index=None
                return None
            ok,frame=self.cap.read()
            if not ok:
                self.next_index=None
                return None
            self.next_index=n+1
            if len(self.frames)>=16:
                self.frames.pop(next(iter(self.frames)))
            self.frames[n]=cv2.resize(frame,self.size,interpolation=cv2.INTER_AREA)
        return self.frames[n].copy()  # Protection rectangles are temporary overlays.


def open_viewer(ui):
    cap=cv2.VideoCapture(str(ui.video),cv2.CAP_FFMPEG)
    fps=cap.get(cv2.CAP_PROP_FPS)
    count=int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    if not cap.isOpened() or count<1 or fps<=0:
        cap.release()
        ui.status.configure(text="Cannot open this export for frame review.")
        return
    pop=tk.Toplevel(ui.win)
    pop.title("Frame review   /   Reels Studio")
    pop.configure(bg="#11131b")
    pop.transient(ui.win)
    pop.grab_set()
    pop.bind("<Destroy>",lambda e:cap.release() if e.widget==pop else None)
    pop.bind("<Escape>",lambda e:pop.destroy())
    plan=ui.data["timeline"]
    height=max(180,min(620,pop.winfo_screenheight()-300))
    cache=FrameCache(cap,height)
    position=tk.IntVar(value=0)
    state={"mark":None,"pending":None,"last":-1}
    counter=ui.label(pop,"",11,"#76dfcd",True)
    counter.pack(pady=9)
    view=tk.Label(pop,bg="#11131b")
    view.pack()
    rail=ttk.Scale(pop,from_=0,to=count-1,length=460)
    rail.pack(fill="x",padx=20,pady=10)
    bar=ui.panel(pop)
    bar.pack(padx=18)
    note=ui.label(pop,"Mark a start, then move to the last frame to cut. Both ends are included.",9,"#b0b6cc")
    if abs(fps-float(Fraction(plan.get("full_rate",str(fps)))))>.01:
        note.configure(text="This draft uses a lower frame rate. Enable Preview at export FPS for single-frame cuts.",fg="#ffce91")
    note.pack(pady=10)
    def protect(event):
        state["corner"]=(event.x,event.y)
    def finish(event):
        if "corner" not in state:
            return
        x,y=state.pop("corner")
        w,h=view.winfo_width(),view.winfo_height()
        x1,x2=sorted(round(1080*min(w,max(0,v))/w) for v in (x,event.x))
        y1,y2=sorted(round(1920*min(h,max(0,v))/h) for v in (y,event.y))
        if x2-x1>35 and y2-y1>35:
            state["box"]=[x1,y1,x2,y2]
            show()
            note.configure(text="Choose Protect to keep captions outside this box throughout the reel.")
    def save_box():
        if "box" not in state:
            note.configure(text="Drag across the frame to mark a product or existing text.")
            return
        plan.setdefault("protected_boxes",[]).append(state["box"])
        pop.destroy()
        ui.edited("Protected text area added.")
    def keyframe(track=False):
        if "box" not in state:
            note.configure(text="Drag a rectangle first.")
            return
        t=original(plan,state["last"]/fps)
        name="track_keys" if track else "area_keys"
        keys=[k for k in plan.get(name,[]) if abs(k[0]-t)>.001]
        plan[name]=sorted(keys+[[t,*state.pop("box")]])
        state["modified"]=True
        note.configure(text="Move to another frame and draw the next box. Click Done to save.")
        show()
    def done():
        pop.destroy()
        if state.get("modified"):
            ui.edited("Moving protection saved.")
    pop.protocol("WM_DELETE_WINDOW",done)
    pop.bind("<Escape>",lambda e:done())
    def clear_boxes():
        plan.pop("area_keys",None)
        plan.pop("track_keys",None)
        plan.pop("protected_boxes",None)
        pop.destroy()
        ui.edited("Protected areas cleared.")
    view.bind("<ButtonPress-1>",protect)
    view.bind("<ButtonRelease-1>",finish)
    def show():
        state["pending"]=None
        n=position.get()
        frame=cache.read(n)
        if frame is None:
            note.configure(text="Unable to decode this frame.")
            return
        state["last"]=n
        import motion
        moving=[motion.key_value(plan["area_keys"],original(plan,n/fps),[])] if plan.get("area_keys") else []
        for l,top,r,b in moving+plan.get("protected_boxes",[])+([state["box"]] if "box" in state else []):
            cv2.rectangle(frame,(round(l*height/1920),round(top*height/1920)),
                          (round(r*height/1920),round(b*height/1920)),(192,220,62),2)
        view.image=ImageTk.PhotoImage(Image.fromarray(cv2.cvtColor(frame,cv2.COLOR_BGR2RGB)))
        view.configure(image=view.image)
        counter.configure(text=f"Frame {n+1:,} of {count:,}     /     {n/fps:.4f} s     /     {fps:.3f} FPS")
    def stop():
        if state.get("timer"):
            pop.after_cancel(state.pop("timer"))
        play.configure(text="Play")
    def advance():
        state.pop("timer",None)
        n=min(count-1,round((time.monotonic()-state["start"])*fps))
        position.set(n)
        rail.configure(command="")
        rail.set(n)
        rail.configure(command=seek)
        if n!=state["last"]:
            show()
        if n<count-1:
            state["timer"]=pop.after(25,advance)
        else:
            stop()
    def toggle():
        if state.get("timer"):
            stop()
            return
        if state["pending"]:
            pop.after_cancel(state["pending"])
            state["pending"]=None
        if position.get()>=count-1:
            position.set(0)
        state["start"]=time.monotonic()-position.get()/fps
        play.configure(text="Pause")
        note.configure(text="Visual review only. Use Play video to check sound.")
        advance()
    def seek(value):
        stop()
        n=max(0,min(count-1,round(float(value))))
        position.set(n)
        if state["pending"]:
            pop.after_cancel(state["pending"])
        state["pending"]=pop.after(28,show)
    def step(delta):
        rail.set(max(0,min(count-1,position.get()+delta)))
    def mark():
        state["mark"]=position.get()
        note.configure(text=f"Start at frame {position.get()+1}. Select the last frame and choose Cut.")
    def commit(clear=False):
        n=position.get()
        if not clear and n!=state["last"]:
            return
        a,b=sorted([n,n if state["mark"] is None else state["mark"]])
        begin=original(plan,a/fps)
        end=min(plan["frames"],original(plan,(b+1)/fps))
        if begin>=end and not clear:
            return
        cuts=[] if clear else merge_cuts(plan.get("frame_cuts",[])+[[begin,end]],plan["frames"])
        duration=shifted(dict(plan,frame_cuts=cuts),plan["frames"])/30
        if duration<.3:
            note.configure(text="Keep at least 0.3 seconds of video.")
            return
        plan["frame_cuts"]=cuts
        ui.data["output_seconds"]=duration
        pop.destroy()
        ui.edited("Frame cuts cleared." if clear else "Frame cut saved to the plan.")
    play=ui.button(bar,"Play",toggle)
    play.pack(side="left",padx=3)
    pop.bind("<space>",lambda e:toggle())
    for label,cmd in [("Previous",lambda:step(-1)),("Next",lambda:step(1)),("Mark start",mark),
                      ("Cut",commit),("Clear cuts",lambda:commit(True))]:
        ui.button(bar,label,cmd,label=="Cut").pack(side="left",padx=3)
    protectbar=ui.panel(pop)
    protectbar.pack(pady=(0,8))
    ui.label(protectbar,"Drag to reserve an area",9,"#b0b6cc").pack(side="left",padx=6)
    ui.button(protectbar,"Protect",save_box).pack(side="left",padx=4)
    ui.button(protectbar,"Key box",keyframe).pack(side="left",padx=4)
    ui.button(protectbar,"Track",lambda:keyframe(True)).pack(side="left",padx=3)
    ui.button(protectbar,"Done",done).pack(side="left",padx=4)
    ui.button(protectbar,"Clear areas",clear_boxes).pack(side="left")
    initial=min(count-1,round(getattr(getattr(ui,"editor",None),"position",0)*fps))
    position.set(initial)
    rail.set(initial)
    rail.configure(command=seek)
    pop.bind("<Left>",lambda e:step(-1))
    pop.bind("<Right>",lambda e:step(1))
    pop.focus_set()
    show()
