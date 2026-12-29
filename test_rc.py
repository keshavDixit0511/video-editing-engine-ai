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
