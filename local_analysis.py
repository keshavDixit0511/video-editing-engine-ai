"""Run one heavy model at a time in a disposable process. Cache only analysis, never raw frames."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

import numpy as np

from vision_setup import CACHE, check

ROOT = Path(__file__).resolve().parent


def signature(path):
    path = Path(path)
    s = path.stat()
    return [str(path.resolve()),s.st_size,s.st_mtime_ns]


def offline(task, work, data, cache=True):
    path=work/(task+".json")
    if cache:
        folder=ROOT/".cache"/"analysis"
        folder.mkdir(parents=True,exist_ok=True)
        # The temporary WAV changes on every edit. Its source and time window identify it.
        key={k:v for k,v in data.items() if k!="audio"}
        raw=json.dumps([task,key,Path(__file__).stat().st_mtime_ns],sort_keys=True)
        path=folder/(hashlib.sha256(raw.encode()).hexdigest()+".json")
        if path.exists():
            return json.loads(path.read_text("utf8"))
    (work/"job.json").write_text(json.dumps(data),encoding="utf8")
    print("Analyzing",task,flush=True)
    subprocess.run([sys.executable,__file__,task,str(work/"job.json"),str(path)],check=True,
                   env=dict(os.environ,OMP_NUM_THREADS="3",HF_HUB_OFFLINE="1",TOKENIZERS_PARALLELISM="false"))
    return json.loads(path.read_text("utf8"))


def speech_model(download=False):
    from faster_whisper import WhisperModel, download_model
    try:
        folder = download_model("small", local_files_only=not download)
        # A missing tokenizer would otherwise trigger an unrelated remote download.
        if not (Path(folder) / "tokenizer.json").is_file():
            raise FileNotFoundError("Missing tokenizer.json")
        return WhisperModel(folder, device="cpu", compute_type="int8", cpu_threads=4, local_files_only=True)
    except (OSError, RuntimeError, ValueError) as error:
        raise SystemExit(f"Cannot load Faster Whisper small. Run engine.cmd doctor --download-speech online. {error}") from error


def transcribe(audio, work=None, language=None, hint="", identity=None):
    job = dict(identity or {}, audio=str(audio), language=None if language=="auto" else language, hint=hint)
    # For a render, release model memory in a worker before encoding starts.
    if work is None:
        return speech(job)
    return offline("speech", work, job, cache=identity is not None)


def speech(job):
    model = speech_model()
    try:
        parts,info = model.transcribe(job["audio"], language=job["language"], beam_size=3,
            word_timestamps=True, initial_prompt=job["hint"] or None, condition_on_previous_text=False)
        segments = [dict(start=s.start, end=s.end, text=s.text,
                         words=[dict(start=w.start, end=w.end, word=w.word, probability=w.probability)
                                for w in s.words or []]) for s in parts]
    except (IndexError, OSError, ValueError, RuntimeError) as error:
        raise SystemExit(f"Cannot transcribe this recording. Check the audio track and language. {error}") from error
    return dict(text="".join(s["text"] for s in segments),segments=segments,language=info.language)


def scan(job):
    check("face.tflite", "hands.task")
    import cv2
    import mediapipe as mp
    from short_visuals import picture
    v=mp.tasks.vision
    cv2.setNumThreads(2)
    w,h=job["dims"]
    factor=480/max(w,h)
    w,h=round(w*factor/2)*2,round(h*factor/2)*2
    args=["ffmpeg","-nostdin","-v","error","-threads","3","-ss",str(job["start"]),"-i",job["file"][0],
          "-an","-t",str(job["duration"]),"-vf",f"fps=3,scale={w}:{h}","-pix_fmt","bgr24","-f","rawvideo","pipe:1"]
    samples=[]
    opts=v.HandLandmarkerOptions(base_options=mp.tasks.BaseOptions(model_asset_path=str(CACHE/"hands.task")),
          running_mode=v.RunningMode.VIDEO,num_hands=2,min_hand_detection_confidence=.45)
    with v.HandLandmarker.create_from_options(opts) as hands, v.FaceDetector.create_from_model_path(
            str(CACHE/"face.tflite")) as face, subprocess.Popen(args,stdout=subprocess.PIPE) as proc:
        while True:
            raw=proc.stdout.read(w*h*3)
            if len(raw)!=w*h*3:
                break
            frame=np.frombuffer(raw,np.uint8).reshape(h,w,3)
            img=picture(mp,frame)
            t=len(samples)/3
            detections=face.detect(img).detections
            gray=cv2.cvtColor(frame,cv2.COLOR_BGR2GRAY)
            exposure=float(gray.mean())
            quality=.18
            offset=0
            bottom=.44
            turn=False
            area=gray
            if detections:
                obj=max(detections,key=lambda x:x.bounding_box.width)
                b=obj.bounding_box
                bottom=(b.origin_y+b.height)/h
                offset=np.clip(b.origin_x+b.width*.5-h*9/32,0,max(0,w-h*9/16))
                area=gray[max(0,b.origin_y):b.origin_y+b.height,max(0,b.origin_x):b.origin_x+b.width]
                if area.size:
                    exposure=float(area.mean())
                else:
                    area=gray
                l,r,nose=obj.keypoints[:3]
                turn=abs(nose.x-(l.x+r.x)*.5)>.33*max(.01,abs(l.x-r.x))
                quality=.62 if turn else 1
            sharp=float(cv2.Laplacian(area,cv2.CV_32F).var())
            if sharp<36 or exposure<42 or exposure>222:
                quality*=.42
            result=hands.detect_for_video(img,round(t*1000))
            positions=[]
            for hand in result.hand_landmarks:
                p=hand[8]
                x=float((p.x*w-offset)/min(w,h*9/16))
                if 0<x<1:
                    positions.append([round(x,3),round(p.y,3)])
            samples.append(dict(t=round(t,3),face=bool(detections),face_bottom=round(bottom,3),
                    hands=positions,turn=bool(turn),quality=round(quality,2),sharp=round(sharp,1),
                    light=round(exposure,1),bgr=[round(c,2) for c in cv2.mean(frame)[:3]],
                    contrast=round(float(gray.std()),1)))
    if not samples or proc.returncode:
        raise ValueError("Could not decode this camera recording.")
    return samples


def match(job):
    check("clip.onnx", "tokenizer.json")
    import cv2
    import onnxruntime as ort
    from tokenizers import Tokenizer
    opt=ort.SessionOptions()
    opt.intra_op_num_threads=3
    opt.inter_op_num_threads=1
    opt.enable_cpu_mem_arena=False
    model=ort.InferenceSession(str(CACHE/"clip.onnx"),opt,providers=["CPUExecutionProvider"])
    tokenizer=Tokenizer.from_file(str(CACHE/"tokenizer.json"))
    tokenizer.enable_truncation(max_length=77)
    tokenizer.enable_padding(pad_id=49407,pad_token="<|endoftext|>")
    def infer(texts,frame,output):
        batch=tokenizer.encode_batch(texts)
        rgb=cv2.resize(frame,(224,224))[:,:,::-1]/255
        pixels=(rgb-[.48145466,.4578275,.40821073])/[.26862954,.26130258,.27577711]
        vector=model.run([output],dict(input_ids=np.array([x.ids for x in batch],dtype=np.int64),
             attention_mask=np.array([x.attention_mask for x in batch],dtype=np.int64),
             pixel_values=np.float32(pixels.transpose(2,0,1)[None])))[0]
        return vector/np.maximum(np.linalg.norm(vector,axis=1,keepdims=True),1e-8)
    text=job["text"]
    vectors=np.vstack([infer(text[i:i+6],np.zeros((224,224,3),np.uint8),"text_embeds")
                       for i in range(0,len(text),6)])
    scores={}
    for path,*_ in job["assets"]:
        samples=[]
        if Path(path).suffix.lower() in {".jpg",".jpeg",".webp",".png"}:
            # A still is not a movie. Some Windows capture backends hang on PNGs.
            frame=cv2.imread(path)
            if frame is not None:
                samples.append((0,frame))
        else:
            cap=cv2.VideoCapture(path,cv2.CAP_FFMPEG)
            count=cap.get(cv2.CAP_PROP_FRAME_COUNT)
            for fraction in ([.16,.5,.84] if 1<count<1e7 else [0]):
                index=int(count*fraction) if fraction else 0
                if index and not cap.set(cv2.CAP_PROP_POS_FRAMES,index):
                    continue
                ok,frame=cap.read()
                if ok:
                    samples.append((index,cv2.resize(frame,(224,224),interpolation=cv2.INTER_AREA)))
            cap.release()
        if samples:
            values=np.array([(vectors@infer(["a photo"],f,"image_embeds").T).ravel() for _,f in samples])
            scores[Path(path).name]=[dict(score=round(float(values[j,i]),4),index=samples[j][0])
                                     for i,j in enumerate(values.argmax(axis=0))]
    return scores


if __name__=="__main__":
    task,jobfile,out=sys.argv[1:]
    data={"speech":speech,"scan":scan,"match":match}[task](json.loads(Path(jobfile).read_text("utf8")))
    path=Path(out)
    tmp=path.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data,ensure_ascii=False),encoding="utf8")
    tmp.replace(path)
