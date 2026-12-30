"""Release gates for timing, project state and export verification."""
import unittest
import tempfile
from pathlib import Path
import json
import projects
from types import SimpleNamespace
from unittest.mock import patch
import numpy as np

import studio
import style_layout
import quality
import render_clock as clock
import short_timeline as tl
import timeline_tools


class RenderParity(unittest.TestCase):
    def test_skin_color_region(self):
        import cv2
        from director_fx import Effects
        grade=dict(contrast=1.05,offset=[-8,2,14],light_keys=[[0,0],[1,7]])
        for w,h in [(271,465),(1080,1920)]:
            fx=Effects(dict(grade=grade,cutaways=[]),None,dict(accent=[0,0,0]),[])
            for i in range(4):
                frame=np.zeros((h,w,3),np.uint8)
                frame[:]=(255,0,0)
                if i:
                    x=[0,0,w//2,w-35][i]
                    frame[h//3:,x:x+35]=(80,110,170)
                actual=fx.apply(frame,i,i,None)
                expected=cv2.LUT(frame,fx.table)
                small=cv2.resize(frame,(135,240))
                skin=cv2.inRange(cv2.cvtColor(small,cv2.COLOR_BGR2YCrCb),(0,131,77),(255,177,133))
                cv2.copyTo(cv2.addWeighted(frame,.60,expected,.40,0),
                           cv2.resize(skin,(w,h),interpolation=cv2.INTER_NEAREST),expected)
                self.assertTrue(np.array_equal(actual,expected))

    def test_uniform_grades(self):
        import cv2
        from director_fx import Effects
        ramp=np.arange(256,dtype=np.uint8)
        frame=np.broadcast_to(ramp[None,:,None],(240,256,3)).copy()
        for offsets in ([0,0,0],[-17,12,5],[4,5,6]):
            plan=dict(grade=dict(contrast=1,offset=offsets),cutaways=[])
            fx=Effects(plan,None,dict(accent=[0,0,0]),[])
            self.assertEqual(fx.grade_modes[0][0],tuple(offsets))
            for color in (None,(80,110,170),(255,0,0)):
                image=frame.copy()
                if color:
                    image[:]=color
                result=fx.apply(image,0,0,None)
                ref=cv2.LUT(image,fx.table)
                skin=cv2.inRange(cv2.cvtColor(cv2.resize(image,(135,240)),cv2.COLOR_BGR2YCrCb),
                                 (0,131,77),(255,177,133))
                cv2.copyTo(cv2.addWeighted(image,.60,ref,.40,0),
                           cv2.resize(skin,(256,240),interpolation=cv2.INTER_NEAREST),ref)
                self.assertTrue(np.array_equal(result,ref))

    def test_caption_layers(self):
        import safe_type
        import cv2
        rng=np.random.default_rng(90)
        cache={}
        for _ in range(2):
            tile=rng.integers(0,256,(39,160,4),np.uint8)
            for opacity,width in [(1,160),(1,160),(.42,160),(1,96),(1,96)]:
                src=rng.integers(0,256,(39,1080,3),np.uint8)
                original=src[:,:width].copy()
                scaled=cv2.resize(tile,(width,39),interpolation=cv2.INTER_AREA)
                alpha=scaled[:,:,3:4].astype(np.float32)*(opacity/255)
                expected=np.minimum(255,original*(1-alpha)+scaled[:,:,:3]*np.float32(opacity))
                safe_type.draw(src,tile,(0,0,width,39),opacity=opacity,cache=cache)
                self.assertTrue(np.array_equal(src[:,:width],expected.astype(np.uint8)))

    def test_title_matte(self):
        import cv2
        from short_visuals import Camera
        rng=np.random.default_rng(21)
        title=np.full((50,120),255,np.uint8)
        mask=rng.random((512,288),dtype=np.float32)*.3
        for w,h in [(720,1280),(1080,1920),(2160,3840)]:
            frame=np.zeros((h,w,3),np.uint8)
            camera=Camera(None,None,None,frame.shape,dict(accent=[20,150,100]))
            camera.mask=mask
            camera.mask_input=np.zeros((512,288,3),np.uint8)
            camera.layer(frame,title,1,700)
            full=cv2.resize(mask,(w,h))
            self.assertEqual(camera.matte.shape,(h//2,w))
            self.assertTrue(np.array_equal(camera.matte[:-10],full[:h//2-10]))

    def test_canvas_lifetime(self):
        from short_visuals import Camera
        frame=np.zeros((192,108,3),np.uint8)
        camera=Camera(None,None,None,frame.shape,{})
        camera.canvas=(108,192)
        camera.recycle_canvas=True
        a,_=camera.crop(frame,0,None,True)
        frame[:]=255
        b,_=camera.crop(frame,1,None,False,.15)
        self.assertFalse(a.any())
        self.assertTrue((b==255).all())
        c,_=camera.crop(frame,2,None,False)
        self.assertIs(a,c)

    def test_gpu_transient_error(self):
        import render_compute
        cpu=render_compute.Compute(False,(8,8))
        src=np.zeros((8,8,3),np.uint8)
        device=SimpleNamespace(get=lambda:src)
        with patch.object(render_compute.cv2,"UMat",return_value=device):
            def process(frame):
                if frame is device:
                    process.calls+=1
                    if process.calls==2:
                        return SimpleNamespace(get=lambda:src+1)
                return frame
            process.calls=0
            cpu.test("crop",process,src)
        self.assertFalse(cpu.metrics["crop"]["matched"])
        self.assertNotIn("crop",cpu.enabled)


class Audit(unittest.TestCase):
    def test_dense_captions(self):
        p=dict(render_rate="30",render_frames=30,captions=[dict(frame=t,end=t+.25,exact=True) for t in (29,29.25,29.5,29.75)])
        self.assertEqual(clock.caption_ranges(p),[(26,27),(27,28),(28,29),(29,30)])
        with self.assertRaises(SystemExit):
            clock.caption_ranges(dict(p,render_frames=3))

    def test_portable(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            source=root/"original.mp4"
            source.write_bytes(b"recording")
            plan=dict(recipe=dict(take=str(source),signature=projects.signature(source),music=None,broll=str(root)),
                      timeline=dict(tracks=[dict(kind="Video",clips=[dict(path=str(source))])]))
            file=projects.portable(plan,root/"new")
            self.assertEqual(len(list((file.parent/"media").iterdir())),1)
            loaded=projects.resolve(json.loads(file.read_text("utf8")),file)
            self.assertFalse(projects.missing(loaded))
            self.assertNotEqual(str(source),loaded["recipe"]["take"])
            Path(loaded["recipe"]["take"]).write_bytes(b"other")
            with self.assertRaises(ValueError):
                projects.resolve(json.loads(file.read_text("utf8")),file)

    def test_project_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"auto.edit.json"
            for project in ("a"*32,"b"*32):
                for i in range(16):
                    projects.autosave(path,json.dumps(dict(project_id=project,value=i)).encode())
                self.assertEqual(len(list((path.parent/"projects"/project).glob("revision-*.edit.json"))),12)

    def test_pixels(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"check.gray"
            frame=np.zeros((160,90),np.uint8)
            signature={"18":frame.tobytes().hex()}
            frame.tofile(path)
            self.assertFalse(quality.pixel_checks(path,signature))
            frame[80:90,15:65]=192
            frame.tofile(path)
            self.assertEqual(quality.pixel_checks(path,signature),[18])

    def test_downsample(self):
        plan=dict(frames=30,spans=[[0,30]],captions=[],full_rate="120")
        timeline_tools.cue(plan,31/120,1/120,"Flash")
        clock.configure(plan,{},30,720,False)
        self.assertEqual(clock.caption_ranges(plan),[(8,9)])

    def test_uncertain_edge_words(self):
        audio=np.zeros((60,1600),np.int16)
        audio[7:50]=4000
        words=[dict(word=" one",start=0,end=.4,probability=.4),
               dict(word=" two",start=1.5,end=2,probability=.4)]
        spans,_,_,_=tl.plan(audio,dict(segments=[dict(words=words)]),3)
        self.assertEqual([tuple(s) for s in spans],[(0,60)])

    def test_manual(self):
        for a,b in [(0.05,.2),(.8,.95)]:
            import math
            spans,*_=tl.plan(np.zeros((30,1600),np.int16),dict(manual=True,segments=[]),2,
                             [(math.ceil(a*30)/30,math.floor(b*30)/30)])
            p=dict(frames=sum(y-x for x,y in spans),spans=spans,frame_cuts=clock.manual_edges(spans,[(a,b)]))
            clock.configure(p,{},120,720,False)
            self.assertEqual(p["render_frames"],102)

    def test_dirty(self):
        ui=SimpleNamespace(data={"timeline":{}},dirty=False,settings={"fps":"120"},current_settings=lambda:{"fps":"30"})
        with patch("studio.messagebox.askokcancel",return_value=False):
            self.assertFalse(studio.Studio.replace_allowed(ui))

    def test_template_modes(self):
        layout=style_layout.capture(dict(frames=90))
        p=dict(frames=90,events=[dict(frame=35,kind="push",reason="manual")],zoom_keys=[[0,.14]],captions=[])
        style_layout.adapt(p,layout,explicit=True,mode="preserve")
        self.assertEqual(len(p["events"]),1)
        style_layout.adapt(p,layout,explicit=True,mode="replace")
        self.assertFalse(p.get("zoom_keys"))
        self.assertFalse(p["events"])

    def test_variants(self):
        a=dict(timeline=dict(events=[]),style=dict(shot=2))
        b=dict(a,style=dict(shot=5))
        self.assertEqual(timeline_tools.edit_signature(a),timeline_tools.edit_signature(b))
        self.assertNotEqual(timeline_tools.edit_signature(a),timeline_tools.edit_signature(dict(a,timeline=dict(events=[dict(kind="push",frame=12)]))))

    def test_missing_on_conversion(self):
        p=dict(frames=30,render_frames=30,render_rate="30",spans=[[0,30]],
               captions=[dict(frame=7.75,end=8,exact=True)])
        self.assertTrue(quality.coverage_issues(p,{}))
