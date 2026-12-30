"""Make the edit explainable. Speech plan positions use 30 ticks per second."""
import json
import re
from difflib import SequenceMatcher
from pathlib import Path

import creative
import numpy as np

from short_timeline import FPS, key, phrases, plan, speech_words

ROOT = Path(__file__).resolve().parent
PREFS = ROOT / ".studio"
SPEED = {"quiet":1.45, "balanced":1, "energetic":.72}
HOOK = set("why how stop secret imagine mistake what never best biggest here's problem truth wait watch avoid क्या क्यों कैसे गलती सबसे".split())
CTA = set("subscribe follow save share try comment start join download बताओ करो आज".split())
FILLERS = {"uh","um","umm","uhh","erm","hmm","अं","उम्म"}
COMMON = set("have what than here with from they this will when really your just that then into about there were their next like the are you and for was our".split())


def tokens(text):
    return set(re.findall(r"(?:[^\W_]|[\u0900-\u0963])+",text.casefold()))


def sentences(transcript):
    current = []
    for w in speech_words(transcript):
        if current and (w["start"]-current[-1]["end"]>.62 or w["end"]-current[0]["start"]>9):
            yield current
            current = []
        current.append(w)
        if w["word"].strip().endswith((".", "!", "?", "\u0964")):
            yield current
            current = []

    if current:
        yield current


def story(transcript, observations):
    results = []
    for group in sentences(transcript):
        a,b = group[0]["start"],group[-1]["end"]
        text = "".join(w["word"] for w in group).strip()
        samples = [x["quality"] for x in observations if a<=x["t"]<=b]
        quality = float(np.mean(samples)) if samples else .5
        confidence = float(np.mean([w.get("probability",.8) for w in group]))
        score = (1.6*bool(tokens(text)&HOOK)+.9*("?" in text)+.8*bool(re.search(r"\d",text))
                 +min(len(group)/6,1)+confidence+quality)
        results.append(dict(start=a,end=b,text=text,score=round(score,3),
                            quality=round(quality,2),
                            confidence=round(confidence,2)))
    return results


def openings(sections,cuts,seconds,duration):
    """Rank usable starts by the following window as well as its first sentence."""
    candidates=[]
    for i,s in enumerate(sections):
        if any(a<s["end"] and b>s["start"] for a,b,*_ in cuts):
            continue
        stop=min(duration,s["start"]+seconds)
        if s["end"]>stop:
            continue
        speech=0
        last=s
        for j in range(i,len(sections)):
            part=sections[j]
            if part["end"]>stop:
                break
            if any(a<part["end"] and b>part["start"] for a,b,*_ in cuts):
                continue
            speech+=part["end"]-part["start"]
            last=part
        complete=last["text"].endswith((".","!","?","।"))
        score=s["score"]+min(1,speech/seconds)+.6*complete
        if s["confidence"]<.55 or s["quality"]<.32:
            score-=1
        reason=f"{speech:.1f}s speech" + (" · sentence ending" if complete else " · check ending")
        candidates.append(dict(s,score=round(score,3),reason=reason))
    return sorted(candidates,key=lambda s:-s["score"])


