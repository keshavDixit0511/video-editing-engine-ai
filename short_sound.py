"""Time-domain speech ducking and musical onset detection with bounded working buffers."""
from pathlib import Path
import subprocess
import wave

import numpy as np

from short_timeline import RATE,STEP,FPS,read_audio,frame_power

AUDIO={".wav",".flac",".m4a",".mp3",".ogg",".aac",".opus"}


def sample(path,seconds,rate,loop=False):
    args=["ffmpeg","-v","error","-nostdin"]
    if loop:
        args+=["-stream_loop","-1"]
    raw=subprocess.check_output(args+["-i",str(path),"-t",str(seconds),"-vn","-ar",str(rate),
                                      "-ac","1","-f","f32le","pipe:1"])
    return np.frombuffer(raw,np.float32)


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


def mix(root,work,decision,music,level,clean,sfx):
    frames=decision["frames"]
    channels=decision.get("channels",1)
    if decision.get("allow_silence") and not sfx:
        write(work/"mix.wav",np.zeros((frames*STEP,channels),np.float32))
        return
    filters="highpass=f=70"
    if clean:
        filters+=",afftdn=nr=8:nf=-42:tn=1,agate=threshold=0.010:ratio=1.6:range=0.4:attack=6:release=160,equalizer=f=3050:t=q:w=1.3:g=1.5"
        filters+=",deesser=i=0.16:m=0.28,acompressor=threshold=0.17:ratio=1.6:attack=12:release=140"
    filters+=f",loudnorm=I=-16:TP=-2:LRA=10,aresample=48000,asetpts=N/SR/TB,apad=whole_len={frames*STEP},atrim=end_sample={frames*STEP}"
    subprocess.run(["ffmpeg","-v","error","-nostdin","-i",str(work/"edit.wav"),"-af",filters,
                    "-ac",str(channels),str(work/"voice.wav")],check=True)
    src=read_audio(work/"voice.wav").astype(np.float32)
    src/=32768
    if len(src)!=frames:
        raise SystemExit("Unexpected processed audio length.")
    voice=src.reshape(-1,channels)
    if music:
        shift=decision.get("music_offset",0)*STEP
        bed=sample(music,(len(voice)+shift)/RATE,RATE,True)[shift:shift+len(voice)]
        if len(bed)!=len(voice):
            raise SystemExit("Music decode failed to cover the edit.")
        energy=np.sqrt(frame_power(src))
        gain=np.zeros(frames,np.float32)
        last=1.
        for i in range(frames):
            target=.34 if max(energy[i:i+4])>.012 else 1
            last += (target-last)*(.64 if target<last else .075)
            gain[i]=last*min(1,i/9,(frames-i)/24)
        norm=10**(level/20)/max(.002,float(np.sqrt(np.mean(bed**2))))
        # Ramp at sample rate so the ducking envelope cannot click at frame edges.
        ramp=np.linspace(0,1,STEP,endpoint=False,dtype=np.float32)
        for i,chunk in enumerate(bed.reshape(frames,STEP)):
            target=gain[i+1] if i+1<frames else 0
            voice[i*STEP:(i+1)*STEP]+=(chunk*norm*(gain[i]+(target-gain[i])*ramp))[:,None]
    if sfx:
        custom=next((p for p in sorted((root/"Sound effects").glob("*")) if p.suffix.lower() in AUDIO),None)
        if custom:
            sound=sample(custom,.48,RATE)
        else:
            # Short shaped air sweep with no external audio dependencies.
            t=np.arange(round(.26*RATE))/RATE
            rng=np.random.default_rng(41)
            sound=np.convolve(rng.normal(size=len(t)),np.ones(14)/14,"same")*np.sin(np.pi*t/.26)**3
        if sound.size:
            sound=sound*(.044/max(.01,np.max(np.abs(sound))))
            for ev in decision["events"]:
                if ev.get("covered") or ev["kind"] in {"match","none"}:
                    continue
                a=max(0,round(ev["frame"]*STEP)-len(sound)//2)
                b=min(a+len(sound),len(voice))
                voice[a:b]+=sound[:b-a,None]
    voice *= min(1,.89/max(.01,float(np.max(np.abs(voice)))))
    write(work/"mix.wav",voice)
