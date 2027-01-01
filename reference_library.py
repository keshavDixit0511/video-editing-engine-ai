"""Select complementary style sources and keep finished edits as reusable, local examples."""
from collections import Counter
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import shutil
from statistics import median
import subprocess
from tempfile import TemporaryDirectory

ROOT=Path(__file__).resolve().parent
SAVED="Studio edits"
FIELDS=("shot","words","font","typeface","caption_y","accent","transition","punch","title_interval","look","grade_name","caption_motion")
ROLES={"Pacing":("shot","title_interval"),"Captions":("words","font","typeface","caption_y"),
       "Motion":("transition","punch"),"Color":("accent",),"Sound":()}


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def template(report):
    """Record the final edit choices, without source paths, dialogue or a nested family tree."""
    style=report["style"]
    from render_clock import visible_events
    timeline=dict(report["timeline"],events=visible_events(report["timeline"]))
    out={key:deepcopy(style[key]) for key in FIELDS if key in style}
    out.setdefault("typeface","Segoe UI Black")
    transitions=[x["kind"] for x in timeline["events"] if not x.get("covered") and x["kind"] in ("whip","wipe","push","rack")]
    if transitions:
        out["transition"]=Counter(transitions).most_common(1)[0][0]
    selected=style["measurements"]
    color=style.get("color_reference",selected[0])
    sound=style.get("sound_reference",selected[0])
    from render_clock import shifted
    profile=dict(seconds=shifted(timeline,timeline["frames"])/30,shot=out["shot"],caption_y=out["caption_y"],
                 text_height=out["font"]/2350,caption_samples=len(timeline["captions"]),
                 motion=median(p["motion"] for p in selected),accent=out["accent"],
                 zoom=out["punch"],slide=.09 if out["transition"]=="whip" else 0,
                 density=5 if out["typeface"]=="Impact" else 3,
                 cuts=[round(shifted(timeline,x["frame"])/30,3) for x in timeline["events"]],
                 light=color.get("light",120),contrast=color.get("contrast",52),
                 bgr=color.get("bgr",[120]*3),cut_on_sound=sound.get("cut_on_sound",0),
                 onset_rate=sound.get("onset_rate",0))
    if timeline.get("music_beats"):
        profile["onset_rate"]=len(timeline["music_beats"])/profile["seconds"]
    from style_layout import capture
    out["layout"]=capture(timeline)
    if style.get("blueprint"):
        out["blueprint"]=deepcopy(style["blueprint"])
    for k in ("grade_amount","strong_outline"):
        if k in style:
            out[k]=style[k]
    if timeline.get("flowers"):
        effect=timeline["flowers"]
        times=[t/30 if effect.get("timing")=="music" else shifted(timeline,t)/30 for t in effect["ticks"][:-1]]
        profile["floral"]=dict(times=sorted({round(t,3) for t in times if t<profile["seconds"]}),
                               intensity=effect["intensity"],saved=True)
    out["measurements"]=[profile]
    return out


