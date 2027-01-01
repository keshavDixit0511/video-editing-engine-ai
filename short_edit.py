"""Reference-guided, single-speaker edits. All analysis and encoding stay local."""
import json
import math
from pathlib import Path
from reference_library import SAVED
from art_direction import LOOKS

ROOT = Path(__file__).resolve().parent
EXTENSIONS = {".mp4",".mov",".webm",".mkv",".avi",".m4v",".mts"}


def arguments(commands):
    p = commands.add_parser("edit",help="edit your on-camera take using reference videos")
    p.add_argument("take",type=Path,nargs="?",help="default: newest video in raw videos")
    p.add_argument("--ref",type=Path,action="append",help="supply multiple candidate clips or leave blank for automatic library selection")
    p.add_argument("--name",help="output filename stem")
    from render_clock import RATES, SIZES
    import creative
    for name,values in (("preset",creative.PROFILES),("motion",creative.MOTIONS),
                        ("grade",creative.GRADES),("font",creative.FONTS)):
        p.add_argument("--"+name,choices=["auto",*values],default="auto")
    p.add_argument("--platform",choices=["auto","reels","shorts","tiktok"],help="caption safe area")
    p.add_argument("--fps",choices=["source", *map(str,RATES)],help="export frame rate (default 30)")
    p.add_argument("--width",type=int,choices=SIZES,help="portrait export width, default 1080")
    p.add_argument("--start",type=float,help="source offset in seconds")
    p.add_argument("--seconds",type=float,help="maximum edited duration, 1 to 180")
    p.add_argument("--language",help="Whisper language, e.g. en or hi")
    p.add_argument("--fix", action="append",default=[],metavar="OLD=NEW",help="correct a caption word everywhere")
    p.add_argument("--keep-retakes",action="store_true",help="flag repeated phrases without removing them")
    p.add_argument("--remove",action="append",default=[],metavar="A-B",help="cut original seconds A to B")
    p.add_argument("--no-titles",action="store_true",help="disable behind-person text")
    p.add_argument("--plan-only",action="store_true",help="export decisions without rendering")
    p.add_argument("--plan",type=Path,help="render from a saved plan with editable cues")
    p.add_argument("--interpolate",action="store_true",help="use local motion estimation when increasing FPS")
    p.add_argument("--proxy",action="store_true",help="cache a lossless preview source for repeated edits")
    p.add_argument("--ramp",action="store_true",help="ease into and out of moving cutaways")
    p.add_argument("--precise-preview",action="store_true",help="preview at the selected FPS for frame cuts")
    p.add_argument("--preview",action="store_true",help="540p preview with contact sheet")
    p.add_argument("--look",choices=LOOKS,help="type, motion and framing treatment")
    p.add_argument("--speaker",help="optional lower third, e.g. \"Name | Role\"")
    p.add_argument("--no-archive",action="store_true",help="keep this export out of Studio edits")
    p.add_argument("--best",action="store_true",help="start on a highly ranked hook for a long take")
    p.add_argument("--tight",action="store_true",help="remove confident isolated hesitations")
    p.add_argument("--model-free",action="store_true",help="skip speech and vision models, use a matching .srt if present")
    p.add_argument("--hint",help="names or terms to help speech recognition")
    p.add_argument("--pace",choices=["quiet","balanced","energetic","learned"])
    p.add_argument("--music",help="auto, off, or one music file")
    p.add_argument("--music-db",type=int,choices=range(-42,-16),metavar="DB")
    p.add_argument("--broll",type=Path)
    p.add_argument("--no-broll",action="store_true")
    p.add_argument("--no-grade",action="store_true")
    p.add_argument("--no-clean",action="store_true")
    p.add_argument("--sfx",action="store_true",help="enable transition sounds")
    p.add_argument("--benchmark-gpu",action="store_true",help="compare CUDA decoding and OpenCL processing against software")
    p.add_argument("--preserve-speech",action="store_true",help="transcribe a flower portrait while retaining its original timing")
    p.add_argument("--flowers",choices=["auto","on","off"],help="floral double exposure from reference, forced on or disabled")
    p.add_argument("--blueprint",action="store_true",help="scan the pacing reference frame by frame and map its effects")
    p.add_argument("--polish",action="store_true",help="score music beats, wording, reference pacing and scene brightness")
    p.add_argument("--stabilize",action="store_true",help="smooth camera jitter with optical flow")
    p.add_argument("--cpu",action="store_true",help="force the software encoder")
    p.add_argument("--style",type=Path,help="reuse a saved style or edit report")