def editorial(audio, transcript, observations, seconds, manual, keep, best, tight):
    sections = story(transcript,observations)
    cuts = list(manual)
    flags, reasons = [],[]
    for part in transcript.get("trimmed",[]):
        flags.append([0,f"Check meaning. Start time falls inside “{part}” in the supplied subtitles."])
    for left,right in zip(sections,sections[1:]):
        a,b = left["text"].casefold(),right["text"].casefold()
        similarity = SequenceMatcher(None,a,b).ratio()
        if min(len(a.split()),len(b.split()))>=3 and similarity>=.65:
            if any(ch.isdigit() for ch in a+b) or tokens(a+b)&{"never","not","नहीं","मत","nahi","without"}:
                if a!=b:
                    flags.append([left["start"],"Compare numbers or negations before choosing between these takes."])
            difference=.55*(left["confidence"]-right["confidence"])+.45*(left["quality"]-right["quality"])
            suggestion=("First take scored higher." if difference>.08 else
                        "Second take scored higher." if difference<-.08 else "Similar clarity.")
            flags.append([left["start"],"Similar takes. Check the meaning of both lines. "+suggestion])
            if (not keep and a==b and not a.endswith(("!","?")) and right["start"]-left["end"]>.22
                    and left["quality"]>right["quality"]+.2 and left["confidence"]>.8):
                # Preserve the better first take. Don't also drop it in the restart detector.
                cuts.append((right["start"],right["end"],"lower-quality repeated take"))
                reasons.append("Second identical take was less clear on camera.")
    # Flag unfinished restarts without automatically deleting new details or negations.
    for left,right in zip(sections,sections[1:]):
        first,second=left["text"].casefold().split(),right["text"].casefold().split()
        if (2<=len(first)<len(second) and first[:2]==second[:2]
                and right["start"]-left["end"]<3 and not left["text"].endswith((".","!","?"))):
            flags.append([left["start"],"Possible unfinished start. Compare the next sentence."])
    for s in sections:
        if s["quality"]<.32:
            flags.append([s["start"],"Check focus, framing or gaze. Consider a cutaway."])
        if re.search(r"\b(i mean|let me (restart|repeat)|scratch that|sorry|sorry again|फिर से)\b",s["text"],re.I):
            flags.append([s["start"],"Possible self-correction. Check before removing."])
    hooks = openings(sections,cuts,seconds,len(audio)/FPS)
    if best and len(audio)/FPS > seconds and hooks:
        options = [s for s in hooks if s["start"]<=len(audio)/FPS-.72*seconds]
        if options:
            start = max(0,options[0]["start"]-.14)
            previous=max((s["end"] for s in sections if s["end"]<=options[0]["start"]),default=0)
            if start<previous:
                start=options[0]["start"]
            cuts.append((0,start,"selected opening"))
            reasons.append(f"Start on a strong sentence near {start:.2f}s. Keep subsequent dialogue in order.")
    if tight:
        words = list(speech_words(transcript))
        for i,w in enumerate(words[1:-1],1):
            if (key(w) in FILLERS and w.get("probability",0)>.7 and
                    w["start"]-words[i-1]["end"]>.12 and words[i+1]["start"]-w["end"]>.12):
                cuts.append((w["start"]-.04,w["end"]+.04,"isolated hesitation"))
                reasons.append("Isolated hesitation at %.2fs" % w["start"])
    spans,words,changes,review = plan(audio,transcript,seconds,cuts,keep)
    # Keep contextual advice separate from automatic changes.
    endtext = "".join(w["word"] for w in words[-14:])
    if words and not tokens(endtext)&CTA:
        reasons.append("Consider ending on a specific takeaway or a short invitation.")
    if sum(b-a for a,b in spans)<min(len(audio),seconds*FPS)*.6:
        flags.append([0,"Much of the selected window was removed. Check context and pauses."])
    review.extend(flags)
    return spans,words,changes,review,dict(hook_options=hooks[:3],notes=reasons)


def preferences(style,pace):
    if pace=="learned":
        path = PREFS/"favorites.json"
        if not path.exists():
            raise SystemExit("Save a favorite edit in the dashboard first.")
        likes = json.loads(path.read_text(encoding="utf-8"))
        for k in ("shot","punch","title_interval","words","caption_y","font"):
            value = float(np.average([s[k] for s in likes],weights=range(1,len(likes)+1)))
            style[k] = round(value) if k in ("font","words") else round(value,3)
        for k in ("accent","transition","typeface","look","caption_motion","grade_name"):
            if k in likes[-1]:
                style[k]=likes[-1][k]
    else:
        style["shot"] = round(max(.85,style["shot"]*SPEED[pace]),2)
        style["title_interval"] *= SPEED[pace]
        style["punch"] = min(.14,style["punch"]/SPEED[pace])
    return style


def favorite(report):
    data = json.loads(Path(report).read_text(encoding="utf-8"))
    path = PREFS/"favorites.json"
    likes = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    likes.append({k:v for k,v in data["style"].items() if k in (
        "shot","punch","title_interval","words","caption_y","font","transition","accent","typeface","look","caption_motion","grade_name")})
    PREFS.mkdir(exist_ok=True)
    path.write_text(json.dumps(likes[-12:],indent=2),encoding="utf-8")


