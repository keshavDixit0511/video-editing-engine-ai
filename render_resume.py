"""Local crash recovery for long exports. Closed H.264 segments are stream-copied."""
import hashlib
import os
import json
from pathlib import Path
import subprocess
from fractions import Fraction
import numpy as np
from studio_update import atomic

# Only plain data and non-object NumPy arrays are stored. Never load Python objects.
FIELDS=(
    "focus current previous last_probe seen probes mask_frames misses hairline hide mask mask_input title_fit title_rgb eye_time eye_points",
    "gray boxes last missing lost detections",
    "gray box failures",
    "name_center group coords adjustments hidden unstable checked history coverage samples",
    "count hidden_cards",
    "gray offset last angle",
)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream,"sha256").hexdigest()


def record(path,objects):
    arrays={}
    states=[]
    for i,(obj,fields) in enumerate(zip(objects,FIELDS)):
        state={}
        for key in fields.split():
            if not hasattr(obj,key):
                continue
            value=getattr(obj,key)
            if isinstance(value,np.ndarray):
                arrays[f"{i}_{key}"]=value
            else:
                state[key]=value
        states.append(state)
    def convert(v):
        return list(v) if isinstance(v,set) else v.item()
    with path.open("wb") as f:
        np.savez(f,meta=json.dumps(states,default=convert),**arrays)


def restore(path,objects,t):
    with np.load(path,allow_pickle=False) as data:
        states=json.loads(str(data["meta"]))
        for i,(obj,fields) in enumerate(zip(objects,FIELDS)):
            for key in fields.split():
                if f"{i}_{key}" in data:
                    setattr(obj,key,data[f"{i}_{key}"])
                elif key in states[i]:
                    setattr(obj,key,states[i][key])
    _,_,region,text,_,_=objects
    while region.next and region.next[0]<=t+.0001:
        region.next=next(region.keys,None)
    text.history={int(k):dict(v,blocks=set(map(tuple,v["blocks"]))) for k,v in text.history.items()}
    text.unstable=set(text.unstable)
    if text.coords:
        text.coords=tuple(text.coords)


