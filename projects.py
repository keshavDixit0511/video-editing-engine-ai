"""Local project folders, revisions and media relinking."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import shutil
import uuid

from local_analysis import signature
from studio_update import atomic


def identify(data):
    raw=data.get("project_id","")
    if not isinstance(raw,str) or len(raw)!=32 or any(c not in "0123456789abcdef" for c in raw):
        data["project_id"]=uuid.uuid4().hex
    return data["project_id"]


def autosave(path,payload):
    data=json.loads(payload)
    folder=path.parent/"projects"/identify(data)
    folder.mkdir(exist_ok=True,parents=True)
    current=folder/"draft.edit.json"
    if current.exists():
        previous=current.read_bytes()
        if previous!=payload:
            atomic(folder/f"revision-{current.stat().st_mtime_ns}-{uuid.uuid4().hex[:8]}.edit.json",previous)
    atomic(current,payload)
    atomic(path,payload)
    for item in sorted(folder.glob("revision-*.edit.json"))[:-12]:
        item.unlink(missing_ok=True)


def media(data):
    recipe=data["recipe"]
    yield recipe,"take"
    if recipe.get("music"):
        yield recipe,"music"
    for lane in data["timeline"].get("tracks",[]):
        for clip in lane["clips"]:
            yield clip,"path"


def missing(data):
    result=[Path(row[key]) for row,key in media(data) if not Path(row[key]).is_file()]
    for shot in data["timeline"].get("cutaways",[]):
        path=Path(data["recipe"]["broll"])/shot["asset"]
        if not path.is_file():
            result.append(path)
    return list(dict.fromkeys(result))


def portable(data,folder):
    """Copy only media used in the plan. Resolve paths relative to the plan on load."""
    result=deepcopy(data)
    result.pop("checks",None)
    result.pop("_draft",None)
    result["project_id"]=uuid.uuid4().hex
    if missing(result):
        raise ValueError("Relink missing files before copying.")
    directory=folder/"media"
    directory.mkdir(parents=True)
    saved={}
    def copy(source):
        source=Path(source)
        with source.open("rb") as stream:
            digest=hashlib.file_digest(stream,"sha256").hexdigest()
        name=digest+source.suffix.lower()
        if name not in saved:
            shutil.copy2(source,directory/name)
            saved[name]=digest
        return name
    recipe=result["recipe"]
    if recipe.get("signature")!=signature(recipe["take"]):
        raise ValueError("The original recording changed. Relink or rebuild before copying.")
    for row,key in media(result):
        row[key]="media/"+copy(row[key])
    for shot in result["timeline"].get("cutaways",[]):
        shot["asset"]=copy(Path(recipe["broll"])/shot["asset"])
    recipe.update(broll="media",refs=[],signature=None)
    result["portable_media"]=saved
    target=folder/"project.edit.json"
    atomic(target,json.dumps(result,ensure_ascii=False,indent=2).encode("utf8"))
    return target


def resolve(data,path):
    manifest=data.get("portable_media")
    if manifest is None:
        return data
    folder=(path.parent/"media").resolve()
    names=[(row,key,row[key]) for row,key in media(data)]
    names.extend((shot,None,shot["asset"]) for shot in data["timeline"].get("cutaways",[]))
    verified=set()
    for row,key,value in names:
        entry=(path.parent/value if key else folder/value).resolve()
        if entry.parent!=folder or entry.name not in manifest:
            raise ValueError("Unexpected portable media path.")
        if entry not in verified:
            with entry.open("rb") as stream:
                if hashlib.file_digest(stream,"sha256").hexdigest()!=manifest[entry.name]:
                    raise ValueError("Portable media changed. Restore the original files.")
            verified.add(entry)
        if key:
            row[key]=str(entry)
    data["recipe"].update(broll=str(folder),signature=signature(data["recipe"]["take"]))
    data.pop("portable_media")
    return data


def manage(ui,root):
    from tkinter import filedialog,messagebox
    import tkinter as tk
    dialog=tk.Toplevel(ui.win)
    dialog.title("Projects")
    dialog.transient(ui.win)
    dialog.grab_set()
    status=tk.StringVar(value="Choose a saved plan or draft.")
    tk.Label(dialog,textvariable=status,wraplength=420,justify="left").pack(padx=16,pady=12)
    def revisions():
        path=filedialog.askopenfilename(parent=dialog,initialdir=root/".studio"/"projects",
              title="Open a project draft or revision",filetypes=[("Studio plans","*.edit.json")])
        if path:
            dialog.destroy()
            ui.load(Path(path))
    def copy():
        destination=filedialog.asksaveasfilename(parent=dialog,title="Name a new project folder",initialdir=root/"export")
        if not destination:
            return
        try:
            plan=ui.prepared(ui.current_settings())
            folder=Path(destination)
            folder.mkdir()
            path=portable(plan,folder)
            status.set("Project copied to "+str(path))
        except (OSError,ValueError) as err:
            status.set(str(err))
    def relink():
        data=deepcopy(ui.data)
        recipe=data["recipe"]
        try:
            for old in missing(data) or [Path(recipe["take"])]:
                replacement=filedialog.askopenfilename(parent=dialog,title="Locate "+old.name)
                if not replacement:
                    return
                for row,key in media(data):
                    if Path(row[key])==old:
                        row[key]=replacement
                        if key=="take":
                            recipe["signature"]=signature(replacement)
                for shot in data["timeline"].get("cutaways",[]):
                    if Path(recipe["broll"])/shot["asset"]==old:
                        if len(data["timeline"]["cutaways"])>1 and Path(replacement).parent!=Path(recipe["broll"]):
                            if not all((Path(replacement).parent/s["asset"]).exists() for s in data["timeline"]["cutaways"]):
                                raise ValueError("Keep all B-roll assets together with their original names.")
                        recipe["broll"]=str(Path(replacement).parent)
                        shot["asset"]=Path(replacement).name
            if missing(data):
                raise ValueError("Some files are still missing.")
            if not messagebox.askokcancel("Relink","Use these files with existing timings? Check sync before sharing.",parent=dialog):
                return
            dialog.destroy()
            values=ui.current_settings()
            base=ui.settings.copy()
            for key in ("take","music"):
                if recipe.get(key)!=ui.data["recipe"].get(key):
                    if values[key]==base[key]:
                        values[key]=recipe[key]
                    base[key]=recipe[key]
            ui.restore_controls(dict(base=base,values=values))
            ui.data=data
            ui.edited("Media relinked. Check timing in Preview.")
        except (ValueError,OSError) as err:
            status.set(str(err))
    def action(label,cmd):
        tk.Button(dialog,text=label,command=cmd).pack(fill="x",padx=16,pady=4)
    action("Open draft or revision",revisions)
    if ui.data:
        files=missing(ui.data)
        status.set("Missing files — "+", ".join(p.name for p in files) if files else
                   "Portable copies include the original recording and timeline media. Review private content before sharing.")
        action("Save named version",lambda:(dialog.destroy(),ui.save()))
        action("Copy portable project",copy)
        action("Relink files",relink)
    action("Close",dialog.destroy)
