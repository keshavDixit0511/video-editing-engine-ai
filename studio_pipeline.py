"""Plan once, review, and render locally. Heavy inference never overlaps encoding."""
import json
from pathlib import Path
import re
import subprocess

import art_direction as art
import decisions
import director_fx
from local_analysis import offline, signature
import quality
import reference_library
import short_sound
import short_timeline as tl
import short_type
import short_visuals
import vision_setup

ROOT=Path(__file__).resolve().parent


def validate(plan,style,audio,assets):
    spans=plan["spans"]
    total=plan["frames"]
    if (not spans or not 1<=total<=5400 or sum(b-a for a,b in spans)!=total
            or any(not 0<=a<b<=len(audio) for a,b in spans)
            or any(a<c for (_,c),(a,_) in zip(spans,spans[1:]))):
        raise SystemExit("Invalid timeline. Use --remove to change the source cuts, then regenerate the plan.")
    if not plan["captions"] or style["typeface"] not in ("Segoe UI","Segoe UI Black","Impact","Arial","Arial Black","Nirmala UI"):
        raise SystemExit("The plan needs captions and a supported font.")
    if not (0.25<=style["shot"]<=20 and 32<=style["font"]<=150 and
            len(style["accent"])==3 and all(isinstance(c,int) and 0<=c<=255 for c in style["accent"])):
        raise SystemExit("Check the font size, shot interval and accent in the plan.")
    prev=-1
    for line in plan["captions"]:
        if not (prev<line["frame"]<line["end"]<=total and .13<=line["y"]<=.77):
            raise SystemExit("Caption timing or placement is invalid.")
        prev=line["frame"]
        parts=line["text"].strip().split()
        if not parts:
            raise SystemExit("Caption text cannot be blank.")
        if len(parts)==len(line["words"]):
            for w,s in zip(line["words"],parts):
                w["word"]=" "+s
        else:
            line["words"]=[dict(start=line["frame"],end=line["end"],word=line["text"])]
    for title in plan["titles"]:
        if not 0<=title["frame"]<total or not title["word"].strip() or len(title["word"])>32:
            raise SystemExit("Check the headline text or timing.")
    for e in plan["events"]:
        if e["kind"] not in {"match","rack","wipe","push","whip","none"} or not 0<=e["frame"]<total:
            raise SystemExit("Invalid transition in the edit plan.")
    end=0
    for shot in sorted(plan["cutaways"],key=lambda s:s["frame"]):
        if (shot.get("placement","auto") not in art.PLACEMENTS or shot["frame"]<end
                or not isinstance(shot.get("match_frame",0),int) or shot.get("match_frame",0)<0
                or not isinstance(shot["frame"],int) or not isinstance(shot["end"],int)):
            raise SystemExit("Check B-roll position and remove overlapping inserts.")
        end=shot["end"]
        path=(assets/shot["asset"]).resolve()
        if (path.parent!=assets.resolve() or not path.is_file() or not 0<=shot["frame"]<shot["end"]<=total
                or path.suffix.lower() not in director_fx.IMAGES|director_fx.MOVIES):
            raise SystemExit("B-roll must be a local image or clip in the chosen asset folder.")


