"""Regression checks for independent layers, render checkpoints and the preset library."""
from contextlib import ExitStack
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
import subprocess
import wave

import cv2
import numpy as np
import presets
import quality
import render_compute
import render_resume
import safe_type
import tracks


class EditingTests(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.pic=self.root/"tile.png"
        cv2.imwrite(str(self.pic),np.full((10,10,4),(0,200,40,255),np.uint8))
        self.clip=dict(path=str(self.pic),start=1,length=2,offset=0,x=0,y=0,width=50,height=50,
                       level=100,protect=True,keys=[[2,50,50,50,50,0]])
        self.lane=dict(kind="Video",clips=[self.clip])
        self.plan=dict(tracks=[self.lane],render_rate="30",frames=180,events=[],captions=[],callouts=[],
                       cutaways=[],titles=[],grade=None)
        self.data=dict(timeline=self.plan,style={},output_seconds=6)

    def test_overlap_across_lanes_only(self):
        tracks.validate([self.lane,deepcopy(self.lane)])
        self.lane["clips"].append(dict(self.clip,start=2))
        with self.assertRaises(ValueError):
            tracks.validate([self.lane])

    def test_split_preserves_automation(self):
        left,right=tracks.split(self.clip,.8)
        self.assertEqual(tracks.value(left,.8),tracks.value(right,0))
        self.assertEqual(right["offset"],.8)
        np.testing.assert_allclose(tracks.value(right,.4),tracks.value(self.clip,1.2))

    def test_active_range_alpha_and_protection(self):
        frame=np.zeros((100,100,3),np.uint8)
        layers=tracks.Layers(self.plan)
        self.addCleanup(layers.close)
        self.assertFalse(layers.paint(frame,29))
        self.assertEqual(layers.paint(frame,60),[(270,480,810,1440)])
        self.assertEqual(frame[45,45,1],100)
        self.assertEqual(frame[0,0,1],0)
        self.assertFalse(layers.paint(frame,90))
        self.lane["off"]=True
        self.assertFalse(tracks.Layers(self.plan).paint(frame,60))

    def test_volume_automation_stereo(self):
        def make(name,values):
            path=self.root/name
            with wave.open(str(path),"wb") as f:
                f.setparams((len(values),2,48000,0,"NONE",""))
                f.writeframes(np.tile(np.array(values,np.int16),(48000,1)))
            return path
        source=make("extra.wav",[1000,-2000])
        mix=make("mix.wav",[800])
        clip=dict(path=str(source),start=.25,offset=0,length=.5,level=100,keys=[[.5,0,0,100,100,0]])
        plan=dict(base_volume=0,tracks=[dict(kind="Audio",clips=[clip])])
        tracks.audio(plan,mix)
        with wave.open(str(mix)) as f:
            self.assertEqual(f.getnframes(),48000)
            samples=np.frombuffer(f.readframes(48000),np.int16).reshape(-1,2)
        self.assertFalse(samples[:12000].any())
        self.assertFalse(samples[36000:].any())
        np.testing.assert_array_equal(samples[24000],[500,-1000])

    def test_catalog(self):
        self.assertEqual(sum(map(len,presets.CATEGORIES.values())),730)
        for kind,choices in presets.CATEGORIES.items():
            self.assertEqual(len(choices),len(set(choices)))
            for choice in choices:
                data=deepcopy(self.data)
                presets.apply(data,kind,choice,1,"65",[self.pic,self.pic])
                self.assertNotEqual(data,self.data)
                if kind in presets.TEXT:
                    frame=np.zeros((480,270,3),np.uint8)
                    item=data["timeline"]["callouts"][-1]
                    self.assertTrue(presets.paint(frame,item,item["frame"]+10,lambda box:True))
                    self.assertTrue(frame.any())

    def test_video_overlay_resumes_on_presentation_clock(self):
        clip=self.root/"clock.mp4"
        subprocess.run(["ffmpeg","-v","error","-nostdin","-f","lavfi","-i",
                        "testsrc2=size=160x96:rate=30000/1001:duration=1","-c:v","libx264",str(clip)],check=True)
        plan=dict(render_rate="30000/1001",tracks=[dict(kind="Video",clips=[
            dict(path=str(clip),start=.051,offset=0,length=.9)])])
        regular=tracks.Layers(plan)
        resumed=tracks.Layers(plan)
        self.addCleanup(regular.close)
        self.addCleanup(resumed.close)
        for i in range(20):
            a=np.zeros((96,160,3),np.uint8)
            regular.paint(a,i)
            if i>=14:
                b=np.zeros_like(a)
                resumed.paint(b,i)
                np.testing.assert_array_equal(a,b)

    def test_native_type_geometry(self):
        import io
        tile=np.zeros((840,2160,4),np.uint8)
        tile[90:300,120:1600,3]=255
        output=safe_type.read_tile(io.BytesIO(tile.tobytes()),2160)
        self.assertEqual(output.shape,(210,1480,4))

    def test_static_and_jump(self):
        stab=render_compute.Stabilizer()
        frame=np.full((120,100,3),128,np.uint8)
        stab.update(frame,0,False)
        stab.offset[:]=.02
        self.assertFalse(stab.update(frame,1,True).any())

    def test_inset_template_avoids_speaker(self):
        for choice in presets.CATEGORIES["Split screen"]:
            if choice[0].startswith("Inset"):
                data=deepcopy(self.data)
                data["timeline"]["tracks"]=[]
                presets.apply(data,"Split screen",choice,0,media=[self.pic,self.pic])
                self.assertTrue(data["timeline"]["tracks"][-1]["clips"][0]["protect"])
                self.assertEqual(quality.timeline_checks(data["timeline"]),[])

    def test_tiled_split_screen_is_not_an_inset(self):
        for choice in presets.CATEGORIES["Split screen"]:
            if not choice[0].startswith("Inset"):
                data=deepcopy(self.data)
                data["timeline"]["tracks"]=[]
                presets.apply(data,"Split screen",choice,0,media=[self.pic,self.pic])
                self.assertFalse(quality.timeline_checks(data["timeline"]))

    def test_crowded_timeline(self):
        self.plan["events"]=[dict(frame=i*10,kind="wash") for i in range(4)]
        self.clip.update(length=8)
        self.assertEqual(len(quality.timeline_checks(self.plan)),3)

    def test_polish_uses_literal_numeric_value(self):
        self.plan["callouts"]=[dict(frame=4,percent=73)]
        presets.polish(self.plan,dict(shot=2,accent=[150,23,51]),[])
        self.assertEqual(self.plan["callouts"][0]["label"],"73")

    def test_corrupt_checkpoint_is_ignored(self):
        fx=SimpleNamespace(folder=self.root,samples=[])
        rows=[(i,i,i,False) for i in range(360)]
        state=render_resume.Segments(self.root/"out",self.pic,0,self.plan,{},"cpu",fx,rows)
        with ExitStack() as stack:
            state.lock(stack)
            a,b,c=state.names(state.cuts[0])
            a.write_bytes(b"corrupt")
            b.write_bytes(b"state")
            c.write_text('["incorrect","hash"]')
            self.assertEqual(state.bind(()),0)
        state.clear()
        self.assertFalse(state.root.exists())
