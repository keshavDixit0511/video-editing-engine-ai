"""Plan once, review, and render locally. Heavy inference never overlaps encoding."""
import json
import math
import wave
from copy import deepcopy
from fractions import Fraction
from pathlib import Path
import re
import subprocess

import art_direction as art
import creative
import decisions
import director_fx
from local_analysis import offline, signature, transcribe
import manual_media
import floral
import motion
import accents
import tracks
import presets
import quality
import render_clock
import reference_library
import short_sound
import short_timeline as tl
import short_type
import short_visuals

ROOT=Path(__file__).resolve().parent


def validate(plan,style,audio,assets):
    try:
        tracks.validate(plan.get("tracks",[]))
        if not 0<=plan.get("base_volume",100)<=200:
            raise ValueError("Main volume must be 0 to 200%.")
    except (ValueError,KeyError,TypeError) as error:
        raise SystemExit(f"Check Tracks — {error}") from error
    spans=plan["spans"]
    total=plan["frames"]
    floral.validate(plan.get("flowers"),total)
    if (not spans or not 1<=total<=5400 or sum(b-a for a,b in spans)!=total
            or any(not 0<=a<b<=len(audio) for a,b in spans)
            or any(a<c for (_,c),(a,_) in zip(spans,spans[1:]))):
        raise SystemExit("Invalid timeline. Use --remove to change the source cuts, then regenerate the plan.")
    if (not plan["captions"] and not plan.get("model_free") and not plan.get('captions_disabled')) or style["typeface"] not in creative.FONTS:
        raise SystemExit("The plan needs captions and a supported font.")
    if not (0.25<=style["shot"]<=20 and 32<=style["font"]<=150 and
            len(style["accent"])==3 and all(isinstance(c,int) and 0<=c<=255 for c in style["accent"])):
        raise SystemExit("Check the font size, shot interval and accent in the plan.")
    for l,t,r,b in plan.get("protected_boxes",[]):
        if not (0<=l<r<=1080 and 0<=t<b<=1920):
            raise SystemExit("Invalid protected area.")
    for anchor in plan.get("caption_anchors",{}).values():
        if len(anchor)!=2 or not all(isinstance(x,int) for x in anchor):
            raise SystemExit("Invalid caption anchor.")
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
        design=title.get("design")
        if design and not (190<=design["height"]<=410 and .39<=design["x"]<=.61 and .16<=design["y"]<=.33
                           and -1<=design["drift"]<=1 and len(design["rgb"])==3 and all(0<=x<=255 for x in design["rgb"])):
            raise SystemExit("Invalid reference title settings.")
    if any(not 0<=v<=.045 for _,v in plan.get("reference_zoom",[])):
        raise SystemExit("Invalid reference zoom.")
    for name,count in (("reference_zoom",2),("zoom_keys",2),("area_keys",5),("track_keys",5)):
        last=-1
        for key in plan.get(name,[]):
            if len(key)!=count or not last<key[0]<total:
                raise SystemExit("Invalid motion keyframe.")
            last=key[0]
            if count==2 and not 0<=key[1]<=1:
                raise SystemExit("Invalid zoom keyframe.")
            if count==5 and not (0<=key[1]<key[3]<=1080 and 0<=key[2]<key[4]<=1920):
                raise SystemExit("Invalid protection keyframe.")
    for item in plan["callouts"]:
        if "card" in item:
            kind=item.get("category")
            label=item.get("label","")
            if (kind not in presets.TEXT or (item["card"],item.get("palette")) not in presets.CATEGORIES[kind]
                    or not 0<=item["frame"]<item["end"]<=total or not 0<len(label)<=44
                    or (kind=="Statistic" and not (label.rstrip("%").isdecimal() and int(label.rstrip("%"))<=100))):
                raise SystemExit("Check the card template and timing.")
        if "shape" in item and not (item["shape"] in accents.SHAPES and item.get("color") in accents.COLORS
                and item.get("entry") in accents.ENTRIES and item.get("slot") in accents.SLOTS
                and 0<=item["frame"]<total):
            raise SystemExit("Check the motion graphic settings.")
    for e in plan["events"]:
        if (e["kind"] not in motion.KINDS or not 0<=e["frame"]<total
                or not 2<=e.get("duration",8)<=30 or not 0<=e.get("strength",1)<=1):
            raise SystemExit("Invalid transition in the edit plan.")
    end=0
    for shot in sorted(plan["cutaways"],key=lambda s:s["frame"]):
        if (shot.get("placement","auto") not in art.PLACEMENTS or shot["frame"]<end
                or not isinstance(shot.get("match_frame",0),int) or shot.get("match_frame",0)<0
                or not isinstance(shot["frame"],(int,float)) or not isinstance(shot["end"],(int,float))):
            raise SystemExit("Check B-roll position and remove overlapping inserts.")
        end=shot["end"]
        path=(assets/shot["asset"]).resolve()
        if (path.parent!=assets.resolve() or not path.is_file() or not 0<=shot["frame"]<shot["end"]<=total
                or path.suffix.lower() not in director_fx.IMAGES|director_fx.MOVIES):
            raise SystemExit("B-roll must be a local image or clip in the chosen asset folder.")


