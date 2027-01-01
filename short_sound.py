"""Time-domain speech ducking and musical onset detection with bounded working buffers."""
from pathlib import Path
import subprocess
import wave
import json
import render_clock as clock

import numpy as np

from short_timeline import RATE,STEP,FPS,read_audio,frame_power

AUDIO={".wav",".flac",".m4a",".mp3",".ogg",".aac",".opus"}


def sample(path,seconds,rate,loop=False,channels=1):
    args=["ffmpeg","-v","error","-nostdin"]
    if loop:
        args+=["-stream_loop","-1"]
    raw=subprocess.check_output(args+["-i",str(path),"-t",str(seconds),"-vn","-ar",str(rate),
                                      "-ac",str(channels),"-f","f32le","pipe:1"])
    data=np.frombuffer(raw,np.float32)
    return data if channels==1 else data.reshape(-1,channels)


def accents(audio):
    n=len(audio)//160
    if n<40:
        return []
    env=np.sqrt((audio[:n*160].reshape(n,160)**2).mean(axis=1))
    onset=np.maximum(0,np.diff(env,prepend=0))
    threshold=max(.001,float(np.percentile(onset,90)))
    peaks=[i for i in range(1,n-1) if onset[i]>threshold and onset[i]>=max(onset[max(0,i-4):i+5])]
    out=[]
    for i in peaks:
        t=round(i*FPS/50)
        if not out or t-out[-1]>=7:
            out.append(t)
    return out


def choose(root, choice, duration,shot,onset_rate=0):
    if choice=="off":
        return None,[]
    if choice!="auto":
        path=Path(choice).resolve()
        if not path.is_file():
            raise SystemExit("Music file not found.")
    else:
        tracks=sorted(p for p in (root/"Music").glob("*") if p.is_file() and p.suffix.lower() in AUDIO)
        sample_sec=min(duration,24)
        target=np.clip(onset_rate,.8,2.8) if onset_rate else (2.15 if shot<2.2 else 1.35)
        def fit(p):
            try:
                beats=accents(sample(p,sample_sec,8000,True))
                rate=len(beats)/max(1,sample_sec)
                return abs(rate-target)
            except subprocess.CalledProcessError:
                return 999
        score,path=min(((fit(p),p) for p in tracks[:16]),default=(999,None))
        if score>=999:
            return None,[]
    return path,accents(sample(path,duration+.5,8000,True))


def align(beats, spans):
    """Shift the music under the dialogue. Do not alter the speaker's timing."""
    joins=np.cumsum([b-a for a,b in spans])[:-1]
    duration=sum(b-a for a,b in spans)
    if not beats or not len(joins):
        return 0,[b for b in beats if b<duration]
    def score(offset):
        return sum(min(6,int(np.min(np.abs(joins-b+offset)))) for b in beats)+offset*.05
    offset=min(range(13),key=score)
    return offset,[b-offset for b in beats if offset<=b<duration+offset]


def write(path,audio):
    with wave.open(str(path),"wb") as f:
        f.setparams((audio.shape[1] if audio.ndim==2 else 1,2,RATE,0,"NONE",""))
        f.writeframes(np.int16(np.clip(audio,-.98,.98)*32767))


def hum_frequency(dry):
    """Require a persistent narrow mains peak across separate windows."""
    if len(dry)<3*FPS:
        return None
    counts={50:0,60:0}
    window=np.hanning(RATE)
    for start in np.linspace(0,len(dry)-FPS,5,dtype=int):
        chunk=dry[start:start+FPS].reshape(RATE,-1).mean(axis=1)
        power=np.abs(np.fft.rfft(chunk*window))/RATE
        for hz in counts:
            neighbors=np.r_[power[hz-9:hz-2],power[hz+3:hz+10]]
            if power[hz]>max(12,10*np.median(neighbors)):
                counts[hz]+=1
    return next((hz for hz,n in counts.items() if n>=4),None)


