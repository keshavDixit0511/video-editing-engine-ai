"""Speech planning uses 30 ticks per second. Frame cuts use the export clock."""
from bisect import bisect_right
import math
import re
import wave

import numpy as np

FPS = 30
RATE = 48000
STEP = RATE // FPS


def read_audio(path):
    with wave.open(str(path), "rb") as wav:
        channels=wav.getnchannels()
        assert wav.getframerate()==RATE and channels in (1,2) and wav.getsampwidth()==2
        data = np.frombuffer(wav.readframes(wav.getnframes()), "<i2")
    stride=STEP*channels
    if len(data)%stride:
        data=np.pad(data,(0,-len(data)%stride))
    return data.reshape(-1,STEP,2) if channels==2 else data.reshape(-1,STEP)


def audio_edit(path, audio, spans):
    with wave.open(str(path), "wb") as out:
        channels=2 if audio.ndim==3 else 1
        out.setparams((channels,2,RATE,0,"NONE",""))
        fade = (.5-.5*np.cos(np.linspace(0,np.pi,240)))[:,None]
        for a, b in spans:
            piece = audio[a:b].copy().reshape(-1,channels)
            piece[:240] = piece[:240]*fade
            piece[-240:] = piece[-240:]*fade[::-1]
            out.writeframesraw(piece)


def frame_power(audio):
    # Sum the squares per frame without allocating a float copy of the entire take.
    audio=audio.reshape(len(audio),-1)
    return np.einsum("ij,ij->i", audio, audio, dtype=np.float64) / audio.shape[1]


def speech_words(transcript):
    return (w for s in transcript["segments"] for w in s.get("words", []) if w["word"].strip())


def key(word):
    return re.sub(r"[^\w\u0900-\u0963]", "", word["word"].casefold())


def sensitive(text):
    return bool(re.search(r"(?<!\w)(?:no|never|not|without|cannot|नहीं|मत|नही|nahi|nahin)(?!\w)|n['’]t\b|\d",text,re.I))


