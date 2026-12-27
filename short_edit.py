"""Reference-guided, single-speaker edits. All analysis and encoding stay local."""
import json
import math
import re
from pathlib import Path
import subprocess
from reference_library import SAVED
from art_direction import LOOKS

ROOT = Path(__file__).resolve().parent
EXTENSIONS = {".mp4",".mov",".webm",".mkv",".avi",".m4v",".mts"}


def arguments(commands):
    p = commands.add_parser("edit",help="edit your on-camera take using reference videos")
    p.add_argument("take",type=Path,nargs="?",help="default: newest video in raw videos")
    p.add_argument("--ref",type=Path,action="append",help="supply multiple candidate clips or leave blank for automatic library selection")
    p.add_argument("--name",help="output filename stem")
    p.add_argument("--start",type=float,default=0,help="source offset in seconds")
    p.add_argument("--seconds",type=float,default=60,help="maximum edited duration, 1 to 180")
    p.add_argument("--language",help="Whisper language, e.g. en or hi")
    p.add_argument("--fix", action="append",default=[],metavar="OLD=NEW",help="correct a caption word everywhere")
    p.add_argument("--keep-retakes",action="store_true",help="flag repeated phrases without removing them")
    p.add_argument("--remove",action="append",default=[],metavar="A-B",help="cut original seconds A to B")
    p.add_argument("--no-titles",action="store_true",help="disable behind-person text")
    p.add_argument("--plan-only",action="store_true",help="export decisions without rendering")
    p.add_argument("--plan",type=Path,help="render from a saved plan with editable cues")
    p.add_argument("--preview",action="store_true",help="540p preview with contact sheet")
    p.add_argument("--look",choices=LOOKS,help="type, motion and framing treatment")
    p.add_argument("--speaker",help="optional lower third, e.g. \"Name | Role\"")
    p.add_argument("--no-archive",action="store_true",help="keep this export out of Studio edits")
    p.add_argument("--best",action="store_true",help="start on a highly ranked hook for a long take")
    p.add_argument("--tight",action="store_true",help="remove confident isolated hesitations")
    p.add_argument("--hint",default="",help="names or terms to help speech recognition")
    p.add_argument("--pace",choices=["quiet","balanced","energetic","learned"],default="balanced")
    p.add_argument("--music",default="auto",help="auto, off, or one music file")
    p.add_argument("--music-db",type=int,choices=range(-42,-16),metavar="DB",default=-25)
    p.add_argument("--broll",type=Path,default=ROOT/"B-roll")
    p.add_argument("--no-broll",action="store_true")
    p.add_argument("--no-grade",action="store_true")
    p.add_argument("--no-clean",action="store_true")
    p.add_argument("--sfx",action="store_true",help="enable transition sounds")
    p.add_argument("--cpu",action="store_true",help="force the software encoder")
    p.add_argument("--style",type=Path,help="reuse a saved style or edit report")


def videos(folder):
    return sorted((p for p in (ROOT/folder).glob("*") if p.is_file() and p.suffix.lower() in EXTENSIONS),
                  key=lambda p:p.stat().st_mtime,reverse=True)


def probe(path):
    command = ["ffprobe","-v","error","-show_streams","-of","json",str(path)]
    streams = json.loads(subprocess.check_output(command))["streams"]
    video = next((s for s in streams if s["codec_type"]=="video" and not s["disposition"]["attached_pic"]),None)
    audio = next((s for s in streams if s["codec_type"]=="audio"),None)
    if not video or not audio:
        raise SystemExit(f"{path.name} needs both a video track and recorded sound.")
    return video,audio


def dimensions(v):
    w,h = v["width"],v["height"]
    rotation = next((s["rotation"] for s in v.get("side_data_list",[]) if "rotation" in s),0)
    if abs(rotation)%180 == 90:
        w,h = h,w
    scale = min(1,1920/h,3456/w)
    return round(w*scale/2)*2,round(h*scale/2)*2


def edit(args, work, recognize):
    if args.plan:
        recipe=json.loads(args.plan.read_text(encoding="utf8"))["recipe"]
        args.take=Path(recipe["take"])
        args.start=recipe["start"]
        args.seconds=recipe["seconds"]
        args.broll=Path(recipe["broll"])
    else:
        args.look=args.look or "auto"
        args.speaker=args.speaker or ""
    raw = videos("raw videos")
    take = args.take or (raw[0] if raw else None)
    if not take or not take.is_file():
        raise SystemExit("Put your talking-head video with sound in 'raw videos' first.")
    take = take.resolve()
    pool = list(args.ref or [])
    if not args.plan and not args.style and len(pool)<2:
        pool += videos("style reference")+videos(Path("style reference")/SAVED)
    refs = list(dict.fromkeys(p.resolve() for p in pool if p.is_file() and p.resolve()!=take))
    if not args.plan and not args.style and len(refs)<2:
        if args.look=="auto" or args.ref:
            raise SystemExit("Add two or more videos to References, or clear Styles and choose a specific Look.")
        refs=[]
    if not 1 <= args.seconds <= 180 or not math.isfinite(args.start) or args.start<0:
        raise SystemExit("Use --seconds 1 to 180 and a nonnegative --start.")
    cuts = []
    fixes = {}
    for item in args.fix:
        old,sep,new = item.partition("=")
        if not (sep and old.strip() and new.strip() and len(old.split())==1):
            raise SystemExit("Use --fix old=new for a misheard word.")
        fixes[old.strip().casefold()] = new.strip()
    for item in args.remove:
        try:
            a,b = map(float,item.split("-"))
            if not 0<=a<b or not math.isfinite(b):
                raise ValueError
        except ValueError:
            raise SystemExit("Use original video seconds, e.g. --remove 3.1-5.7")
        cuts.append((a-args.start,b-args.start))
    import quality
    import studio_pipeline
    with quality.Meter() as meter:
        return studio_pipeline.process(args,work,recognize,take,refs,cuts,fixes,probe,dimensions,meter)