def cleanup(dry,decision):
    """Attenuate isolated bass bursts and quiet unvoiced noise between known words."""
    count=len(dry)
    protected=np.zeros(count,bool)
    for line in decision.get("captions",[]):
        for word in line.get("words",[]):
            protected[max(0,int(word["start"])-2):int(word["end"])+3]=True
    rms=np.sqrt(frame_power(dry))/32768
    gain=np.ones(count)
    voice=np.percentile(rms,85)
    if voice<.003 or count<12:
        return gain,8
    floor=float(np.percentile(rms,10))
    window=np.hanning(STEP)
    for pos in range(0,count,90):
        x=dry[pos:pos+90].reshape(-1,STEP,dry.shape[-1] if dry.ndim==3 else 1).mean(axis=2)
        spec=np.abs(np.fft.rfft(x*window,axis=1))**2
        power=spec[:,1:].sum(axis=1)+1
        bass=spec[:,1:5].sum(axis=1)/power
        air=spec[:,80:310].sum(axis=1)/power
        for j,low in enumerate(bass):
            i=pos+j
            if low>.72 and rms[i]>max(voice*1.7,.05) and rms[i]>2*np.median(rms[max(0,i-5):i+6]):
                gain[i]=.74
            elif protected.any() and not protected[i] and air[j]>.44 and 2*floor<rms[i]<voice*.32:
                gain[i]=.78
    decision["cleanup_frames"]=int((gain<1).sum())
    return gain,round(float(np.clip(6+floor*400,6,10)))


def dialogue(work,decision,clean):
    frames=decision["frames"]
    channels=decision.get("channels",1)
    # The selected spans can be silent even if the original recording was not.
    dry=read_audio(work/"edit.wav")
    if not dry.any():
        return np.zeros((frames*STEP,channels),np.float32)
    hum=hum_frequency(dry) if clean else None
    gain,noise=cleanup(dry,decision) if clean else (None,0)
    if clean and decision.get("audio_polish"):
        gain*=room_balance(dry,decision)
    del dry
    filters="highpass=f=70"
    if hum:
        filters+=f",equalizer=f={hum}:t=q:w=18:g=-12"
        decision["hum_hz"]=hum
    if clean:
        filters+=f",afftdn=nr={noise}:nf=-42:tn=1,agate=threshold=0.010:ratio=1.6:range=0.4:attack=6:release=160,equalizer=f=3050:t=q:w=1.3:g=1.5"
        filters+=",deesser=i=0.16:m=0.28,acompressor=threshold=0.17:ratio=1.6:attack=12:release=140"
    norm="loudnorm=I=-16:TP=-2:LRA=10"
    decision["normalization"]="single pass"
    if clean and frames>=3*FPS:
        probe=subprocess.run(["ffmpeg","-nostdin","-nostats","-i",str(work/"edit.wav"),
            "-af",filters+","+norm+":print_format=json","-f","null","-"],capture_output=True,check=True)
        log=probe.stderr.decode(errors="replace")
        try:
            measured=json.loads(log[log.rindex("{"):log.rindex("}")+1])
            values=[float(measured[k]) for k in ("input_i","input_tp","input_lra","input_thresh","target_offset")]
            if np.isfinite(values).all() and values[0]>=-60:
                norm+=":measured_I={}:measured_TP={}:measured_LRA={}:measured_thresh={}:offset={}:linear=true".format(*values)
                decision["normalization"]="two pass"
        except (KeyError,ValueError,TypeError):
            decision.setdefault("audio_notes",[]).append("First pass unavailable. Check dialogue level.")
    filters+=f",{norm},aresample=48000,asetpts=N/SR/TB,apad=whole_len={frames*STEP},atrim=end_sample={frames*STEP}"
    subprocess.run(["ffmpeg","-v","error","-nostdin","-i",str(work/"edit.wav"),"-af",filters,
                    "-ac",str(channels),str(work/"voice.wav")],check=True)
    src=read_audio(work/"voice.wav").astype(np.float32)
    src/=32768
    if len(src)!=frames:
        raise SystemExit("Unexpected processed audio length.")
    voice=src.reshape(-1,channels)
    if np.max(np.abs(voice.mean(axis=0)))>.05:
        # Some short or near-silent inputs produce invalid loudnorm output.
        voice=read_audio(work/"edit.wav").reshape(-1,channels).astype(np.float32)/32768
        decision["normalization"]="dry fallback"
        voice-=voice.mean(axis=0)
        decision.setdefault("audio_notes",[]).append("Bypassed invalid voice normalization. Check the recording.")
    if gain is not None and np.any(gain<1):
        centers=np.arange(len(gain))*STEP+STEP/2
        for start in range(0,len(voice),RATE):
            chunk=voice[start:start+RATE]
            chunk*=np.interp(start+np.arange(len(chunk)),centers,gain)[:,None]
    return voice