def render_view(plan,notes):
    """Resolve deleted words and dependent graphics without destroying undo data."""
    if not render_clock.all_cuts(plan):
        return plan
    result=deepcopy(plan)
    result["events"]=render_clock.visible_events(plan)
    flowers=result.get("flowers")
    if flowers and flowers.get("timing")=="music":
        end=render_clock.shifted(plan,plan["frames"])
        flowers["ticks"]=[t for t in flowers["ticks"] if t<end]+[end]
        flowers["continuous"]=True
    result["captions"]=[]
    changed=set()
    for line in plan["captions"]:
        before=short_type.timed_words(line["words"])
        kept=short_type.surviving_words(line["words"],plan)
        if len(kept)!=len(before):
            changed.add(line["frame"])
            for w in before:
                if (render_clock.shifted(plan,w["end"])-render_clock.shifted(plan,w["start"])<=1e-7
                    and tl.sensitive(w["word"])):
                    t=render_clock.shifted(plan,w["start"])/30
                    notes.append(f"Check meaning at {t:.3f}s. Frame cut removed “{w['word'].strip()}”.")
        if not kept:
            continue
        if any(render_clock.shifted(plan,w["end"])-render_clock.shifted(plan,w["start"])
               <w["end"]-w["start"]-1e-6 for w in kept):
            notes.append(f"Cut inside a word near {render_clock.shifted(plan,line['frame'])/30:.2f}s. Check the caption.")
        result["captions"].append(dict(line,words=kept,text=" ".join(w["word"].strip() for w in kept),
                                       frame=kept[0]["start"],end=kept[-1]["end"]))
    if changed:
        result.pop("caption_anchors",None)
        result["titles"]=[t for t in plan["titles"] if t.get("custom") or t.get("caption_frame",t["frame"]) not in changed]
        result["callouts"]=[c for c in plan["callouts"] if "shape" in c or ("card" in c and not c.get("linked")) or c["frame"] not in changed]
        result["cutaways"]=[c for c in plan["cutaways"] if c.get("reason")=="manual" or c["frame"] not in changed]
        notes.append("Removed cut words and suppressed automatic graphics linked to changed captions.")
    return result