def caption_lane(window, baseline, previous, frame):
    """Prefer a stable lane that clears the face and moving hands."""
    risk = max(s.get("face_bottom",.45) for s in window)
    def cost(y):
        crossings = sum(any(.09<x<.91 and abs(hy-y)<.095 for x,hy in s.get("hands",[])) for s in window)
        switch = .17 if previous and abs(y-previous["y"])>.01 and frame-previous["end"]<12 else 0
        return abs(y-baseline)+switch+max(0,risk+.085-y)*20+.48*crossings/len(window)
    return min((baseline,.735,.635,.57), key=cost)


def arrange(words,spans,style,observations,music_beats,graphics=True):
    groups = phrases(words,style["words"])
    frames = [i for a,b in spans for i in range(a,b)]
    total = len(frames)
    joins = np.cumsum([b-a for a,b in spans])[:-1].tolist()
    events, headings, lines, callouts = [], [], [], []
    def section(t):
        return next((s for s in style.get("sections",[]) if s["frame"]<=t<s["end"]),style)
    interval = round(FPS*section(0)["shot"])
    last = -interval
    baseline = min(.735,max(.57,style["caption_y"]))
    for g in groups:
        t = g[0]["start"]
        if t>=total:
            continue
        text = "".join(w["word"] for w in g).strip()
        sample = min(observations,key=lambda x:abs(x["t"]-frames[t]/FPS),default={})
        # Score a phrase's whole exposure. A single passing hand shouldn't make the text bounce.
        last_frame=frames[min(total-1,g[-1]["end"]+4)]
        window=[s for s in observations if frames[t]<=s["t"]*FPS<=last_frame] or [sample]
        hands = sample.get("hands",[])
        y = caption_lane(window, baseline, lines[-1] if lines else None, t)
        emphasis = bool(tokens(text)&HOOK or re.search(r"\d|[!?]",text))
        lines.append(dict(frame=t,text=text,y=round(y,3),emphasis=emphasis,
                          end=g[-1]["end"],exact=g[0].get('cue') is not None,words=g,source_frame=frames[t]))
        candidates = [w["word"].strip().strip(",.!?;:।") for w in g]
        candidates = [w for w in candidates if 3<=len(w)<=14 and w.casefold() not in COMMON]
        percent = re.search(r"(?<!\d)(100|[1-9]?\d)\s*%",text)
        fact=creative.cue(text)
        if graphics and fact and total-t>=22 and (not callouts or t-callouts[-1]["frame"]>=50):
            callouts.append(dict(frame=t,percent=None,anchor=[.78,.43],fact=fact))
        elif graphics and not percent and total-t>=18 and candidates and (not callouts or t-callouts[-1]["frame"]>=30) and (not headings or t-headings[-1]["frame"]>=style["title_interval"]*FPS):
            headings.append(dict(frame=0 if t<=8 else t,caption_frame=t,word=max(candidates,key=len).upper(),
                                 reason="opening keyword" if not headings else "new thought"))
        elif graphics and total-t>=22 and (not callouts or t-callouts[-1]["frame"]>105):
            if (percent or (hands and min(p[1] for p in hands)<.62)) and all(abs(t-h["frame"])>=42 for h in headings):
                callouts.append(dict(frame=t,percent=int(percent[1]) if percent else None,
                                     anchor=hands[0] if hands else [.78,.43]))
        interval=round(FPS*section(t)["shot"])
        anchor = next((j for j in joins if abs(j-t)<9),None)
        if anchor is None and (t-last<interval*(.8 if emphasis else 1.18) or t<interval):
            continue
        center = anchor if anchor is not None else t
        beat = min(music_beats,key=lambda m:abs(m-center),default=center)
        if abs(beat-center)<=4 and anchor is None:
            center=beat
        if not (7<center<total-8 and center-last>=max(15,interval*.53)):
            continue
        if anchor is None and not emphasis and center not in music_beats:
            continue
        kind = section(t)["transition"] if anchor is not None else "push"
        events.append(dict(frame=center,kind=kind,reason="join" if anchor is not None else
                           ("musical accent" if center in music_beats else "phrase emphasis")))
        last=center
    if not groups:
        # Give uncaptioned recordings the reference rhythm without guessing speech.
        rhythm=style.get("rhythm") or [1]
        at=0
        for idx in range(total):
            interval=round(FPS*section(at)["shot"])
            at+=max(15,round(interval*rhythm[idx%len(rhythm)]))
            if at>=total-8:
                break
            beat=min(music_beats,key=lambda m:abs(m-at),default=at)
            t=beat if abs(beat-at)<=4 else at
            if 8<t<total-8 and all(abs(t-j)>max(16,.65*interval) for j in joins):
                kind=section(t)["transition"] if style.get("rhythm") and idx%3==2 else "push"
                events.append(dict(frame=t,kind=kind,reason="reference pace"))
    for j in joins:
        if 8<j<total-8 and all(abs(e["frame"]-j)>max(16,.65*interval) for e in events):
            events.append(dict(frame=j,kind="match",reason="preserve natural jump"))
    if "transition_frames" in style:
        for event in events:
            if event["kind"] not in ("match","push","none"):
                event["duration"]=style["transition_frames"]
    return dict(frames=total,spans=spans,events=sorted(events,key=lambda e:e["frame"]),
                captions=lines,titles=headings,callouts=callouts,cutaways=[],music_beats=music_beats)