def mix(root,work,decision,music,level,clean,sfx):
    decision["cleanup_frames"]=0
    decision.pop("audio_notes",None)
    decision.pop("hum_hz",None)
    decision["normalization"]="silent"
    voice=dialogue(work,decision,clean)
    cuts=clock.all_cuts(decision)
    if cuts:
        voice=np.concatenate(list(clock.kept_samples(decision,voice)))
    samples=len(voice)
    frames=(samples+STEP-1)//STEP
    if samples%STEP and music:
        voice=np.pad(voice,((0,frames*STEP-samples),(0,0)))
    channels=voice.shape[1]
    if music and channels==1:
        voice=np.repeat(voice,2,axis=1)
        channels=2
    decision["channels"]=channels
    if music:
        shift=decision.get("music_offset",0)*STEP
        bed=sample(music,(len(voice)+shift)/RATE,RATE,True,channels)[shift:shift+len(voice)]
        if len(bed)!=len(voice):
            raise SystemExit("Music decode failed to cover the edit.")
        energy=np.sqrt(frame_power(voice.reshape(frames,STEP,channels)))
        gain=np.zeros(frames,np.float32)
        last=1.
        hold=0
        for i in range(frames):
            strength=max(energy[i:i+4])
            if decision.get("audio_polish"):
                # Keep short gaps between syllables from pumping the bed.
                hold=6 if strength>.012 else max(0,hold-1)
                target=float(np.interp(strength,[.003,.012,.08],[1,.44,.26]))
                if hold:
                    target=min(target,.44)
            else:
                target=.34 if strength>.012 else 1
            last += (target-last)*(.64 if target<last else .075)
            gain[i]=last*min(1,i/9,(frames-i)/24)
        norm=10**(level/20)/max(.002,float(np.sqrt(np.mean(bed**2))))
        # Ramp at sample rate so the ducking envelope cannot click at frame edges.
        ramp=np.linspace(0,1,STEP,endpoint=False,dtype=np.float32)
        for i,chunk in enumerate(bed.reshape(frames,STEP,channels)):
            target=gain[i+1] if i+1<frames else 0
            voice[i*STEP:(i+1)*STEP]+=chunk*norm*(gain[i]+(target-gain[i])*ramp)[:,None]
    voice=voice[:samples]
    if sfx:
        files=sorted(p for p in (root/"Sound effects").glob("*") if p.is_file() and p.suffix.lower() in AUDIO)
        names={}
        if "project_assets" in decision:
            names={Path(a["path"]):a["name"] for a in decision["project_assets"] if a["kind"]=="sound"}
            files=list(names)
        library={}
        last=-RATE
        for ev in sorted(decision["events"],key=lambda e:e["frame"]):
            kind=ev["kind"]
            if ev.get("covered") or kind in {"match","none"} or any(x<=ev["frame"]<y for x,y in cuts):
                continue
            at=round(clock.shifted(decision,ev["frame"])*STEP)
            if at-last<RATE*.38:
                continue
            last=at
            family="tap" if kind in ("push","punch","shake") else "air" if kind in ("rack","blur","dissolve") else "sweep"
            custom=next((p for token in (kind,family) for p in files if token in names.get(p,p.stem).casefold()),files[0] if files else None)
            key=custom or family
            if key not in library:
                if custom:
                    sound=sample(custom,.48,RATE)
                else:
                    length,width,seed={"tap":(.085,8,10),"air":(.32,24,23),"sweep":(.26,14,41)}[family]
                    t=np.arange(round(length*RATE))/RATE
                    noise=np.random.default_rng(seed).normal(size=len(t))
                    sound=np.convolve(noise,np.ones(width)/width,"same")*np.sin(np.pi*t/length)**3
                library[key]=sound*(.044/max(.01,np.max(np.abs(sound)))) if sound.size else sound
            sound=library[key]
            if decision.get("audio_polish"):
                region=voice[max(0,at-STEP):at+STEP]
                if region.size and np.mean(region**2)>.0004:
                    sound=sound*.55
            a=max(0,at-len(sound)//2)
            b=min(a+len(sound),len(voice))
            if b>a:
                voice[a:b]+=sound[:b-a,None]
    # Leave headroom for AAC. Remove measurable DC per channel before limiting.
    dc=voice.mean(axis=0)
    if np.max(np.abs(dc))>.001:
        voice-=dc
    voice *= min(1,.89/max(.01,float(np.max(np.abs(voice)))))
    write(work/"mix.wav",voice)

def room_balance(dry,plan):
    """Attenuate only the noisier unvoiced room floor on each side of a join."""
    energies=np.sqrt(frame_power(dry))/32768
    gain=np.ones(len(dry))
    joins=np.cumsum([b-a for a,b in plan["spans"]])[:-1]
    for join in joins:
        if join<8 or join+8>len(dry):
            continue
        if any(c["frame"]<join+8 and c["end"]>join-8 for c in plan["captions"]):
            continue
        left,right=energies[join-8:join],energies[join:join+8]
        a,b=np.median(left),np.median(right)
        if max(left.max(),right.max())>.012 or min(a,b)<.0001 or min(a,b)*1.5>=max(a,b):
            continue
        ramp=np.linspace(1,max(.55,min(a,b)/max(a,b)),8)
        if a>b:
            gain[join-8:join]=ramp
        else:
            gain[join:join+8]=ramp[::-1]
    return gain


def finish_mix(path,plan,polish):
    """Measure the actual mix after edits and lanes, keeping sample count unchanged."""
    with wave.open(str(path),"rb") as f:
        params=f.getparams()
        samples=np.frombuffer(f.readframes(f.getnframes()),"<i2").reshape(-1,params.nchannels)
    if not samples.any():
        return
    # A large isolated step with quiet neighbours merits review, never an automatic cut.
    hits=[]
    for start in range(0,len(samples),RATE):
        section=samples[max(0,start-1):start+RATE+1].astype(np.int32)
        slopes=np.abs(np.diff(section,axis=0)).max(axis=1)
        if len(slopes)<5:
            continue
        ix=np.flatnonzero((slopes[1:-1]>14000)&(slopes[:-2]<1300)&(slopes[2:]<1300))
        if len(ix):
            hits.append(round((max(0,start-1)+int(ix[0])+2)/RATE,4))
    if hits:
        plan.setdefault("audio_notes",[]).append(f"Check abrupt audio steps near {hits[:5]} seconds.")
    if not polish or len(samples)<RATE or plan.get("allow_silence"):
        return
    log=subprocess.run(["ffmpeg","-nostdin","-hide_banner","-nostats","-i",str(path),
                        "-af","loudnorm=I=-16:TP=-2:LRA=10:print_format=json","-f","null","-"],
                       capture_output=True,check=True).stderr.decode(errors="replace")
    try:
        probe=json.loads(log[log.rindex("{"):log.rindex("}")+1])
        level,peak=float(probe["input_i"]),float(probe["input_tp"])
    except (KeyError,ValueError,TypeError):
        plan.setdefault("audio_notes",[]).append("Final loudness unavailable.")
        return
    if not np.isfinite([level,peak]).all() or level<-48:
        return
    change=min(4.,-2-peak,max(-6.,-16-level))
    if abs(change)<.25:
        return
    with wave.open(str(path),"wb") as out:
        out.setparams(params)
        for i in range(0,len(samples),RATE):
            block=samples[i:i+RATE]*10**(change/20)
            out.writeframesraw(np.clip(np.rint(block),-32768,32767).astype("<i2").tobytes())
    plan["normalization"]+=f" / final mix {change:+.2f} dB"
