"""A movable, standalone walkthrough for the Reels Studio desktop editor."""
from pathlib import Path
import sys
import tkinter as tk

from PIL import Image, ImageTk

ROOT = Path(__file__).resolve().parent
STEPS = [
    ("Choose your recording", "Take",
     "In Media & style, click Take. Pick the video where you speak to the camera. Choose the video file with your original sound.",
     "You can pick a file anywhere on your laptop. If Take is blank, Studio uses the newest file in raw videos."),
    ("Build your library", "References   /   Styles",
     "Click References. Put at least two different videos in style reference. Keep Styles on Auto Mix so Studio chooses a mix for each take.",
     "To limit the pool, click Styles and select multiple videos. Review shows which sources guide pacing, captions, motion, color and sound."),
    ("Set your first cut", "Pace  /  Language  /  Max length",
     "Try balanced and auto. In Fine tune, set Max length to 30 seconds. Keep Start at 0. For a long recording, check Find opening. Select Trim fillers to remove clear isolated hesitations.",
     "Leave Hide titles unchecked for words behind you. Choose No music to hear your voice alone."),
    ("Choose the graphics", "Look   /   Name | Role",
     "Auto follows your references. Editorial uses serif headlines, impact uses bold capitals and clean keeps the picture simple.",
     "Try a name and role separated by a vertical bar. Studio adds the speaker graphic when a clear space opens up."),
    ("Review proposed cuts", "1   Build plan",
     "Click Build plan and wait for Edit Review. Check raw points to moments in your original recording. Cut raw shows what the editor removed.",
     "To skip seconds 8 to 11, enter 8-11 in Remove (s). Then build again. Do this before editing individual captions."),
    ("Correct the details", "Edit Review",
     "Click a timeline block to select its row. Double-click a Caption row and type the correct words. Double-click a Transition to choose push, whip, wipe, rack, match or none.",
     "Go straight to Preview after these changes. Building a new plan replaces the manual changes."),
    ("Place a picture", "+ Insert   /   Save plan",
     "Select a caption and click + Insert. Browse for a picture or video and choose its length. Frame keeps all edges. Fill crops to portrait.",
     "Click Apply insert. Double-click a B-roll row to adjust it or remove it. Double-click Headline to change the word behind you. Save plan keeps your changes."),
    ("Watch the draft", "2   Preview   /   Play video",
     "Click Preview, wait until the draft is saved, then click Play video. Listen for chopped words and check that captions and large titles are easy to read.",
     "Check the Cover too. You can change Look and preview again without rebuilding the plan."),
    ("Set export timing", "Fine tune   /   Export FPS",
     "Choose source or an FPS up to 120. A normal preview is limited to 30 FPS. Enable Preview at export FPS to review individual frames at the selected rate.",
     "After rendering, click Frames. Use the arrow keys. Cut removes one frame, or use Mark start and Cut for a range. Drag over a product and choose Protect to reserve space. Preview again to apply changes."),
    ("Save the finished short", "3   Export video   /   Open exports",
     "Click Export video. When it finishes, click Open exports at the top right. Play the newest render MP4 to check the final video.",
     "Studio automatically adds a copy and its style settings to style reference / Studio edits. The next plan can use them. Nothing is posted online."),
]
PRACTICE = ("Try the sample first", "Load edit   /   Play video",
            "Click Load edit at the top right. In export, select Auto-Mix-Showcase.edit.json. Click Play video to see the finished example.",
            "Try changing a caption and click Preview. To switch to your footage, select Take and Style, then click Build plan.")


class Guide:
    def __init__(self, window):
        self.w = window
        self.index = 0
        window.title("Reels Studio  •  Walkthrough")
        window.configure(bg="#18222d")
        window.resizable(False, False)
        window.attributes("-topmost", True)
        def label(size, color, weight="normal"):
            item = tk.Label(window, font=("Segoe UI", size, weight), wraplength=327,
                            bg="#18222d", fg=color, justify="left", anchor="w")
            item.pack(anchor="w", padx=18, pady=(10,0))
            return item
        self.step = label(9, "#9de4cb", "bold")
        self.title = label(15, "#ffffff", "bold")
        self.control = label(10, "#9de4cb", "bold")
        self.body = label(11, "#f1f5f9")
        self.note = label(10, "#b9c9da")
        self.image = None
        contact = ROOT/"export"/"Auto-Mix-Showcase.review.jpg"
        if contact.is_file():
            with Image.open(contact) as im:
                im.thumbnail((325, 96))
                self.image = ImageTk.PhotoImage(im)
        self.preview = tk.Label(window, bg="#18222d", borderwidth=0)
        self.preview.pack(pady=(8,0))
        row = tk.Frame(window,bg="#18222d",width=330)
        row.pack(fill="x",padx=18,pady=(5,16))
        def button(text, command, side, accent=False):
            b = tk.Button(row, text=text, command=command, font=("Segoe UI",10,"bold"),
                          bg="#9de4cb" if accent else "#32465a",fg="#10212a" if accent else "#fff",
                          relief="flat", padx=12, pady=5, cursor="hand2")
            b.pack(side=side,padx=3)
            return b
        self.back = button("Back",self.previous,"left")
        self.sample = button("Sample",self.practice,"left")
        self.next = button("Next",self.advance,"right",True)
        window.bind("<Escape>",lambda event: window.destroy())
        self.show(0)
        window.update_idletasks()
        window.geometry(f"370x{window.winfo_reqheight()}+{max(0,window.winfo_screenwidth()-414)}+118")

    def show(self, index):
        self.index = index
        title, control, body, note = PRACTICE if index<0 else STEPS[index]
        self.step.configure(text="PRACTICE" if index<0 else f"STEP  {index+1}  /  {len(STEPS)}")
        for label, text in zip((self.title,self.control,self.body,self.note),(title,control,body,note)):
            label.configure(text=text)
        self.back.configure(state="normal" if index>0 else "disabled")
        self.sample.configure(state="disabled" if index<0 else "normal")
        self.next.configure(text="Start" if index<0 else "Done" if index==len(STEPS)-1 else "Next")
        self.preview.configure(image=self.image if self.image and index in (-1,len(STEPS)-2) else "")
        self.w.update_idletasks()
        self.w.geometry(f"370x{self.w.winfo_reqheight()}")

    def practice(self):
        self.show(-1)

    def previous(self):
        self.show(max(0,self.index-1))

    def advance(self):
        if self.index==len(STEPS)-1:
            self.w.destroy()
        else:
            self.show(self.index+1)


if __name__=="__main__":
    app=tk.Tk()
    if "--check" in sys.argv:
        app.withdraw()
    guide=Guide(app)
    if "--check" in sys.argv:
        for n in range(-1,len(STEPS)):
            guide.show(n)
            print(guide.title.cget("text"),app.winfo_reqheight())
        app.destroy()
    else:
        app.mainloop()
