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
    for asset in recipe.get("assets",[]):
        yield asset,"path"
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


def portable(data,folder,root=None,include_refs=False):
    """Copy only media used in the plan. Resolve paths relative to the plan on load."""
    result=deepcopy(data)
    result.pop("checks",None)
    result.pop("_draft",None)
    result["project_id"]=uuid.uuid4().hex
    recipe=result["recipe"]
    if root is not None and "assets" not in recipe:
        from short_sound import AUDIO
        extras=[]
        logo=root/"Brand assets"/"logo.png"
        if logo.is_file():
            extras.append(dict(kind="logo",path=str(logo)))
        if recipe.get("sfx"):
            extras.extend(dict(kind="sound",path=str(p),name=p.name)
                          for p in sorted((root/"Sound effects").glob("*")) if p.is_file() and p.suffix.lower() in AUDIO)
        recipe["assets"]=extras
    if include_refs:
        assets=recipe.setdefault("assets",[])
        if not any(a["kind"]=="reference" for a in assets):
            assets.extend(dict(kind="reference",path=str(p)) for p in recipe.get("refs",[]) if Path(p).is_file())
    else:
        if "assets" in recipe:
            recipe["assets"]=[a for a in recipe["assets"] if a["kind"]!="reference"]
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


def resolve(data,path,recover=False):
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
        if recover and not entry.exists():
            if key:
                row[key]=str(entry)
            continue
        if entry not in verified:
            with entry.open("rb") as stream:
                if hashlib.file_digest(stream,"sha256").hexdigest()!=manifest[entry.name]:
                    raise ValueError("Portable media changed. Restore the original files.")
            verified.add(entry)
        if key:
            row[key]=str(entry)
    data["recipe"].update(broll=str(folder),signature=signature(data["recipe"]["take"]) if Path(data["recipe"]["take"]).is_file() else None)
    data["recipe"]["refs"]=[a["path"] for a in data["recipe"].get("assets",[]) if a["kind"]=="reference"]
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
    def copy(include_refs=False):
        destination=filedialog.asksaveasfilename(parent=dialog,title="Name a new project folder",initialdir=root/"export")
        if not destination:
            return
        try:
            plan=ui.prepared(ui.current_settings())
            folder=Path(destination)
            folder.mkdir()
            path=portable(plan,folder,root,include_refs)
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
            if any(a["kind"]=="reference" for a in recipe.get("assets",[])):
                recipe["refs"]=[a["path"] for a in recipe["assets"] if a["kind"]=="reference"]
            values=ui.current_settings()
            base=ui.settings.copy()
            for key in ("take","music"):
                if recipe.get(key)!=ui.data["recipe"].get(key):
                    if values[key]==base[key]:
                        values[key]=recipe[key]
                    base[key]=recipe[key]
            if recipe.get("refs")!=ui.data["recipe"].get("refs"):
                if values["ref"]==base["ref"]:
                    values["ref"]="|".join(recipe["refs"])
                base["ref"]="|".join(recipe["refs"])
            ui.restore_controls(dict(base=base,values=values))
            ui.data=data
            ui.edited("Media relinked. Check timing in Preview.")
        except (ValueError,OSError) as err:
            status.set(str(err))
    def compare():
        path=filedialog.askopenfilename(parent=dialog,initialdir=root/"export",filetypes=[("Studio plans","*.edit.json")])
        if path:
            try:
                other=materialize(json.loads(Path(path).read_text("utf8")))
                current=ui.prepared(ui.current_settings())
                status.set(compare_versions(current,other))
            except (OSError,KeyError,ValueError,TypeError) as err:
                status.set(str(err))
    def action(label,cmd):
        tk.Button(dialog,text=label,command=cmd).pack(fill="x",padx=16,pady=4)
    action("Open draft or revision",revisions)
    if ui.data:
        files=missing(ui.data)
        status.set("Missing files — "+", ".join(p.name for p in files) if files else
                   "Portable copies include the original recording, timeline media, logo and local sound library when SFX is enabled. Check private content before sharing.")
        action("Save named version",lambda:(dialog.destroy(),ui.save()))
        action("Copy portable project",copy)
        action("Copy with selected references and assets",lambda:copy(True))
        action("Relink files",relink)
        action("Compare with another version",compare)
    action("Storage and recent exports",lambda:status.set(storage(root)))
    action("Close",dialog.destroy)


