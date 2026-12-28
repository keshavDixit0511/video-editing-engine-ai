"""Visual treatments for portrait edits. Reference rhythm and palette stay independent."""
from short_timeline import FPS

LOOKS = ("auto", "editorial", "impact", "clean")
PLACEMENTS = ("auto", "frame", "fill")
# Defaults for starting a project before a reference library exists.
PRESETS = {
    "editorial": dict(shot=3.2, words=4, font=98, typeface="Segoe UI", caption_y=.69,
                      accent=[255,194,105], transition="push", punch=.068, title_interval=6),
    "impact": dict(shot=1.7, words=2, font=120, typeface="Impact", caption_y=.65,
                   accent=[222,255,71], transition="wipe", punch=.104, title_interval=4),
    "clean": dict(shot=4, words=4, font=89, typeface="Segoe UI", caption_y=.70,
                  accent=[130,236,212], transition="match", punch=.045, title_interval=8),
}


def standalone(look):
    if look not in PRESETS:
        raise SystemExit("Choose a look or add at least two different reference videos for Auto Mix.")
    return dict(PRESETS[look], accent=list(PRESETS[look]["accent"]), look=look, reference_count=0, measurements=[dict(
        reference=look, motion=0, onset_rate=0, bgr=[120]*3, contrast=52, light=120)])


def direct(style, requested):
    """When mixing, keep the source's color. Only explicit overrides replace the caption font."""
    if requested != "auto":
        look = requested
        preset = PRESETS[look]
        style["typeface"] = preset["typeface"]
        style["font"] = round(.4*style["font"]+.6*preset["font"])
        reason = "Selected in Look. Caption font and size adjusted for this treatment."
    elif style.get("look") in PRESETS:
        look = style["look"]
        reason = "Reused the saved caption treatment."
    elif style["shot"] < 2 or style.get("speech_words_per_second",0) > 3.5:
        look, reason = "impact", "Fast speech or short shots favor compact uppercase type."
    elif style["shot"] >= 3.8:
        look, reason = "clean", "Long holds favor a quieter title and minimal framing."
    else:
        look, reason = "editorial", "Moderate pacing leaves room for a serif headline and framed inserts."
    style.update(look=look, look_reason=reason)
    return style


def override(report,key,value):
    """Reapply design settings to a saved plan without changing the cut list or text."""
    if key=="speaker":
        report["recipe"]["speaker"]=value
    elif key=="look":
        style=report["style"]
        base=report["recipe"].setdefault("base_type",{k:style[k] for k in ("typeface","font")})
        style.update(base)
        style.pop("look",None)
        direct(style,value)


def arrange_graphics(plan, speaker=""):
    """Resolve conflicts after every insert change while retaining the user's underlying cues."""
    shots = plan["cutaways"]
    for caption in plan["captions"]:
        caption.pop("render_y",None)
        if any(caption["frame"]<s["end"] and caption["end"]+6>s["frame"] for s in shots):
            caption["render_y"]=.721
    total = plan["frames"]
    for title in plan["titles"]:
        t = title["frame"]
        end = min(t+40, total)
        for shot in shots:
            if t < shot["end"] and shot["frame"] < end:
                end = max(t, shot["frame"])
        title["end"] = end if end-t >= 14 else t
    for event in plan["events"]:
        # Don't blur or wipe across the animated edge of an insert.
        event["covered"] = any(s["frame"]-6 <= event["frame"] < s["end"]+6 for s in shots)
    plan.pop("lower_third",None)
    if not speaker.strip():
        return
    name,_,role = speaker.partition("|")
    if not name.strip() or len(name.strip())>36 or len(role.strip())>52:
        raise SystemExit("Use a speaker name up to 36 characters and optional role up to 52.")
    # Leave a clean, uninterrupted reading window in the first eight seconds.
    occupied = [(s["frame"],s["end"]) for s in shots]
    occupied += [(h["frame"],h["end"]) for h in plan["titles"] if h["end"]>h["frame"]]
    occupied += [(c["frame"],c.get("end",c["frame"]+29)) for c in plan["callouts"]]
    start = 4
    for a,b in sorted(occupied)+[(total,total)]:
        if start > 8*FPS:
            break
        if a-start >= 42:
            end = min(a,start+85)
            captions = [c for c in plan["captions"] if c["frame"]<end and c["end"]+6>start]
            if all(c["y"]>=.55 for c in captions):
                for caption in captions:
                    caption["render_y"]=max(.665,caption.get("render_y",caption["y"]))
                plan["lower_third"] = dict(frame=start,end=end,name=name.strip(),role=role.strip())
                return
        start = max(b,start)


def place(plan, frame, asset, seconds, placement="auto",end_tick=None):
    """An explicit placement replaces intersecting automatic or manual inserts."""
    if placement not in PLACEMENTS or not 0 <= frame < plan["frames"] or not .5<=seconds<=15:
        raise ValueError("Choose an insert length of 0.5 to 15 seconds.")
    end = min(plan["frames"],frame+round(seconds*FPS) if end_tick is None else end_tick)
    shot = dict(frame=frame,end=end,asset=asset,placement=placement,reason="manual")
    for current in plan["cutaways"]:
        if current["asset"]==asset and current["frame"]==frame and "match_frame" in current:
            shot["match_frame"]=current["match_frame"]
    shots = [s for s in plan["cutaways"] if s["end"]<=frame or s["frame"]>=end]
    plan["cutaways"] = sorted(shots+[shot],key=lambda s:s["frame"])
    return shot
