"""Regression checks for the Studio 2.1 release candidate."""
from fractions import Fraction
from types import SimpleNamespace
import unittest
import numpy as np

import render_clock as clock
import short_timeline as tl
import timeline_tools
import studio
import style_layout
import quality


class ReleaseAudit(unittest.TestCase):
    def test_frame_identity(self):
        for rate in (*clock.RATES,"source"):
            plan=dict(frames=300,spans=[[0,300]])
            clock.configure(plan,dict(avg_frame_rate="30000/1001"),rate,1080,False)
            fps=Fraction(plan["full_rate"])
            ticks=[r[1] for r in clock.schedule(plan)]
            for i in range(len(ticks)-1):
                plan["captions"]=[]
                c=timeline_tools.cue(plan,float(i/fps),float(1/fps),"FLASH")
                self.assertTrue(c["frame"]<=ticks[i]<c["end"]<=ticks[i+1],(rate,i,c))

    def test_live_fps(self):
        plan=dict(frames=60,full_rate="120",source_fps=60)
        ui=SimpleNamespace(data=dict(timeline=plan),inputs={"fps":SimpleNamespace(get=lambda:"30")},
                           loading=False,editor=SimpleNamespace(position=.13),draw_timeline=lambda:None)
        studio.Studio.fps_changed(ui)
        self.assertEqual(plan["full_rate"],"30")
        self.assertEqual(ui.editor.position,4/30)

    def test_removed_negation_and_partial(self):
        words=[dict(start=i/2,end=(i+1)/2,word=w) for i,w in enumerate(("I"," never"," agreed"))]
        for cut in [(.5,1),(.6,.9)]:
            *_,review=tl.plan(np.full((60,1600),1000,np.int16),dict(manual=True,segments=[dict(words=words)]),2,[cut])
            self.assertTrue(any("never" in text for _,text in review))

    def test_edges(self):
        audio=np.full((90,1600),1200,np.int16)
        audio[:30]=audio[-30:]=80
        words=[dict(start=i,end=i+1,word=w,probability=.99) for i,w in enumerate(("Never"," say"," no."))]
        spans,*_=tl.plan(audio,dict(segments=[dict(words=words)]),4)
        self.assertEqual(spans,[[0,90]])

    def test_template_twice(self):
        layout=style_layout.capture(dict(frames=180,cutaways=[dict(frame=30,end=78,placement="frame")],
              callouts=[dict(frame=90,end=114,shape="Arrow",color="Ice",entry="Fade",slot="Low")]))
        dest=dict(frames=180,events=[],captions=[],callouts=[])
        for _ in range(2):
            style_layout.adapt(dest,layout,explicit=True)
        self.assertEqual(len(dest["callouts"]),1)
        self.assertEqual(dest["template_slots"][0]["clip"]["placement"],"frame")

    def test_missing_caption(self):
        plan=dict(frames=30,render_frames=120,render_rate="120",spans=[[0,30]],
                  captions=[dict(frame=7.75,end=8,exact=True)])
        self.assertTrue(quality.coverage_issues(plan,{}))
        self.assertFalse(quality.coverage_issues(plan,{"Caption 1":[1,31,31]}))


class EditingRules(unittest.TestCase):
    def test_hum(self):
        from short_sound import hum_frequency
        t=np.arange(48000*3)/48000
        for f in (50,60,430):
            signal=(np.sin(2*np.pi*f*t)*400).reshape(-1,1600)
            self.assertEqual(hum_frequency(signal),f if f<100 else None)

    def test_bridge(self):
        import tracks
        clip=dict(start=2,offset=1,length=3,path="interview.mp4")
        for lead,tail in ((.4,0),(0,.3)):
            audio=tracks.split_audio(clip,lead,tail,7,6)["clips"][0]
            self.assertAlmostEqual(audio["start"]-audio["offset"],1)
            self.assertAlmostEqual(audio["length"],3+lead+tail)
        with self.assertRaises(ValueError):
            tracks.split_audio(clip,1.1,0,7,6)

    def test_reference_sections(self):
        from reference_library import sections
        from test_reference_library import mix,ref
        style=mix([ref("fast",1),ref("slow",4)])
        words=[dict(start=i*6,word="now!") for i in range(16)]
        parts=sections(style,words,30)
        self.assertEqual([p["name"] for p in parts],["Hook","Body","Development","Close"])
        self.assertEqual(parts[0]["reference"],"fast")
        self.assertEqual(parts[-1]["reference"],"slow")
        self.assertEqual(parts[-1]["end"],900)
        self.assertTrue(all(a["end"]==b["frame"] for a,b in zip(parts,parts[1:])))

    def test_platform_clearance(self):
        from safe_type import MARGINS,place
        for key,(l,t,r,b) in MARGINS.items():
            x,y,x2,y2=place(810,160,.77,[],platform=key)
            self.assertTrue(l<=x<x2<=r and t<=y<y2<=b)

    def test_memory_limit(self):
        from unittest.mock import patch
        import render_compute
        with patch.object(render_compute.psutil,"virtual_memory",return_value=SimpleNamespace(available=900*2**20)):
            self.assertLessEqual(render_compute.resources(2160)["threads"],2)

    def test_fractional_cuts(self):
        for rate in (*clock.RATES,"source"):
            plan=dict(frames=180,spans=[[0,50],[70,200]],frame_cuts=[[5.2,5.9],[7,10.125]])
            clock.configure(plan,dict(avg_frame_rate="30000/1001"),rate,720,False)
            fps=Fraction(plan["full_rate"])
            for i in range(15,plan["render_frames"]-1):
                plan["captions"]=[]
                cue=timeline_tools.cue(plan,float(i/fps),float(1/fps),"X")
                self.assertEqual(clock.presentation_frame(plan,cue["frame"]),i)
                self.assertEqual(clock.presentation_frame(plan,cue["end"]),i+1)