def prepare(data,base,settings):
    import art_direction as art
    changed={k for k in settings if k!="template-mode" and settings[k]!=base.get(k)}
    if "look" in changed and data.get("style",{}).get("mode"):
        raise ValueError("Style changed. Build a new plan to switch editing modes.")
    if changed-{"look","speaker","platform","fps","width","interpolate","ramp","font","motion","grade","benchmark-gpu","stabilize"}:
        raise ValueError("Source or timing settings changed. Restore the original settings or build a new plan.")
    data=deepcopy(data)
    if changed:
        if "platform" in changed:
            data["timeline"]["platform"]=settings["platform"]
            data["timeline"].pop("caption_anchors",None)

        for key in ("benchmark-gpu","stabilize","ramp","interpolate"):
            if key in settings:
                data["timeline"][key]=settings[key]
        if "fps" in settings:
            data["timeline"]["export_fps"]=settings["fps"]
        if "width" in settings:
            data["timeline"]["export_width"]=int(settings["width"])
        for k in ("look","speaker"):
            if k in changed:
                art.override(data,k,settings[k])
        controls=data["recipe"].setdefault("controls",{})
        for key in ("font","motion","grade"):
            if key in changed:
                controls[key]=settings[key]
        if "font" in changed or ("look" in changed and settings["font"]!="auto"):
            face=data["recipe"].get("base_type",{}).get("typeface","Segoe UI Black")
            data["style"]["typeface"]=face if settings["font"]=="auto" else settings["font"]
            data["timeline"].pop("caption_anchors",None)
        if "motion" in changed:
            data["style"]["caption_motion"]=settings["motion"]
        if "grade" in changed:
            data["style"]["grade_name"]=settings["grade"]
            data["style"].pop("grade_amount",None)
        data.pop("checks",None)
        if not changed.intersection({"speaker","look","font","grade","motion","platform"}):
            return data
        try:
            art.arrange_graphics(data["timeline"],data["recipe"].get("speaker",""))
        except SystemExit as e:
            raise ValueError(str(e)) from e
    return data


def materialize(data):
    draft=data.pop("_draft",None)
    return prepare(data,draft["base"],draft["values"]) if draft else data

def compare_versions(current,other):
    a,b=current["timeline"],other["timeline"]
    keys=("captions","events","titles","tracks","cutaways","frame_cuts","callouts","spans","zoom_keys")
    changes=[f"{k.replace('_',' ')} ({len(a.get(k,[]))} vs {len(b.get(k,[]))})"
             for k in keys if a.get(k,[])!=b.get(k,[])]
    if current.get("style")!=other.get("style"):
        changes.append("style")
    for k in ("export_width","export_fps","platform","base_volume"):
        if a.get(k)!=b.get(k):
            changes.append(f"{k.replace('_',' ')} ({a.get(k)} vs {b.get(k)})")
    return "Changed from current to selected\n"+", ".join(changes) if changes else "No differences in the compared timeline and style fields."


def storage(root):
    entries=[]
    for folder in ("export",".studio/projects",".work/checkpoints",".work/last-segments",".work/proxies"):
        try:
            size=sum(p.stat().st_size for p in (root/folder).rglob("*") if p.is_file())
            entries.append(f"{folder} · {size/2**20:.1f} MiB")
        except OSError:
            entries.append(folder+" · unavailable")
    entries.append(f"Free disk · {shutil.disk_usage(root).free/2**30:.1f} GiB")
    latest=sorted((root/"export").glob("*.mp4"),key=lambda p:p.stat().st_mtime,reverse=True)
    return "\n".join(entries+["Recent exports and previews"]+[p.name for p in latest[:5]])