def videos(folder):
    return (p for p in (ROOT/folder).glob("*") if p.suffix.lower() in EXTENSIONS and p.is_file())


def edit(args, work):
    from projects import resolve,materialize
    defaults=dict(start=0,seconds=60,hint="",pace="balanced",music="auto",music_db=-25,broll=ROOT/"B-roll")
    if args.plan:
        unsupported=[k for k in defaults if getattr(args,k) is not None and k!="music"]
        unsupported.extend(k for k in ("language","fix","keep_retakes","remove","no_titles","best","tight",
                           "no_grade","no_clean","sfx","polish") if getattr(args,k))
        if unsupported:
            flags=", ".join("--"+k.replace("_","-") for k in unsupported)
            raise SystemExit(f"Build a new plan without --plan to change {flags}.")
    for k,value in defaults.items():
        if getattr(args,k) is None:
            setattr(args,k,value)
    report = resolve(json.loads(args.plan.read_text(encoding="utf8")),args.plan) if args.plan else None
    if report is not None:
        try:
            report=materialize(report)
        except ValueError as error:
            raise SystemExit(str(error)) from error
        recipe = report["recipe"]
        controls=recipe.get("controls",{})
        if ((args.take and args.take.resolve()!=Path(recipe["take"]).resolve())
            or (args.music is not None and args.music!="auto" and args.music!=(recipe.get("music") or "off"))
            or (args.no_broll and not controls.get("no-broll"))
            or args.ref or args.style or (args.preserve_speech and not controls.get("preserve-speech")) or (args.flowers and args.flowers!=controls.get("flowers","auto"))
            or (args.look and args.look!=controls.get("look","auto")) or args.preset!="auto"
            or (args.blueprint and not controls.get("blueprint"))):
            raise SystemExit("Source, music or style changed. Build a new plan without --plan.")
        args.take=Path(recipe["take"])
        args.start=recipe["start"]
        args.seconds=recipe["seconds"]
        args.broll=Path(recipe["broll"])
    else:
        args.look=args.look or "auto"
        args.speaker=args.speaker or ""
    take = args.take or max(videos("raw videos"), key=lambda p:p.stat().st_mtime, default=None)
    if not take or not take.is_file():
        raise SystemExit("Put your talking-head video with sound in 'raw videos' first.")
    args.take = take.resolve()
    refs = []
    if report is None:
        args.flowers=args.flowers or "auto"
        chosen=args.style or args.look!="auto" or args.preset!="auto" or args.flowers=="on"
        if chosen:
            args.mode="Style only"
            args.blueprint=bool(args.style and args.blueprint)
            if args.ref:
                print("Style only. Attached references are inactive.")
        else:
            pool=list(args.ref or [])
            if any(not p.is_file() or p.resolve()==args.take for p in pool):
                raise SystemExit("Choose a readable reference different from your take.")
            if not pool:
                for folder in ("style reference", Path("style reference")/SAVED):
                    pool.extend(sorted(videos(folder),key=lambda p:p.stat().st_mtime,reverse=True))
            refs=list(dict.fromkeys(p.resolve() for p in pool if p.resolve()!=args.take))
            if not refs:
                raise SystemExit("Add a reference or choose a Style.")
            args.mode="Single reference" if len(refs)==1 else "Auto Mix"
            args.blueprint=True
        print("Editing mode:",args.mode,flush=True)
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
        return studio_pipeline.process(args,work,report,refs,cuts,fixes,meter)