def plan(audio, transcript, seconds, manual=(), keep_repeats=False):
    n = len(audio)
    if n < 9:
        raise SystemExit("This take is too short.")
    level = 10*np.log10(frame_power(audio)+1) - 90.31
    quiet = level < np.clip(np.percentile(level, 15)+7, -48, -33)
    words = [dict(w) for w in speech_words(transcript) if w["start"] < n/FPS]
    manual_text = transcript.get('manual', False)
    if transcript.get("preserve_timing") or (manual_text and np.all(quiet)):
        quiet[:]=False
    if not manual_text and (not words or np.all(quiet)):
        raise SystemExit("No clear speech detected. Check the audio or try --language en or hi.")
    keep = np.ones(n, dtype=bool)
    changes, review = [], []

    def remove(a, b, why):
        a, b = max(0, int(a)), min(n, int(b))
        if a < b:
            keep[a:b] = False
            changes.append([round(a/FPS, 3), round(b/FPS, 3), why])

    # Keep a little room for breaths. A low-energy interval inside a
    # high-confidence spoken word shouldn't cut a quiet syllable in half.
    if manual_text:
        # Protect supplied speech even where the recording is very quiet.
        for w in words:
            quiet[max(0,int(w["start"]*FPS)):math.ceil(w["end"]*FPS)]=False
    # Keep quiet intervals with changing voice-band energy. Work on small
    # blocks so long takes never need a spectrogram for the whole recording.
    if manual_text and not words:
        for start in range(0,n,240):
            block=audio[start:start+240]
            if block.ndim==3:
                block=block.mean(axis=2)
            band=np.abs(np.fft.rfft(block*np.hanning(STEP),axis=1))[:,4:134]
            activity=np.sqrt(np.mean(band**2,axis=1))
            floor=max(60,np.percentile(activity,10))
            active=(activity>floor*3)&(level[start:start+len(block)]>-58)
            quiet[start:start+len(block)]&=~active
    # Preserve quiet breath-length gaps inside speech. Ignore isolated low-level meter flutter.
    if n>=5 and not manual_text:
        near_floor=level<np.clip(np.percentile(level,15)+10,-45,-30)
        isolated=quiet[:-2] & quiet[2:] & near_floor[1:-1]
        for w in words:
            isolated[max(0,int(w["start"]*FPS)-1):math.ceil(w["end"]*FPS)]=False
        quiet[1:-1]|=isolated
    # Do not let edge trimming remove a quiet but confidently timed word.
    if not manual_text:
        for w in words:
            if w.get("probability",1)>.65:
                a=max(0,math.floor(w["start"]*FPS))
                b=min(n,math.ceil(w["end"]*FPS))
                if a<b and (quiet[:a].all() or quiet[b:].all()) and quiet[a:b].any():
                    quiet[a:b]=False
                    review.append([a/FPS,"Check quiet speech at the edge of the recording."])
    edges = np.flatnonzero(np.diff(np.r_[False, quiet, False])).reshape(-1, 2)
    for a, b in edges:
        if a == 0:
            stop=b-4
            for w in reversed(words):
                left,right=math.floor(w["start"]*FPS),math.ceil(w["end"]*FPS)
                if left<stop<right and right-left<=FPS:
                    stop=left
            remove(0, stop, "opening silence")
        elif b == n:
            start=a+7
            for w in words:
                left,right=math.floor(w["start"]*FPS),math.ceil(w["end"]*FPS)
                if left<start<right and right-left<=FPS:
                    start=right
            remove(start, n, "closing silence")
        elif b-a >= 23:
            if any(w["start"]*FPS < b-5 and w["end"]*FPS > a+5
                   and w.get("probability", 1) > .65 for w in words):
                review.append([round(a/FPS, 2), "quiet speech or pause"])
            else:
                remove(a+5, b-5, "pause")

    keys = list(map(key, words))
    i = 0
    while i < len(words):
        w = words[i]
        if w.get("probability", 1) < .48 or keys[i] in {"um", "uh", "umm", "oops", "sorry", "retake"}:
            review.append([round(w["start"], 2), "check wording: " + w["word"].strip()])
        repeat = next((k for k in range(min(12,(len(words)-i)//2), 1,-1)
                       if keys[i:i+k] == keys[i+k:i+2*k] and all(keys[i:i+k])), 0)
        if repeat:
            second = words[i+repeat]["start"]
            boundary = words[i+repeat-1]
            phrase = "".join(x["word"] for x in words[i:i+repeat]).strip()
            review.append([round(w["start"], 2), "possible repeated take: " + phrase])
            # Only delete an exact immediate restart, separated by real silence.
            protected=any(reason and reason[0]=="lower-quality repeated take" and a<=second<b
                          for a,b,*reason in manual)
            if (not keep_repeats and not protected and not phrase.endswith(("!","?")) and repeat >= 3 and len(set(keys[i:i+repeat])) >= 3
                    and second - boundary["end"] >= .22 and second-w["start"] < 9
                    and quiet[int(boundary["end"]*FPS):int(second*FPS)].sum() >= 5
                    and min(x.get("probability", 1) for x in words[i:i+2*repeat]) > .55):
                remove(round(w["start"]*FPS), round(second*FPS)-2, "exact restart: "+phrase)
            i += repeat
        else:
            i += 1
    for start, end, *detail in manual:
        remove(round(start*FPS), round(end*FPS), detail[0] if detail else "manual")

    # Pick an ending at a sentence break or gap near the requested limit.
    track = np.r_[0, np.cumsum(keep)]
    limit = round(seconds*FPS)
    if track[-1] > limit and manual_text:
        stop=int(np.searchsorted(track,limit))
        for w in words:
            if w["start"]*FPS < stop < w["end"]*FPS:
                stop=int(w["start"]*FPS)
                if track[stop]<8:
                    raise SystemExit("Increase the duration to include a complete subtitle word.")
                break
        remove(stop,n,"duration limit")
    elif track[-1] > limit:
        endings, breaks = [], []
        for j, w in enumerate(words):
            end = round(w["end"]*FPS)
            if end>n or end<=0:
                continue
            if 0 < track[end] <= limit:
                endings.append(end)
                if (w["word"].endswith((".", "!", "?", "।")) or
                        (j+1 < len(words) and words[j+1]["start"]-w["end"] > .38)):
                    breaks.append(end)
        if not endings:
            raise SystemExit("No full words fit. Choose a later --start or a longer --seconds.")
        end = breaks[-1] if breaks and track[breaks[-1]] > limit*.62 else endings[-1]
        # A breath can extend the ending, but never include the start of a new word.
        stop = min(n, end+min(3, limit-int(track[end])))
        for word in words:
            start=round(word["start"]*FPS)
            if start>=end:
                stop=min(stop,start)
        while True:
            overlap=[round(w["start"]*FPS) for w in words
                     if round(w["start"]*FPS)<stop<round(w["end"]*FPS)]
            if not overlap:
                break
            stop=max(0,min(overlap))
            if track[stop]<8:
                raise SystemExit("Increase the duration to avoid splitting overlapping words.")
        remove(stop, n, "duration limit")
    spans = np.flatnonzero(np.diff(np.r_[False, keep, False])).reshape(-1,2).tolist()
    manual_edges={round(t*FPS) for start,end,*why in manual if not why or why[0]=="manual" for t in (start,end)}
    for a,b in spans:
        if b-a < 3 and a not in manual_edges and b not in manual_edges:
            remove(a,b,"tiny fragment")
    spans = np.flatnonzero(np.diff(np.r_[False,keep,False])).reshape(-1,2).tolist()
    track = np.r_[0,np.cumsum(keep)]
    ends = [b for _,b in spans]
    final = []
    for w in words:
        a = max(0, min(n-1, round(w["start"]*FPS)))
        b = min(n,max(a+1,round(w["end"]*FPS)))
        # Whisper can include the preceding silence in a word timestamp.
        voiced = np.flatnonzero(~quiet[a:b] & keep[a:b])
        if not manual_text and len(voiced) and voiced[0] >= 4:
            a += int(voiced[0])
        if track[b]-track[a] < 1:
            continue
        start, end = int(track[a]), int(track[b])
        if final and start <= final[-1]["start"]:
            final[-1]["word"] += w["word"]
            final[-1]["end"] = max(final[-1]["end"],end)
        else:
            final.append(dict(word=w["word"], start=start, end=end,
                              cue=w.get('cue'),segment=bisect_right(ends,a)))
    if (not final and not manual_text) or track[-1] < 8:
        raise SystemExit("Too little usable speech. Check the take and selected time range.")
    clipped = np.count_nonzero(audio >= 32760) + np.count_nonzero(audio <= -32760)
    if clipped > .0003 * audio.size:
        review.append([0, "audio may be clipped"])
    # Inspect effective cuts, including automatically removed pauses and restarts.
    removed=np.flatnonzero(np.diff(np.r_[False,~keep,False])).reshape(-1,2)
    for w in words:
        a,b=round(w["start"]*FPS),round(w["end"]*FPS)
        if b<=a:
            continue
        for x,y in removed:
            overlap=min(b,y)-max(a,x)
            name=w["word"].strip().istitle() and w["word"].strip().isalpha() and not w["word"].strip() in {"The","This","That","And"}
            if overlap>0 and (overlap<b-a or sensitive(w["word"]) or (name and x>0 and y<n)):
                reason="shortened" if overlap<b-a else "removed"
                review.append([max(0,a/FPS),f"Check meaning. Cut {reason} “{w['word'].strip()}”."])
                break
    return spans, final, changes, review


def phrases(words, count):
    groups, group = [], []
    units={"%","kg","km","cm","mm","ms","fps","gb","mb","hours","minutes","seconds","percent","लाख","करोड़","प्रतिशत"}
    for i,w in enumerate(words):
        text = "".join(x["word"] for x in group) + w["word"]
        if group and (len(text.strip()) > 21 or w["start"]-group[-1]["end"] > 11
                      or w.get('cue') != group[-1].get('cue')
                      or w["segment"] != group[-1]["segment"]):
            groups.append(group)
            group = []
        group.append(w)
        unit_pair=(i+1<len(words) and w["word"].strip()[-1:].isdigit()
                   and words[i+1]["word"].casefold().strip(" ,.!?।") in units)
        if (len(group) >= count and not unit_pair) or w["word"].endswith((".", "?", "!", "।")):
            groups.append(group)
            group = []
    if group:
        groups.append(group)
    return groups
