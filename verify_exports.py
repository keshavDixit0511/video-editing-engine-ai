"""Run from the source tree. Generate throwaway source clips and verify 56 local exports."""
import contextlib
import io
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

import engine
from render_clock import RATES, SIZES


def check_caption_pixels(root):
    """Decode a finished video independently of the compositor's own counters."""
    import cv2
    import director_fx
    import timeline_tools
    source=root/"gray.mp4"
    subprocess.run(["ffmpeg","-nostdin","-v","error","-f","lavfi","-i",
                    "color=gray:s=180x320:r=120:d=1","-c:v","libx264",str(source)],check=True)
    def run(label,*extra):
        args=["engine.py","edit",str(source),"--model-free","--no-archive","--no-broll",
              "--look","clean","--music","off","--fps","120","--cpu","--name",label,*extra]
        with patch.object(sys,"argv",args), patch.object(director_fx,"ROOT",root), contextlib.redirect_stdout(io.StringIO()):
            engine.main()
        return root/"export"/label
    path=run("timing","--plan-only").with_suffix(".edit.json")
    data=json.loads(path.read_text("utf8"))
    expected=[31,60,90]
    for index in expected:
        timeline_tools.cue(data["timeline"],index/120,1/120,"FLASH")
    path.write_text(json.dumps(data),encoding="utf8")
    result=run("pixels","--plan",str(path))
    video=cv2.VideoCapture(str(result.with_suffix(".mp4")))
    visible=[]
    try:
        for i in range(120):
            ok,frame=video.read()
            assert ok and frame.shape[:2]==(1920,1080),i
            if frame.max()>185:
                visible.append(i)
        assert not video.read()[0]
    finally:
        video.release()
    assert visible==expected,visible
    assert result.with_suffix(".srt").read_text("utf8").count("FLASH")==len(expected)
    print("Decoded caption frames",visible,flush=True)


def verify(root):
    count=0
    flags=set()
    for i,(size,rate) in enumerate([("180x320","120"),("320x180","30000/1001"),("240x240","25"),
                                    ("180x320","24"),("320x180","60"),("240x240","50"),("320x180","90")]):
        source=root/f"source{i}.mp4"
        audio=[] if i%3==0 else ["-f","lavfi","-i","sine=f=410:r=48000:d=0.6","-ac",str(1+i%2),"-c:a","alac"]
        vfr=["-vf",r"select=not(mod(n\,2)*lt(n\,24))","-fps_mode","vfr"] if i==6 else []
        subprocess.run(["ffmpeg","-nostdin","-v","error","-f","lavfi","-i",f"testsrc2=s={size}:rate={rate}:d=0.6",
                        *audio,*vfr,"-c:v","libx264","-threads","2",str(source)],check=True)
        phrase=("Edit now","आज देखें","Aaj देखें")[i%3]
        source.with_suffix(".srt").write_text("1\n00:00:00,000 --> 00:00:00,500\n"+phrase,encoding="utf8")
        for j,fps in enumerate((*RATES,"source")):
            name=f"case{i}-{fps}"
            width=SIZES[i%4]
            preview=j!=i
            args=["engine.py","edit",str(source),"--model-free","--no-archive","--music","off","--name",name,
                  "--look","clean","--fps",str(fps),"--width",str(width),"--polish"]
            if preview:
                args+=["--preview","--precise-preview","--cpu"]
            with patch.object(sys,"argv",args), contextlib.redirect_stdout(io.StringIO()):
                engine.main()
            output=root/"export"/name
            report=json.loads(output.with_suffix(".edit.json").read_text("utf8"))
            check=report["checks"]
            expected=540 if preview else width
            assert check["full_decode"] and check["video"]==[expected,expected*16//9],name
            assert check["coverage"].get("Caption 1",[0])[0]>0,name
            assert check["frames"]==report["timeline"]["render_frames"],name
            assert fps=="source" or check["fps"]==fps,name
            assert phrase in output.with_suffix(".srt").read_text("utf8"),name
            flags.update(check["issues"])
            count+=1
        print(count,"decoded and checked",flush=True)
    print("Review flags",sorted(flags))


if __name__=="__main__":
    with TemporaryDirectory() as tmp, patch.object(engine,"ROOT",Path(tmp)):
        check_caption_pixels(Path(tmp))
        verify(Path(tmp))
