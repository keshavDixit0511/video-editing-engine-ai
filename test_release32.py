"""Release gates for Studio 3.2. No network, credentials or personal footage."""
import argparse
from itertools import permutations
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np
import blueprint
import motion
import quality
import reference_library as library
import render_clock as clock
import short_edit
import studio_update as updates
from test_reference_library import ref


def select(items,flowers=True):
    with patch.object(blueprint,"extract",side_effect=lambda n:dict(clip=n)):
        return library.select(items,[],10,[dict(light=120,contrast=55)],
            frame_paths={id(p):i for i,(p,_,_) in enumerate(items)},allow_flowers=flowers)


class Release32(unittest.TestCase):
    def test_empty_pool_regression(self):
        items=[ref("A"),ref("B"),ref("C",2,True),ref("D",3,True)]
        for p,_,_ in items[:2]:
            p["floral"]=dict(petals=10)
        for order in permutations(items):
            result=select(order)
            self.assertEqual(set(result["sources"]),set(library.ROLES))
            self.assertLessEqual(len({p["reference"] for p in result["measurements"]}&{"C","D"}),1)
        self.assertFalse(any("floral" in p for p in select(items,False)["measurements"]))

    def test_duplicate_basename(self):
        style=select([ref("same.mp4",2),ref("same.mp4",4)])
        self.assertEqual(style["blueprint"]["Captions"]["clip"],1)
        self.assertNotEqual(style["sources"]["Pacing"]["reference"],style["sources"]["Captions"]["reference"])

    def test_caption_quality_beats_variety(self):
        style=select([ref("a",2,captions=50),ref("b",5,captions=3)])
        self.assertEqual(style["sources"]["Captions"]["reference"],"a")

    def test_grouped_beats(self):
        plan=dict(frames=150,frame_cuts=[[10,40]],music_beats=[24,48,72,96,120,144],
                  events=[dict(frame=i,reason="music beat") for i in (48,72,96,120)])
        def positions():
            return [clock.shifted(plan,e["frame"]) for e in clock.visible_events(plan)]
        self.assertEqual(positions(),[24,48,72,96])
        plan["frame_cuts"]=[[10,80]]
        self.assertEqual(positions(),[24,48])
        plan["frame_cuts"]=[[2,9.5],[12,29]]
        plan["events"][1]["locked"]=True
        self.assertIn(47.5,positions())
        self.assertEqual(positions(),sorted(positions()))
        self.assertEqual(plan["events"][0]["frame"],48)

    def test_overrides_rejected_before_media_access(self):
        parser=argparse.ArgumentParser()
        short_edit.arguments(parser.add_subparsers())
        for flag in ("--no-grade","--seconds 60","--music-db -25","--no-clean","--remove 0.2-1.2",
                     "--no-titles","--pace quiet","--polish","--start 0","--sfx"):
            args=parser.parse_args(["edit","--plan","missing.json",*flag.split()])
            with self.assertRaisesRegex(SystemExit,flag.split()[0]):
                short_edit.edit(args,None)

    def test_missing_visibility(self):
        plan=dict(frames=150,render_frames=150,render_rate="30",spans=[[0,150]],
                  flowers=dict(ticks=[0,30,60,90,120,150]),captions=[],events=[])
        issues=quality.coverage_issues(plan,{"Flowers":[150,0,149]})
        self.assertTrue(any("not measured" in s for s in issues))

    def test_archive_and_guide(self):
        from studio import export_message
        self.assertIn("Review flags",export_message(dict(archive_status="pending review")))
        self.assertIn("failed",export_message(dict(archive_status="failed")))
        self.assertIn("saved",export_message(dict(archive_status="saved")))
        html=Path(__file__).with_name("Auto Mix Guide.html").read_text("utf8")
        self.assertIn("<b>Refs</b>",html)
        self.assertNotIn("<b>Styles</b>",html)
        self.assertNotIn("<b>Look</b>",html)

    def test_local_effects_deterministic(self):
        a=np.random.default_rng(32).integers(0,255,(160,90,3),dtype=np.uint8)
        for kind in ("film-grain","focus-pull","light-leak"):
            fx=motion.Transition()
            cue=dict(kind=kind,frame=30)
            b=fx.paint(a.copy(),30,cue)
            self.assertFalse(np.array_equal(a,b))
            np.testing.assert_array_equal(b,fx.paint(a.copy(),30,cue))
            np.testing.assert_array_equal(a,fx.paint(a.copy(),40,cue))

    def test_mixed_script_layout_and_safe_region(self):
        import safe_type,short_type
        words="30 fps mein \u0935\u0940\u0921\u093f\u092f\u094b".split()
        size,split,width=short_type.layout(words,"Nirmala UI",64)
        self.assertGreaterEqual(size,32)
        self.assertLessEqual(width,806)
        boxes=[(170,350,910,1100),(200,1120,800,1250)]
        r=safe_type.place(600,120,.52,boxes)
        self.assertTrue(r and not any(safe_type.overlap(r,b) for b in boxes))

    def test_template_motion_without_source_names(self):
        import copy
        cue=dict(t=1,beat=False,kind="rack",duration=8)
        scan=dict(active=3,frames=90,keys=[dict(t=1,dx=.01,dy=0,ink=None)],cues=[cue])
        donor=copy.deepcopy(scan)
        donor["cues"][0].update(kind="right",curve="brake",confidence=.8)
        plan=dict(frames=90,spans=[(0,90)],captions=[],titles=[],events=[],music_beats=[])
        blueprint.apply(plan,dict(blueprint=dict(scan,Motion=donor)),[],True)
        self.assertEqual(plan["events"][0]["kind"],"right")
        self.assertEqual(plan["events"][0]["curve"],"brake")

    def test_source_parity_fallback(self):
        import render_compute,cv2
        device=render_compute.Compute(False,(24,24))
        device.enabled.add("grade")
        device.metrics["grade"]={}
        img=np.zeros((24,24,3),np.uint8)
        def bad(source):
            return cv2.UMat(img+1) if isinstance(source,cv2.UMat) else img
        np.testing.assert_array_equal(device.run("grade",bad,img),img)
        self.assertNotIn("grade",device.enabled)

    def test_channel_isolation(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/updates.MARKER).touch()
            u=updates.Updater(root)
            updates.store(u.state,dict(revision=updates.BASE))
            for stable,branch in ((True,"stable"),(False,"main")):
                u.select_channel(stable)
                with patch.object(updates.GitHub,"api",return_value={"sha":updates.BASE}) as api:
                    u.check()
                    api.assert_called_once_with("/commits/"+branch)
            u.pending.touch()
            with self.assertRaises(updates.UpdateError):
                u.select_channel(True)
