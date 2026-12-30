"""Local regressions for source isolation, timing, QA and framed inserts."""
import argparse
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import cv2
import numpy as np
import quality
import reference_library
import render_clock
import short_edit
import studio_pipeline
import tracks
from fractions import Fraction


class Release31(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.take=self.root/"take.mp4"
        self.take.touch()
        self.parser=argparse.ArgumentParser()
        short_edit.arguments(self.parser.add_subparsers())

    def test_modes(self):
        paths=[self.root/f"{i}.mp4" for i in range(2)]
        for p in paths:
            p.touch()
        for flags,mode,expected in [
            (["--look","impact","--ref","missing"],"Style only",[]),
            (["--flowers","on","--ref",str(paths[0])],"Style only",[]),
            (["--ref",str(paths[0])],"Single reference",paths[:1]),
            (["--ref",str(paths[0]),"--ref",str(paths[1])],"Auto Mix",paths)]:
            args=self.parser.parse_args(["edit",str(self.take),*flags])
            with patch.object(short_edit,"videos",side_effect=AssertionError),patch.object(studio_pipeline,"process") as run:
                short_edit.edit(args,self.root)
                self.assertEqual(args.mode,mode)
                self.assertEqual(run.call_args.args[3],expected)

    def test_plan_conflict(self):
        p=self.root/"x.json"
        p.write_text('{"recipe":{"controls":{"flowers":"on"}}}')
        args=self.parser.parse_args(["edit","--plan",str(p),"--flowers","off"])
        with patch("projects.materialize",side_effect=lambda data:data),patch("projects.resolve",side_effect=lambda data,path:data):
            with self.assertRaisesRegex(SystemExit,"new plan"):
                short_edit.edit(args,self.root)

    def test_cut_and_music_clock(self):
        plan=dict(frames=150,captions=[],events=[dict(frame=24,kind="push"),dict(frame=36,reason="music beat")],
                  music_beats=[12,24,36],frame_cuts=[[15,30]],flowers=dict(ticks=[0,12,24,36,150],timing="music"))
        view=studio_pipeline.render_view(plan,[])
        self.assertEqual([e["frame"] for e in view["events"]],[51])
        self.assertEqual(render_clock.shifted(view,51),36)
        self.assertTrue(view["flowers"]["continuous"])
        self.assertEqual(len(plan["events"]),2)
        for rate in ("24","30","60","120","30000/1001"):
            view.update(render_frames=540,render_rate=rate,render_size=[720,1280],spans=[[0,150]])
            self.assertIn(round(1.2*float(Fraction(rate))),quality.checkpoints(view))

    def test_flagged_export(self):
        p=self.root/"x.json"
        for flag in (dict(issues=["Missing text"]),dict(review_required=True)):
            p.write_text(json.dumps(dict(checks=dict(full_decode=True,video=[720,1280],**flag))))
            self.assertIsNone(reference_library.archive(self.take,p,self.root/"refs"))
            self.assertFalse((self.root/"refs").exists())

    def test_framed_geometry_and_seek(self):
        for w,h in [(96,72),(72,72),(36,96)]:
            path=self.root/f"{w}.avi"
            writer=cv2.VideoWriter(str(path),cv2.VideoWriter_fourcc(*"MJPG"),30,(w,h))
            for i in range(30):
                writer.write(np.full((h,w,3),20+i*6,np.uint8))
            writer.release()
            clip=dict(path=str(path),placement="frame",start=0,offset=0)
            for start in (0,17):
                layer=tracks.Layers(dict(render_rate="30"))
                try:
                    for i in range(start,30):
                        image=layer.read(0,clip,i/30,90,160)
                        self.assertEqual(image.shape,(160,90,4))
                        self.assertEqual(image[0,0,3],0)
                        self.assertLess(abs(int(image[80,45,0])-20-i*6),6)
                        self.assertEqual(image[80,45,3],255)
                finally:
                    layer.close()