def archive(video,report_path,folder,*,approved=False):
    """Publish a pair together. A crash cannot leave a partially copied MP4 as a candidate."""
    report=json.loads(report_path.read_text(encoding="utf8"))
    qa=report.get("checks",{})
    from render_clock import SIZES
    if not qa.get("full_decode") or qa.get("video") not in [[w,w*16//9] for w in SIZES]:
        return None
    if qa.get("issues") or qa.get("review_required") or report.get("review_source_seconds"):
        if not approved or qa.get("review_digest")!=digest(video):
            return None
    folder.mkdir(parents=True,exist_ok=True)
    fingerprint=digest(video)
    base=folder/video.stem
    index=1
    while True:
        prefix=base.name if index==1 else f"{base.name}-{index}"
        output=folder/(prefix+".mp4")
        meta=folder/(prefix+".style.json")
        if not output.exists() and not meta.exists():
            break
        if output.is_file() and meta.is_file() and digest(output)==fingerprint:
            try:
                saved=json.loads(meta.read_text(encoding="utf8"))
                if (saved.get("digest")==fingerprint and
                        saved.get("style",{}).get("layout",{}).get("version")==2):
                    return output
            except ValueError:
                pass
        index+=1
    settings=template(report)
    settings["measurements"][0]["reference"]=output.name
    item=dict(schema=1,digest=fingerprint,style=settings)
    with TemporaryDirectory(dir=folder) as tmp:
        tmp=Path(tmp)
        shutil.copyfile(video,tmp/"finished.mp4")
        (tmp/"style.json").write_text(json.dumps(item,indent=2,ensure_ascii=False),encoding="utf8")
        (tmp/"style.json").rename(meta)
        (tmp/"finished.mp4").rename(output)
    return output


def save_final(args,output,report,folder):
    if args.task!="edit" or args.plan_only or args.preview:
        return None
    return archive(output,report,folder/SAVED)


def cached_digest(path,cache):
    info=path.stat()
    key=hashlib.sha256(json.dumps([str(path.resolve()),info.st_size,info.st_mtime_ns,info.st_ctime_ns]).encode()).hexdigest()
    file=cache/(key+".id")
    if file.is_file():
        return file.read_text().strip()
    value=digest(path)
    file.write_text(value)
    return value


def candidates(paths,take,cache=None,*,frame_paths=None):
    import reference_style
    cache=cache or ROOT/".cache"/"references"
    cache.mkdir(parents=True,exist_ok=True)
    seen={cached_digest(take,cache)}
    items=[]
    for path in paths:
        try:
            identity=cached_digest(path,cache)
            if identity in seen:
                continue
            sidecar=path.with_suffix(".style.json")
            original=None
            if sidecar.is_file():
                data=json.loads(sidecar.read_text(encoding="utf8"))
                if data.get("schema")==1 and data.get("digest")==identity:
                    original=data["style"]
            if original:
                profile=original["measurements"][0]
            else:
                saved=cache/(identity+".v6.json")
                if saved.exists():
                    profile=json.loads(saved.read_text(encoding="utf8"))
                else:
                    print("Measuring",path.name,flush=True)
                    profile=reference_style.sample(path)
                    temp=saved.with_suffix(f".{os.getpid()}.tmp")
                    temp.write_text(json.dumps(profile),encoding="utf8")
                    temp.replace(saved)
            label=(SAVED+"/" if path.parent.name==SAVED else "")+path.name
            profile["reference"]=label
            if profile["seconds"]<.6:
                continue
            settings=original or reference_style.combine([profile])
            if frame_paths is not None:
                frame_paths[id(profile)]=path
            items.append((profile,settings,bool(original)))
            seen.add(identity)
        except (OSError,ValueError,KeyError,TypeError,IndexError,subprocess.CalledProcessError,SystemExit) as e:
            print("Skipping reference",path.name,str(e),flush=True)
    if frame_paths is not None and not items:
        raise SystemExit("Frame Blueprint needs a readable reference distinct from your take.")
    if frame_paths is None and len(items)<2:
        raise SystemExit("Add at least two distinct readable reference videos. Duplicate copies and your raw take do not count.")
    return items


def select(items,words,seconds,observations,*,frame_paths=None,allow_flowers=True):
    """Score each role against this take, and avoid one previous edit crowding out all originals."""
    speed=len(words)/max(1,seconds) if words else 2.4
    target=max(1.25,min(4.1,6.3/max(speed,1)))
    light=median(s["light"] for s in observations)
    contrast=median(s["contrast"] for s in observations)
    hands=[p[1] for s in observations for p in s.get("hands",[])]
    face=median(s.get("face_bottom",.43) for s in observations)
    length=median(len(w["word"].strip()) for w in words) if words else 5
    scores=[]
    for p,settings,_ in items:
        lane=settings["caption_y"]
        crowded=sum(abs(y-lane)<.1 for y in hands)/max(1,len(hands))
        legibility=min(1,p["caption_samples"]/max(3,p["seconds"]*.55))
        pace=1/(1+abs(settings["shot"]-target))
        motion=min(1,p["motion"]/19+p.get("zoom",0)*2)
        depth=min(p["seconds"]/8,1)
        sample_bonus=.05*depth
        scores.append({
          "Pacing":.78*pace+.17*min(len(p["cuts"])/3,1)+sample_bonus,
          "Captions":.48*legibility+.18*(lane>face+.08)+.12*(1-crowded)
                      +.17*min(1,18/(settings["words"]*(length+1)))+sample_bonus,
          "Motion":.65*(1-abs(motion-min(.92,speed/4)))+.25*pace+sample_bonus,
          "Color":.4/(1+abs(p.get("light",120)-light)/65)+.25/(1+abs(p.get("contrast",52)-contrast)/30)
                  +.25*bool(p.get("accent"))+sample_bonus,
          "Sound":.5/(1+abs(p.get("onset_rate",0)-speed*.7))+.2*p.get("cut_on_sound",0)
                  +.25*bool(p.get("onset_rate"))+sample_bonus})
    assignments={}
    selected=set()
    originals={i for i,x in enumerate(items) if not x[2]}
    result={}
    scans={}
    labels=Counter(p["reference"].casefold() for p,_,_ in items)
    for index,(p,_,_) in enumerate(items):
        if labels[p["reference"].casefold()]>1:
            p["reference"]+=f" (clip {index+1})"
    for role,fields in ROLES.items():
        pool=list(range(len(items)))
        if len(originals)>=2 and selected-originals:
            pool=[i for i in pool if i in originals or i in selected]
        if role in ("Motion","Pacing","Captions"):
            pool=[i for i in pool if not items[i][0].get("floral")] or pool
        def penalty(i):
            p=items[i][0]
            if role=="Motion":
                return min(.24,p.get("acceleration",0)*.7+abs(p["shot"]-result["shot"])*.035)
            if role=="Captions":
                return max(0,p.get("text_occupancy",0)-.8)*.4
            if role=="Color":
                return max(0,p.get("brightness_range",0)-85)/600
            return 0
        fit={i:scores[i][role]-penalty(i) for i in pool}
        best=max(fit.values())
        # Only break a close caption tie in favour of a complementary source.
        ties=[i for i in pool if best-fit[i]<=.025 and i not in selected and items[i][0]["caption_samples"]>=3]
        i=max(ties if role=="Captions" and ties else pool,key=lambda n:(fit[n],n in selected))
        reused=i in selected
        selected.add(i)
        p,s,_=items[i]
        rank=1+sum(other[role]>scores[i][role] for other in scores)
        if role=="Pacing":
            pacing_index=i
        if frame_paths is not None and role in ("Motion","Pacing","Captions"):
            import blueprint
            try:
                if i not in scans:
                    scans[i]=blueprint.extract(frame_paths[id(p)])
                if role=="Pacing":
                    result["blueprint"]=deepcopy(scans[i])
                elif i!=pacing_index:
                    result["blueprint"][role]=scans[i]
            except (ValueError,OSError,blueprint.cv2.error) as error:
                raise SystemExit(f"Frame Blueprint analysis failed: {error}") from error
        if role=="Pacing":
            edges=[0,*p.get("cuts",[]),p["seconds"]]
            lengths=[b-a for a,b in zip(edges,edges[1:]) if .33<=b-a<=12]
            if len(lengths)>=2:
                result["rhythm"]=[round(max(.45,min(2,d/median(lengths))),3) for d in lengths[:48]]
            basis=f"At {speed:.1f} words/s" if words else "Using a default pace without subtitles"
            why=(f"{basis}, the target was {target:.1f}s per shot. "
                 f"This clip ranked {rank} overall at {s['shot']:.1f}s per shot. Detected cuts: {len(p['cuts'])}.")
        elif role=="Captions":
            lane=s["caption_y"]
            overlap=sum(abs(y-lane)<.1 for y in hands)
            why=(("Selected for caption fit and legibility. " if len(items)>1 else "Single reference. ")
                 + ("Limited text detected, so default sizing applies. " if p["caption_samples"]<3 and not items[i][2] else "")
                 + f"{s['words']} words per group. "
                 + (f"{overlap} of {len(hands)} hand positions near the initial line." if hands else "No hand points detected."))
        elif role=="Motion":
            why=(f"Compared movement and shot rhythm with the target pace. "
                 f"Suggested effect: {s['transition']}, with up to {s['punch']:.0%} extra zoom.")
        elif role=="Color":
            why=(f"Brightness {p.get('light',120):.0f} vs {light:.0f} in your take, "
                 f"contrast {p.get('contrast',52):.0f} vs {contrast:.0f}. "
                 f"Accent #{''.join(f'{v:02X}' for v in s['accent'])}.")
        else:
            why=(f"{p.get('onset_rate',0):.1f} sound accents/s vs a {speed*.7:.1f} target. "
                 "This guides automatic music selection. Reference audio is never copied.")
        if role=="Captions" and ties and fit[i]<best:
            why+=" A different clip scored within 0.025 of the best eligible fit."
        if len(pool)<len(items):
            why+=" Floral and saved-edit eligibility limited this role."
        why+=f" Compared {len(pool)} eligible clips. Adjusted fit {fit[i]:.2f}."
        cost=penalty(i)
        if role=="Motion":
            result["transition_frames"]=round(max(3,min(14,30*p.get("transition_window",.27))))
            why+=f" Estimated transition window {result['transition_frames']} timeline ticks."
        if role=="Captions" and "text_occupancy" in p:
            why+=f" Text visible in {p['text_occupancy']:.0%} of samples. Size ratio {p['text_hierarchy']:.1f}."
        assignments[role]=dict(compatibility_penalty=round(cost,3),reference=p["reference"],fit=round(scores[i][role],3),
                               rank=rank,reused=reused,why=why)
        result.update({k:s[k] for k in fields})
        if role=="Captions":
            for name in ("look","caption_motion"):
                if name in s:
                    result[name]=s[name]
        if role=="Motion" and items[i][2] and s.get("layout"):
            result["layout"]=deepcopy(s["layout"])
            assignments[role]["why"]+=" Studio 2 motion and replacement slots available."
        if role=="Color" and "grade_name" in s:
            result["grade_name"]=s["grade_name"]
        if role in ("Color","Sound"):
            result[role.lower()+"_reference"]=p
    if frame_paths is not None and allow_flowers:
        petals=[i for i,(p,_,_) in enumerate(items) if p.get("floral") and (i in originals or i in selected or len(originals)<2 or not selected-originals)]
        if petals:
            selected.add(max(petals,key=lambda i:items[i][0]["floral"].get("petals",0)))
    result["measurements"]=[items[i][0] for i in sorted(selected)]
    if not allow_flowers:
        result["measurements"]=[{k:v for k,v in p.items() if k!="floral"} for p in result["measurements"]]
    result["sources"]=assignments
    result["reference_count"]=len(items)
    result["speech_words_per_second"]=round(speed,2)
    return result


def sections(style,words,seconds):
    """Choose pacing and motion within the selected palette of references."""
    refs=style.get("measurements",[])
    if len(refs)<2 or seconds<4:
        return []
    end=round(seconds*30)
    bounds=[0]
    names=["Hook","Body","Close"]
    opening=min(105,end//4)
    for goal in (opening,end-min(135,end//4)):
        possible=[w["start"] for w in words if abs(w["start"]-goal)<=min(18,end//15)]
        bounds.append(min(possible,key=lambda t:abs(t-goal),default=goal))
    if end>=600:
        names.insert(2,"Development")
        bounds.insert(2,end//2)
    bounds.append(end)
    result=[]
    for name,a,b in zip(names,bounds,bounds[1:]):
        local=[w for w in words if a<=w["start"]<b]
        speed=len(local)*30/(b-a) if words else 2.4
        emphatic=any("?" in w["word"] or "!" in w["word"] for w in local)
        desired=min(4.5,max(1.1,6.3/max(1,speed)))
        desired*=dict(Hook=.72,Body=1.1,Development=.9,Close=1.24)[name]
        energy=min(1,speed/5+.15*emphatic+.2*(name=="Hook"))
        def score(p,desired=desired,energy=energy):
            return abs(p["shot"]-desired)+.7*abs(min(1,p["motion"]/19)-energy)
        ref=min(refs,key=score)
        rhythm=[t for t in ref.get("cuts",[]) if 0<t<ref["seconds"]]
        edges=[0,*sorted(rhythm),ref["seconds"]]
        gaps=[y-x for x,y in zip(edges,edges[1:]) if .4<y-x<10]
        cadence=median(gaps) if gaps else ref["shot"]
        shot=max(.8,min(5,style["shot"]*max(.6,min(1.5,(cadence+desired)/(2*max(1,ref["shot"]))))))
        motion=[row for row in ref.get("motion_samples",[]) if a/end<=row[0]/ref["seconds"]<b/end]
        travel=median(abs(x[1]) for x in motion) if motion else 0
        horizontal=median(x[2] for x in motion) if motion else 0
        vertical=median(x[3] for x in motion) if motion else 0
        transition="whip" if ref.get("slide",0)>.07 and energy>.65 else style["transition"]
        if max(abs(horizontal),abs(vertical))>.05 and energy>.55:
            transition=("right" if horizontal>0 else "left") if abs(horizontal)>abs(vertical) else ("down" if vertical>0 else "up")
        if name=="Close" and energy<.75:
            transition="match"
        result.append(dict(name=name,frame=a,end=b,reference=ref["reference"],shot=round(shot,3),
                           transition=transition,zoom_frames=round(max(7,min(24,20-180*travel))),
                           punch=round(min(.14,.5*(style["punch"]+ref.get("zoom",0))+min(.03,travel)),3),
                           why=f"{speed:.1f} words/s" if words else "Visual pace without subtitles"))
    return result