def process(args,work,recognize,take,refs,cuts,fixes,probe,dimensions,meter):
    vision_setup.check()
    video,_=probe(take)
    dims=dimensions(video)
    print("Analyzing",take.name,flush=True)
    audiofile=work/"recording.wav"
    window=max(300,args.seconds*2+15) if args.best else args.seconds*2+15
    if args.plan:
        window=json.loads(args.plan.read_text(encoding="utf8"))["recipe"].get("window",window)
    subprocess.run(["ffmpeg","-nostdin","-v","error","-ss",str(args.start),"-i",str(take),
        "-map","0:a:0","-t",str(window),"-af","aresample=48000:async=1:first_pts=0",
        "-ac","1","-c:a","pcm_s16le",str(audiofile)],check=True)
    audio=tl.read_audio(audiofile)
    ident=dict(file=signature(take),start=args.start,duration=len(audio)/tl.FPS)
    observations=offline("scan",work,dict(**ident,dims=dims))
    if args.plan:
        report=json.loads(args.plan.read_text(encoding="utf8"))
        if report["recipe"]["signature"]!=signature(take):
            raise SystemExit("Source recording changed. Generate a new plan.")
        style=report["style"]
        if args.look is not None:
            art.override(report,"look",args.look)
        if args.speaker is not None:
            art.override(report,"speaker",args.speaker)
        plan=report["timeline"]
        music=report["recipe"]["music"]
        music=Path(music) if music else None
        if music and not music.is_file():
            raise SystemExit("The selected music file is missing. Regenerate the plan.")
        args.sfx=report["recipe"]["sfx"]
        args.no_clean=report["recipe"]["no_clean"]
        args.music_db=report["recipe"]["music_db"]
    else:
        if args.style:
            obj=json.loads(args.style.read_text(encoding="utf8"))
            style=obj.get("style",obj)
            style.setdefault("typeface","Segoe UI Black")
        elif refs:
            library=reference_library.candidates(refs,take)
        else:
            style=art.standalone(args.look)
        backend="Faster Whisper small, INT8"
        try:
            transcript=offline("speech",work,dict(**ident,audio=str(audiofile),language=args.language,hint=args.hint))
        except subprocess.CalledProcessError:
            backend="Whisper base"
            print("Using local Whisper base fallback.",flush=True)
            transcript=json.loads(recognize(args,audiofile,work,"json").read_text(encoding="utf8"))
        spans,words,changes,review,story=decisions.editorial(audio,transcript,observations,args.seconds,
            cuts,args.keep_retakes,args.best,args.tight)
        for w in words:
            w["word"]=re.sub(r"[\w\u0900-\u097f]+",lambda m:fixes.get(m[0].casefold(),m[0]),w["word"])
        seconds=sum(b-a for a,b in spans)/tl.FPS
        if not args.style and refs:
            active=[s for s in observations if any(a<=s["t"]*tl.FPS<b for a,b in spans)]
            style=reference_library.select(library,words,seconds,active or observations)
            print("Reference mix:",", ".join(k+" from "+v["reference"] for k,v in style["sources"].items()),flush=True)
        style=decisions.preferences(style,args.pace)
        base_type={k:style[k] for k in ("typeface","font")}
        art.direct(style,args.look)
        reference_rate=(style["sound_reference"]["onset_rate"] if "sound_reference" in style else
                        sum(r.get("onset_rate",0) for r in style["measurements"])/len(style["measurements"]))
        music,beats=short_sound.choose(ROOT,args.music,seconds,style["shot"],reference_rate)
        offset,beats=short_sound.align(beats,spans)
        plan=decisions.arrange(words,spans,style,observations,beats,not args.no_titles)
        plan["music_offset"]=offset
        if not args.no_broll:
            plan["cutaways"]=director_fx.cutaways(args.broll,plan,work)
        plan["grade"]=None if args.no_grade else director_fx.grade(observations,style)
        for hook in story["hook_options"]:
            for field in ("start","end"):
                hook[field]=round(hook[field]+args.start,3)
        if sum(s["turn"] for s in observations)>len(observations)*.22:
            review.append([0,"Frequent head turns. Review framing."])
        controls={"language":args.language or "auto","pace":args.pace,"remove":", ".join(args.remove),
                  "fix":", ".join(args.fix),"no-broll":args.no_broll,"no-titles":args.no_titles,
                  "tight":args.tight,"best":args.best}
        report=dict(source=take.name,style=style,timeline=plan,story=story,speech_backend=backend,
            recipe=dict(controls=controls,base_type=base_type,refs=[str(p.resolve()) for p in args.ref or []],
                        speaker=args.speaker,take=str(take),signature=signature(take),start=args.start,seconds=args.seconds,window=window,
                        broll=str(args.broll.resolve()),music=str(music) if music else None,
                        sfx=args.sfx,no_clean=args.no_clean,music_db=args.music_db),
            analyzed_seconds=len(audio)/tl.FPS,output_seconds=round(seconds,3),
            removed_source_seconds=[[round(x+args.start,3),round(y+args.start,3),why] for x,y,why in changes],
            review_source_seconds=[[round(x+args.start,2),why] for x,why in review],
            caption_fixes=fixes,original_transcript=transcript["text"])
    validate(plan,style,audio,args.broll)
    speaker=report["recipe"].get("speaker","")
    art.arrange_graphics(plan,speaker)
    report["graphics_notes"]=[]
    if speaker and not plan.get("lower_third"):
        report["graphics_notes"].append("No clear reading window for the speaker name. Shorten an opening insert or hide titles.")
    if any(t["frame"]==t["end"] for t in plan["titles"]):
        report["graphics_notes"].append("A background title was hidden to keep the insert clear.")
    count=sum(not e.get("covered") for e in plan["events"])
    print(f"Plan: {len(plan['spans'])} sections, {count} transitions, {len(plan['cutaways'])} cutaways.",flush=True)
    outputs={}
    if not args.plan_only:
        duration=plan["frames"]
        groups=[c["words"] for c in plan["captions"]]
        tl.audio_edit(work/"edit.wav",audio,plan["spans"])
        short_sound.mix(ROOT,work,plan,music,args.music_db,not args.no_clean,args.sfx)
        short_type.captions(work,groups,style,duration,plan["captions"],plan.get("lower_third"))
        titles=short_type.title_masks(work,groups,style,plan["titles"])
        encoder=quality.encoder(args.cpu)
        for attempt in ([encoder,"cpu"] if encoder=="nvenc" else ["cpu"]):
            fx=director_fx.Effects(plan,args.broll,style,observations)
            print("Rendering with",attempt,flush=True)
            try:
                stats=short_visuals.frames(work,take,args.start,dims,plan["spans"],groups,titles,style,plan,fx,attempt,args.preview)
                break
            except (BrokenPipeError,short_visuals.EncodingError):
                if attempt=="cpu":
                    raise SystemExit("Software encoding failed. Check disk space and FFmpeg.")
                print("Hardware encoder stopped. Retrying with software encoding.",flush=True)
        target=work/"short.mp4"
        stats.update(quality.verify(target,plan,args.preview,probe))
        if stats["detected_faces"]<.65*stats["face_checks"]:
            stats["issues"].append("Face unavailable at several checks. Review the crop.")
        if stats["mask_misses"]:
            stats["issues"].append("Some masked titles were suppressed for readability.")
        if plan["cutaways"] and not stats["cutaway_frames"]:
            stats["issues"].append("B-roll could not be decoded.")
        stats["cover_frame"]=quality.cover_frame(plan,observations)
        outputs[".cover.jpg"]=quality.cover(work,stats["cover_frame"])
        report["checks"]=stats
        sheet=quality.contact(work,duration/30)
        outputs.update({".mp4":target,".srt":work/"short.srt",".review.jpg":sheet})
        print(f"Checked {duration/30:.2f}s. Review flags: {len(stats['issues'])+len(report['review_source_seconds'])}.",flush=True)
    else:
        report.pop("checks",None)
    report["performance"]=meter.results()
    path=work/"edit.json"
    path.write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding="utf8")
    outputs[".edit.json"]=path
    return outputs