class Segments:
    def __init__(self,work,source,start,plan,style,encoder,fx,rows):
        self.work=work
        self.rate=Fraction(plan["render_rate"])
        self.rows=rows
        self.begin=0
        self.parts=[]
        self.objects=None
        self.proc=None
        files=[Path(source),Path(__file__).parent/"Brand assets"/"logo.png"]
        files.extend(Path(a["path"]) for a in plan.get("project_assets",[]))
        files.extend(fx.folder/s["asset"] for s in plan["cutaways"])
        files.extend(Path(c["path"]) for lane in plan.get("tracks",[]) for c in lane["clips"])
        files.extend(sorted(Path(__file__).parent.glob("*.py")))
        stamps=[(str(p),p.stat().st_size,p.stat().st_mtime_ns) for p in files if p.exists()]
        key=json.dumps([stamps,start,plan,style,encoder,fx.samples],sort_keys=True,default=str).encode()
        self.cache=work.parent/"last-segments"
        self.plan=plan
        self.inputs=(stamps,start,style,encoder,fx.samples)
        self.root=work.parent/"checkpoints"/hashlib.sha256(key).hexdigest()
        self.root.mkdir(parents=True,exist_ok=True)
        self.step=max(1,round(8*self.rate))
        self.cuts=[]
        # Never drop the outgoing image of a wipe when restarting.
        for i,(_,t,_,_) in enumerate(rows):
            if i-(self.cuts[-1] if self.cuts else 0)<self.step or len(rows)-i<self.rate:
                continue
            if all(not -3<=t-e["frame"]<=e.get("duration",8) for e in plan["events"]):
                self.cuts.append(i)
        self.cuts.append(len(rows))

    def lock(self,stack):
        stream=stack.enter_context((self.root/"render.lock").open("a+b"))
        try:
            if os.name=="nt":
                import msvcrt
                stream.seek(0)
                msvcrt.locking(stream.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(stream,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError:
            raise SystemExit("This plan is already rendering. Wait for the other export to finish.") from None

    def prefix(self,end):
        """Only disregard later text and graphic changes, never a retime or a source change."""
        plan=self.plan
        tick=self.rows[end-1][1]+30
        view=dict(plan)
        for name in ("captions","callouts"):
            view[name]=[c if c["frame"]<=tick else [c["frame"],c.get("end")] for c in plan.get(name,[])]
        payload=json.dumps([self.inputs,view,self.cuts,end],sort_keys=True,default=str).encode()
        return hashlib.sha256(payload).hexdigest()

    def reuse(self,end):
        clip,state,proof=self.names(end)
        if proof.exists():
            return
        try:
            paths=[self.cache/p.name for p in (clip,state,proof)]
            key,hashes=json.loads(paths[2].read_text("utf8"))
            if key!=self.prefix(end):
                return
            import shutil
            for source,target in zip(paths,(clip,state)):
                shutil.copyfile(source,target)
            if hashes==[digest(clip),digest(state)]:
                atomic(proof,json.dumps(hashes).encode())
        except (OSError,TypeError,ValueError):
            return

    def retain(self):
        """Bound the local video prefix cache. Missing or invalid entries cause a full render."""
        import shutil
        try:
            self.cache.mkdir(exist_ok=True)
            if shutil.disk_usage(self.cache).free<2**30:
                return
            size=0
            active=set()
            for end in self.cuts[:-1]:
                clip,state,proof=self.names(end)
                size+=clip.stat().st_size+state.stat().st_size
                if size>256*2**20:
                    break
                hashes=json.loads(proof.read_text("utf8"))
                for p in (clip,state):
                    shutil.copyfile(p,self.cache/p.name)
                atomic(self.cache/proof.name,json.dumps([self.prefix(end),hashes]).encode())
                active.update(p.name for p in (clip,state,proof))
            for p in self.cache.glob("segment-*.*"):
                if p.name not in active and p.suffix in (".mp4",".json",".npz") and p.stem[8:].isdigit():
                    p.unlink(missing_ok=True)
        except (OSError,ValueError):
            return

    def bind(self,objects):
        self.objects=objects
        for end in self.cuts[:-1]:
            self.reuse(end)
            clip,state,proof=self.names(end)
            try:
                if json.loads(proof.read_text())!=[digest(clip),digest(state)]:
                    break
            except (OSError,ValueError):
                break
            self.parts.append(clip)
            self.begin=end
        if self.begin:
            restore(self.names(self.begin)[1],objects,self.rows[self.begin-1][1])
            print(f"Resuming from frame {self.begin} of {len(self.rows)}",flush=True)
        self.next=self.cuts[len(self.parts)]
        return self.begin

    def names(self,end):
        return tuple(self.root/f"segment-{end}.{ext}" for ext in ("mp4","npz","json"))

    def start(self,command):
        self.command=command
        self.open()

    def open(self):
        self.proc=subprocess.Popen([*self.command,"-video_track_timescale",str(self.rate.numerator),
                                    "-an",str(self.names(self.next)[0])],stdin=subprocess.PIPE,cwd=self.work)

    def close(self):
        if self.proc:
            try:
                self.proc.stdin.close()
            finally:
                status=self.proc.wait()
                self.proc=None
            if status:
                raise BrokenPipeError("Segment encoding failed.")

    def checkpoint(self):
        self.close()
        clip,state,proof=self.names(self.next)
        self.parts.append(clip)
        if self.next!=len(self.rows):
            record(state,self.objects)
            atomic(proof,json.dumps([digest(clip),digest(state)]).encode())
            self.next=self.cuts[len(self.parts)]
            self.open()

    def finish(self):
        playlist=self.root/"clips.txt"
        playlist.write_text("".join(f"file '{p.name}'\n" for p in self.parts),"ascii")
        subprocess.run(["ffmpeg","-v","error","-nostdin","-y","-f","concat","-safe","1","-i",str(playlist),
                        "-i","mix.wav","-map","0:v","-map","1:a","-c:v","copy","-c:a","aac","-b:a","160k",
                        "-movflags","+faststart","short.mp4"],check=True,cwd=self.work)

    def clear(self):
        for end in self.cuts:
            for p in self.names(end):
                p.unlink(missing_ok=True)
        (self.root/"clips.txt").unlink(missing_ok=True)
        (self.root/"render.lock").unlink(missing_ok=True)
        try:
            self.root.rmdir()
        except OSError:
            pass


def picture_key(plan,style,take,start,folder,observations,encoder):
    """Include picture dependencies, exclude independent sound controls."""
    visual={k:v for k,v in plan.items() if k not in {"channels","base_volume","audio_notes","track_notes",
            "allow_silence","normalization","hum_hz","cleanup_frames","tracks","music_offset","template_slots","waveform"}}
    visual["tracks"]=[lane for lane in plan.get("tracks",[]) if lane["kind"]=="Video" and not lane.get("off")]
    files=[Path(take),Path(__file__).parent/"Brand assets"/"logo.png"]
    files.extend(Path(a["path"]) for a in plan.get("project_assets",[]))
    files.extend(folder/s["asset"] for s in plan["cutaways"])
    files.extend(Path(c["path"]) for lane in visual["tracks"] for c in lane["clips"])
    files.extend(sorted(Path(__file__).parent.glob("*.py")))
    stamps=[(str(p),p.stat().st_size,p.stat().st_mtime_ns) for p in files if p.is_file()]
    data=json.dumps([stamps,start,visual,style,observations,encoder],sort_keys=True,default=str)
    return hashlib.sha256(data.encode()).hexdigest()


def reuse_picture(work,key,audio_hash):
    """Reuse the last verified export only for a changed soundtrack."""
    try:
        saved=json.loads((work.parent/"last-picture.json").read_text("utf8"))
        if saved["picture_key"]!=key or saved["audio_hash"]==audio_hash:
            return None
        folder=(work.parent.parent/"export").resolve()
        video=(folder/saved["file"]).resolve()
        if video.parent!=folder or video.suffix!=".mp4" or digest(video)!=saved["sha256"]:
            return None
        subprocess.run(["ffmpeg","-v","error","-nostdin","-y","-i",str(video),"-i","mix.wav",
                        "-map","0:v:0","-map","1:a:0","-c:v","copy","-c:a","aac","-b:a","160k",
                        "-movflags","+faststart","short.mp4"],cwd=work,check=True)
        return dict(saved["stats"],reused_video=True,resumed_frames=0)
    except (OSError,KeyError,TypeError,ValueError,subprocess.CalledProcessError):
        return None


def remember_picture(root,label):
    try:
        path=root/"export"/(label+".mp4")
        data=json.loads(path.with_suffix(".edit.json").read_text("utf8"))
        stats=data["checks"]
        if not stats["full_decode"] or stats["issues"] or not stats.get("picture_key"):
            return
        record=dict(file=path.name,sha256=digest(path),picture_key=stats["picture_key"],
                    audio_hash=stats["audio_hash"],stats=stats)
        atomic(root/".work"/"last-picture.json",json.dumps(record).encode())
    except (KeyError,OSError,ValueError):
        pass

def preview_proxy(work,cmd,source,metrics):
    """Locally cache the exact BGR frames of a preview. Never feed a final render."""
    import shutil
    folder=work.parent/"proxies"
    metrics["proxy"]="bypassed"
    try:
        folder.mkdir(exist_ok=True)
        info=Path(source).stat()
        key=hashlib.sha256(json.dumps([cmd,info.st_size,info.st_mtime_ns],default=str).encode()).hexdigest()
        path=folder/(key+".mkv")
        proof=path.with_suffix(".sha256")
        if path.exists() and proof.exists() and proof.read_text("ascii")==digest(path):
            metrics["proxy"]="reused"
        else:
            if shutil.disk_usage(folder).free<2*1024**3:
                return cmd
            candidate=work/"proxy.mkv"
            encode=cmd[:cmd.index("-f")]
            encode[encode.index("-vf")+1]+=",format=bgr24,format=bgr0"
            subprocess.run([*encode,"-threads","2","-c:v","ffv1","-level","3","-fs",str(512*2**20),
                            str(candidate)],check=True)
            count=subprocess.check_output(["ffprobe","-v","error","-select_streams","v:0","-count_packets",
                                           "-show_entries","stream=nb_read_packets","-of","csv=p=0",str(candidate)])
            if int(count)!=int(cmd[cmd.index("-frames:v")+1]) or candidate.stat().st_size>512*2**20:
                return cmd
            candidate.replace(path)
            atomic(proof,digest(path).encode("ascii"))
            metrics["proxy"]="created"
        path.touch()
        total=0
        for item in sorted(folder.glob("*.mkv"),key=lambda p:p.stat().st_mtime,reverse=True):
            if len(item.stem)!=64 or any(c not in "0123456789abcdef" for c in item.stem):
                continue
            total+=item.stat().st_size
            if total>512*2**20 and item!=path:
                item.unlink(missing_ok=True)
                item.with_suffix(".sha256").unlink(missing_ok=True)
        return ["ffmpeg","-nostdin","-v","error","-threads","2","-i",str(path),"-an","-fps_mode","passthrough",
                "-f","rawvideo","-pix_fmt","bgr24","pipe:1"]
    except (OSError,ValueError,subprocess.SubprocessError):
        metrics["proxy"]="bypassed"
        return cmd