def process(args,work,report,refs,cuts,fixes,meter):
    take = args.take
    source = signature(take)
    window = args.seconds*2+15
    if report is not None:
        recipe = report["recipe"]
        if recipe["signature"] != source:
            raise SystemExit("Source recording changed. Generate a new plan.")
        window = recipe.get("window", window)
    elif args.best:
        window = max(300,window)
    video,sound=quality.probe(take)
    dims=quality.dimensions(video)
    print("Analyzing",take.name,flush=True)
    audiofile=work/"recording.wav"
    duration=video.get("duration")
    if duration is None and sound is None:
        duration=subprocess.check_output(["ffprobe","-v","error","-show_entries","format=duration",
                                          "-of","csv=p=0",str(take)],text=True).strip()
    known_duration=duration and duration!='N/A'
    if known_duration:
        window=min(window,float(duration)-args.start)
    if window<=0:
        raise SystemExit("The selected start is beyond the video.")
    channels=min(2,sound.get("channels",1)) if sound else 1
    source_args=(["-ss",str(args.start),"-i",str(take),"-map","0:a:0"] if sound else
                 ["-f","lavfi","-i","anullsrc=r=48000:cl=mono"])
    audio_filters="aresample=48000:async=1:first_pts=0"
    if known_duration and sound:
        audio_filters+=",apad"
    subprocess.run(["ffmpeg","-nostdin","-v","error",*source_args,"-t",str(window),
        "-af",audio_filters,"-ac",str(channels),"-c:a","pcm_s16le",str(audiofile)],check=True)
    with wave.open(str(audiofile)) as wav:
        samples=wav.getnframes()
    audio=tl.read_audio(audiofile)
    ident=dict(file=source,start=args.start,duration=samples/tl.RATE,channels=channels)
    silent=not audio.any()
    flower_mode=getattr(args,"flowers","auto")
    model_free=args.model_free or (report["timeline"].get("model_free",False) if report else silent)
    observations=(manual_media.measure(take,args.start,ident["duration"]) if model_free
                  else offline("scan",work,dict(**ident,dims=dims)))
    if report is not None:
        style=report["style"]
        if args.look is not None:
            art.override(report,"look",args.look)
        if args.speaker is not None:
            art.override(report,"speaker",args.speaker)
        plan=report["timeline"]
        for field,key in (("font","typeface"),("motion","caption_motion"),("grade","grade_name")):
            value=getattr(args,field)
            if value!="auto":
                style[key]=value
                recipe.setdefault("controls",{})[field]=value
        if "grade_name" in style and plan.get("grade") is not None:
            plan["grade"]=director_fx.grade(observations,style)
        music=recipe["music"]
        music=Path(music) if music else None
        if music and not music.is_file():
            raise SystemExit("The selected music file is missing. Regenerate the plan.")
        args.sfx=recipe["sfx"]
        args.no_clean=recipe["no_clean"]
        args.music_db=recipe["music_db"]
    else:
        if args.style:
            obj=json.loads(args.style.read_text(encoding="utf8"))
            style=obj.get("style",obj)
            style.setdefault("typeface","Segoe UI Black")
        elif refs:
            frame_paths={} if getattr(args,"blueprint",False) else None
            library=reference_library.candidates(refs,take,frame_paths=frame_paths)
            if len(library)==1:
                args.mode="Single reference"
            if args.ref and len(library)!=len(refs):
                raise SystemExit("An attached reference is duplicated or unreadable. Check References and rebuild.")
        else:
            style=art.standalone("clean" if args.look=="auto" else args.look)
        profiles=[item[0] for item in library] if refs else style.get("measurements",[])
        allow_flowers=flower_mode!="off" and (not refs or bool(args.ref) or all(p.get("floral") for p in profiles))
        # Music edits need no speech model. Retain sidecar subtitles and vision tracking.
        portrait=flower_mode=="on" or (flower_mode=="auto" and bool(profiles) and all(p.get("floral") for p in profiles))
        speech=portrait and getattr(args,"preserve_speech",False) and not model_free
        transcript=(manual_media.subtitles(take,args.start,ident["duration"]) if model_free or (portrait and not speech)
                    else transcribe(audiofile,work,args.language,args.hint,ident))
        if allow_flowers and not transcript["segments"] and flower_mode=="auto" and any(p.get("floral") for p in profiles):
            transcript=manual_media.subtitles(take,args.start,ident["duration"])
            portrait=True
        if portrait:
            model_free=args.model_free
            transcript["preserve_timing"]=True
        whole=[(math.ceil(a*tl.FPS)/tl.FPS,math.floor(b*tl.FPS)/tl.FPS) for a,b in cuts]
        spans,words,changes,review,story=decisions.editorial(audio,transcript,observations,args.seconds,
            whole,args.keep_retakes or model_free or portrait,args.best,args.tight and not (model_free or portrait))
        if args.start and not model_free and not portrait and words:
            review.append([0,"Check the first word. Speech recognition starts at the selected time."])
        if fixes:
            for w in words:
                w["word"]=re.sub(r"[\w\u0900-\u097f]+",lambda m:fixes.get(m[0].casefold(),m[0]),w["word"])
        seconds=sum(b-a for a,b in spans)/tl.FPS
        if refs:
            active=[s for s in observations if any(a<=s["t"]*tl.FPS<b for a,b in spans)]
            style=reference_library.select(library,words,seconds,active or observations,frame_paths=frame_paths,allow_flowers=allow_flowers)
            if not allow_flowers and any(p.get("floral") for p in profiles):
                style["flower_skip"]="Flowers disabled." if flower_mode=="off" else "Mixed library. Select the flower clip explicitly to include its overlay."
            print("Reference mix:",", ".join(k+" from "+v["reference"] for k,v in style["sources"].items()),flush=True)
        style=decisions.preferences(style,"balanced" if args.pace=="learned" and (args.ref or not refs) else args.pace)
        style["mode"]=getattr(args,"mode","Style only")
        base_type={k:style[k] for k in ("typeface","font")}
        art.direct(style,args.look)
        story["notes"].append(creative.direct(style,args,"".join(w["word"] for w in words),True))
        reference_rate=(style["sound_reference"]["onset_rate"] if "sound_reference" in style else
                        sum(r.get("onset_rate",0) for r in style["measurements"])/len(style["measurements"]))
        music,beats=short_sound.choose(ROOT,"off" if (portrait or args.ref or not refs) and args.music=="auto" else args.music,seconds,style["shot"],reference_rate)
        offset,beats=short_sound.align(beats,spans)
        if refs:
            style["sections"]=reference_library.sections(style,words,seconds)
        if args.polish:
            plan=decisions.choose_rhythm(words,spans,style,observations,beats,not args.no_titles,audio)
        else:
            plan=decisions.arrange(words,spans,style,observations,beats,not args.no_titles)
        plan["frame_cuts"]=render_clock.manual_edges(spans,cuts)
        plan["model_free"]=model_free
        if portrait and not transcript["segments"]:
            plan["captions_disabled"]=True
        import numpy as np
        peaks=np.sqrt(tl.frame_power(audio))
        wave_scale=max(1,float(np.percentile(peaks,98)))
        plan["waveform"]=np.clip(np.rint(np.sqrt(np.concatenate([peaks[a:b] for a,b in spans])/wave_scale)*10),0,10).astype(int).tolist()
        plan["music_offset"]=offset
        if not args.no_broll and not portrait and refs and not args.ref:
            plan["cutaways"]=director_fx.cutaways(args.broll,plan,work)
        if refs and args.ref:
            # Automatic number cards and generic titles have no reference evidence.
            plan["callouts"]=[]
            keys=style["blueprint"].get("Captions",style["blueprint"])["keys"]
            if args.no_titles or sum(bool(k["ink"] and k["ink"]["height"]>.18) for k in keys)<2:
                plan["titles"]=[]
        if style.get("layout"):
            if args.blueprint:
                plan["events"]=[e for e in plan["events"] if e.get("reason")=="manual"]
            import style_layout
            try:
                slots=style_layout.adapt(plan,style["layout"],not args.no_titles,bool(args.style))
            except (ValueError,KeyError,TypeError,IndexError) as err:
                raise SystemExit("Invalid reference layout. Choose a different reference.") from err
            story["notes"].append(f"Reused saved motion. {slots} slots available in Template for your own text or media.")
        if getattr(args,"polish",False):
            story["notes"].append(presets.polish(plan,style,observations))
        if getattr(args,"blueprint",False):
            import blueprint
            if not style.get("blueprint"):
                raise SystemExit("Choose a style saved with Frame Blueprint or select a video reference.")
            summary=blueprint.apply(plan,style,observations,not args.no_titles)
            story["notes"].append(summary)
        match=max((p for p in style["measurements"] if p.get("floral")),
                  key=lambda p:p["floral"].get("petals",0),default=None)
        if flower_mode=="on" or (flower_mode=="auto" and match):
            profile=match["floral"] if match else dict(intensity=.55)
            reason="Manual selection"
            if flower_mode=="auto":
                evidence="saved floral template" if profile.get("saved") else f"{profile['petals']} petal-shaped highlight changes"
                reason=f"{match['reference']} ({evidence})"
            style["flower_reason"]=reason
            if flower_mode=="on" or all(p.get("floral") for p in profiles):
                plan["events"]=[e for e in plan["events"] if e.get("reason") in ("manual","saved reference") or e.get("locked")]
                args.no_clean=True
            story["notes"].append(floral.arrange(plan,profile))
            print("Flowers:",reason,flush=True)
        plan["grade"]=None if args.no_grade else director_fx.grade(observations,style)
        for hook in story["hook_options"]:
            for field in ("start","end"):
                hook[field]=round(hook[field]+args.start,3)
        if sum(s["turn"] for s in observations)>len(observations)*.22:
            review.append([0,"Frequent head turns. Review framing."])
        controls={"preserve-speech":getattr(args,"preserve_speech",False),"look":args.look,"flowers":flower_mode,"blueprint":getattr(args,"blueprint",False),"polish":getattr(args,"polish",False),"model-free":model_free,"preset":args.preset,"motion":args.motion,"grade":args.grade,"font":args.font,
                  "language":args.language or "auto","pace":args.pace,"remove":", ".join(args.remove),
                  "fix":", ".join(args.fix),"no-broll":args.no_broll,"no-titles":args.no_titles,
                  "tight":args.tight,"best":args.best}
        backend=("SRT" if transcript["segments"] else "Off") if model_free or (portrait and not speech) else "Faster Whisper small, INT8"
        report=dict(source=take.name,style=style,timeline=plan,story=story,speech_backend=backend,
            recipe=dict(controls=controls,base_type=base_type,refs=[str(p.resolve()) for p in args.ref or []],
                        speaker=args.speaker,take=str(take),signature=source,start=args.start,seconds=args.seconds,window=window,
                        broll=str(args.broll.resolve()),music=str(music) if music else None,
                        sfx=args.sfx,no_clean=args.no_clean,music_db=args.music_db),
            analyzed_seconds=len(audio)/tl.FPS,output_seconds=round(seconds,3),
            removed_source_seconds=[[round(x+args.start,3),round(y+args.start,3),why] for x,y,why in changes],
            review_source_seconds=[[round(x+args.start,2),why] for x,why in review],
            caption_fixes=fixes,original_transcript=transcript["text"])
    import projects
    projects.identify(report)
    if plan.get("blueprint_version"):
        plan["auto_caption_motion"]=report["recipe"].get("controls",{}).get("motion","auto")=="auto"
    if model_free:
        plan["model_free"]=True
        plan["titles"]=[]
        report["recipe"].setdefault("controls",{})["model-free"]=True
    plan["pad_samples"]=len(audio)*tl.STEP-samples if plan["spans"] and plan["spans"][-1][1]==len(audio) else 0
    if plan.get("grade") and report["recipe"].get("controls",{}).get("polish"):
        plan["grade"]["light_keys"]=director_fx.shot_light(plan["spans"],observations,style.get("grade_amount",1))
    plan["platform"]=getattr(args,"platform",None) or plan.get("platform","auto")
    if plan["platform"] not in ("auto","reels","shorts","tiktok"):
        raise SystemExit("Unknown caption safe area.")
    plan["channels"]=channels
    plan["allow_silence"]=silent and not music
    validate(plan,style,audio,args.broll)
    plan["interpolate"]=args.interpolate or plan.get("interpolate",False)
    for key in ("benchmark-gpu","stabilize"):
        plan[key]=getattr(args,key.replace("-","_"),False) or plan.get(key,False)
    plan["ramp"]=args.ramp or plan.get("ramp",False)
    render_clock.configure(plan,video,args.fps,args.width,args.preview,args.precise_preview)
    report["output_seconds"]=round(render_clock.shifted(plan,plan["frames"])/tl.FPS,5)
    speaker=report["recipe"].get("speaker","")
    art.arrange_graphics(plan,speaker)
    report["graphics_notes"]=[]
    if plan.get("template_slots"):
        report["graphics_notes"].append(f"{len(plan['template_slots'])} empty Template slots will be skipped on export.")
    if silent:
        report["graphics_notes"].append("No recorded sound. Using visual timing and any supplied subtitles.")
    if plan.get("flowers"):
        report["graphics_notes"].append("Flowers. "+style.get("flower_reason","Manual selection"))
        if model_free:
            report["graphics_notes"].append("Using a fixed flower position without face tracking or background segmentation.")
    if model_free:
        report["graphics_notes"].append("Center crop with a fixed text exclusion zone. Use Frames to protect additional areas.")
        if not plan["captions"] and not plan.get('captions_disabled'):
            report["graphics_notes"].append(f"For captions, add {take.stem}.srt beside the video and rebuild the plan.")
        elif report.get("speech_backend")=="SRT":
            report["graphics_notes"].append("Word timing is estimated within subtitle cues. Review before exporting.")
    if 0 < plan["source_fps"] < float(Fraction(plan["render_rate"]))-.15:
        if plan["interpolate"]:
            report["graphics_notes"].append("Motion interpolation enabled. Check for artifacts around moving hands.")
        else:
            report["graphics_notes"].append("Export rate exceeds the recording. Camera frames repeat while effects run at export FPS.")
    if plan["render_size"][0]>1080:
        dims=quality.dimensions(video,plan["render_size"][0])
        if any(a<b for a,b in zip(dims,plan["render_size"])):
            report["graphics_notes"].append("The source is smaller than the requested canvas. Camera detail will be upscaled.")
    if speaker and not plan.get("lower_third"):
        report["graphics_notes"].append("No clear reading window for the speaker name. Shorten an opening insert or hide titles.")
    if any(t["frame"]==t["end"] for t in plan["titles"]):
        report["graphics_notes"].append("A background title was hidden to keep the insert clear.")
    count=sum(not e.get("covered") for e in plan["events"])
    print(f"Plan: {len(plan['spans'])} sections, {count} transitions, {len(plan['cutaways'])} cutaways.",flush=True)
    outputs={}
    if not args.plan_only:
        plan=render_view(plan,report["graphics_notes"])
        assets=report["recipe"].get("assets")
        if assets is not None:
            if any(not Path(a["path"]).is_file() for a in assets if a["kind"]!="reference"):
                raise SystemExit("Relink missing branding or sound assets in Projects and revisions.")
            plan["project_assets"]=assets
        art.arrange_graphics(plan,speaker)
        duration=plan["frames"]
        groups=[c["words"] for c in plan["captions"]]
        tl.audio_edit(work/"edit.wav",audio,plan["spans"])
        polish=bool(report["recipe"].get("controls",{}).get("polish")) and not args.no_clean
        if args.preview and getattr(args,"proxy",False):
            plan["preview_proxy"]=True
        else:
            plan.pop("preview_proxy",None)
        plan["audio_polish"]=polish
        short_sound.mix(ROOT,work,plan,music,args.music_db,not args.no_clean,args.sfx)
        plan.pop("track_notes",None)
        tracks.audio(plan,work/"mix.wav")
        short_sound.finish_mix(work/"mix.wav",plan,polish)
        tiles=short_type.captions(work,groups,style,duration,plan["captions"],plan.get("lower_third"),plan)
        import render_resume
        attempt=quality.encoder(args.cpu)
        stats=segments=None
        if not args.preview:
            audio_hash=render_resume.digest(work/"mix.wav")
            key=render_resume.picture_key(plan,style,take,args.start,args.broll,observations,attempt)
            stats=render_resume.reuse_picture(work,key,audio_hash)
        if stats is None:
            titles=short_type.title_masks(work,style,plan["titles"],plan["render_size"][0])
            if any(e["kind"]=="type-window" for e in plan["events"]):
                import blueprint
                windows=blueprint.window_masks(work,plan,style)
            else:
                windows={}
        repaired=False
        resumed=0
        while stats is None:
            fx=director_fx.Effects(plan,args.broll,style,observations)
            fx.transition.windows=windows
            print("Rendering with",attempt,flush=True)
            try:
                stats=short_visuals.frames(work,take,args.start,dims,titles,style,plan,fx,attempt,args.preview,tiles)
                resumed+=stats.get('resumed_frames',0)
                stats['resumed_frames']=resumed
                segments=stats.pop("segments",None)
                corrections=stats.pop("corrections")
                # One bounded correction pass. Reuse anchors for later previews and exports.
                if corrections and not repaired:
                    if segments:
                        segments.clear()
                    plan.setdefault("caption_anchors",{}).update(corrections)
                    print("Stabilizing caption placement across the shot",flush=True)
                    stats=None
                    repaired=True
                    continue
                stats["layout_retries"]=int(repaired)
                break
            except (BrokenPipeError,short_visuals.EncodingError):
                if attempt=="cpu":
                    raise SystemExit("Software encoding failed. Check disk space and FFmpeg.")
                attempt="cpu"
                print("Hardware encoder stopped. Retrying with software encoding.",flush=True)
        if not args.preview:
            stats["audio_hash"]=audio_hash
            stats["picture_key"]=render_resume.picture_key(plan,style,take,args.start,args.broll,observations,attempt)
        target=work/"short.mp4"
        expected=stats.pop("pixel_samples",None)
        stats.update(quality.verify(target,plan,args.preview,expected))
        stats["issues"].extend(quality.coverage_issues(plan,stats.get("coverage",{})))
        stats["issues"].extend(dict.fromkeys(plan.get("track_notes",[])))
        stats["issues"].extend(plan.get("audio_notes",[]))
        if segments:
            if not stats["issues"]:
                segments.retain()
            segments.clear()
        if stats["hidden_cards"]:
            stats["issues"].append(f"Template hidden on {stats['hidden_cards']} frames to protect the subject.")
        if stats["tracking_stops"]:
            stats["issues"].append("Region tracking stopped at a cut or lost detail. The last box was held. Add another tracking box.")
        if stats["detected_faces"]<.65*stats["face_checks"]:
            stats["issues"].append("Face unavailable at several checks. Review the crop.")
        if stats["unplaced_frames"]:
            stats["issues"].append(f"Text hidden on {stats['unplaced_frames']} frames with no safe space. Review the crop.")
        if stats["tracking_fallback_frames"]>stats["frames"]*.25:
            stats["issues"].append("Limited face visibility. Check the fallback text placement.")
        if stats["unstable_captions"]:
            stats["issues"].append("Caption moved during a phrase. Check placement in Frames.")
        if stats["mask_misses"]:
            stats["issues"].append("Some masked titles were suppressed for readability.")
        if plan["cutaways"] and not stats["cutaway_frames"]:
            stats["issues"].append("B-roll could not be decoded.")
        stats["cover_frame"]=max(0,min(report["output_seconds"]*30-2,
            render_clock.shifted(plan,quality.cover_frame(plan,observations))))
        outputs[".cover.jpg"]=quality.cover(work,stats["cover_frame"])
        stats["issues"].extend(note for note in report["graphics_notes"] if note.startswith("Check meaning"))
        stats["normalization"]=plan["normalization"]
        stats["channels"]=plan["channels"]
        stats["hum_hz"]=plan.get("hum_hz")
        stats["cleanup_frames"]=plan.get("cleanup_frames",0)
        stats["issues"]=list(dict.fromkeys(stats["issues"]))
        stats["review_required"]=bool(stats["issues"] or report["review_source_seconds"])
        if stats["review_required"] and not args.preview:
            stats["review_digest"]=reference_library.digest(target)
        coverage=stats.get("coverage",{})
        stats["quality_summary"]=dict(
            frames_verified=stats.get("frames",0),decoded_checkpoints=stats.get("decoded_samples",0),
            contrast_corrected_frames=coverage.get("Caption contrast",[0])[0],
            layout_retries=stats.get("layout_retries",0),
            flower_samples=coverage.get("Bloom samples",[0])[0],
            visible_samples=coverage.get("Visible blooms",[0])[0],
            held_cues=sum(e.get("reason")=="held after cut (beat conflict)" for e in plan["events"]),
            review_count=len(stats["issues"])+len(report["review_source_seconds"]))
        report["checks"]=stats
        sheet=work/"review.jpg"
        outputs.update({".mp4":target,".review.jpg":sheet})
        if (work/"short.srt").stat().st_size:
            outputs[".srt"]=work/"short.srt"
        print(f"Checked {report['output_seconds']:.2f}s. Review flags: {len(stats['issues'])+len(report['review_source_seconds'])}.",flush=True)
    else:
        report.pop("checks",None)
    report.pop("archive_status",None)
    report["performance"]=meter.results()
    path=work/"edit.json"
    path.write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding="utf8")
    outputs[".edit.json"]=path
    return outputs