def choose_rhythm(words,spans,style,observations,beats,graphics,audio):
    """Compare presentation plans without changing retained speech or manual cuts."""
    from short_timeline import frame_power
    power=np.sqrt(frame_power(audio))
    energy=np.concatenate([power[a:b] for a,b in spans])
    high=max(1,float(np.percentile(energy,78)))
    source=np.concatenate([np.arange(a,b) for a,b in spans])
    target=max(18,round(FPS*style["shot"]))
    pauses=[b["start"] for a,b in zip(words,words[1:])
            if b["start"]-a["end"]>=5 or a["word"].rstrip().endswith((".","!","?","।"))]
    def crowded(t):
        sample=min(observations,key=lambda s:abs(s["t"]*FPS-source[t]),default={})
        return bool(sample.get("turn") or len(sample.get("hands",[]))>=2)

    variants={}
    candidates=[]
    for name,factor in (("Reference",1.),("Spacious",1.32),("Brisk",.77)):
        profile=dict(style,shot=style["shot"]*factor)
        profile["sections"]=[dict(s,shot=s["shot"]*factor) for s in style.get("sections",[])]
        plan=arrange(words,spans,profile,observations,beats,graphics)
        if name=="Spacious":
            last=-2*target
            for event in plan["events"]:
                t=event["frame"]
                if event["kind"] in ("match","none"):
                    continue
                if t-last<target or crowded(t):
                    event.update(kind="match",reason="leave space for speech or gesture")
                else:
                    last=t
        elif name=="Brisk":
            # Only accent real boundaries, leaving breathing room at both ends.
            for t in pauses:
                if t<18 or t>=len(energy)-20 or crowded(t):
                    continue
                if any(abs(e["frame"]-t)<max(24,target*.7) for e in plan["events"]):
                    continue
                if any(abs(t-b)<4 for b in beats) or energy[t]>=high:
                    plan["events"].append(dict(frame=t,kind="push",reason="accent after pause"))
            plan["events"].sort(key=lambda e:e["frame"])
        events=[e for e in plan["events"] if e["kind"] not in ("match","none")]
        identity=tuple((e["frame"],e["kind"]) for e in events)
        equivalent=variants.setdefault(identity,name)
        accents=busy=0
        last=-target
        for e in events:
            t=e["frame"]
            aligned=any(abs(t-b)<=3 for b in beats) or any(abs(t-p)<=4 for p in pauses)
            accents+=int(aligned or max(energy[max(0,t-2):t+3],default=0)>high)
            busy+=int(t-last<max(16,target*.52) or crowded(t))
            last=t
        goal=max(0,round(len(energy)/target)-1)
        score=round(1.2*accents-2.5*busy-.85*abs(len(events)-goal)-.4*(equivalent!="Reference"),3)
        candidates.append((dict(name=name,same_as=equivalent if equivalent!=name else None,score=score,transitions=len(events),aligned=accents,busy=busy),plan))
    best,plan=max(candidates,key=lambda pair:pair[0]["score"])
    plan["rhythm_review"]=dict(selected=best["name"],choices=[row for row,_ in candidates])
    return plan
