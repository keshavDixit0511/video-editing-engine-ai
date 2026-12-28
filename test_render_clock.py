"""Regression checks for native video timing, individual cuts and on-camera text."""
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import wave

import numpy as np
import creative
import render_clock as clock
from safe_type import FaceTrack, overlap, place, Captions
from short_timeline import audio_edit, STEP


class FrameTests(unittest.TestCase):
    def make(self,rate,preview=False,precise=False,source="120/1",cuts=()):
        plan=dict(spans=[[0,10],[20,45],[77,100]],frames=58,frame_cuts=cuts)
        clock.configure(plan,{"avg_frame_rate":source},rate,1080,preview,precise)
        return plan

    def test_all_rates_have_no_cut_drift(self):
        for rate in clock.RATES:
            with self.subTest(rate=rate):
                plan=self.make(rate)
                frames=list(clock.schedule(plan))
                self.assertEqual(len(frames),round(58*rate/30))
                self.assertEqual(sum(row[3] for row in frames),3)
                self.assertEqual(sorted(set(row[0] for row in frames)),[row[0] for row in frames])
                self.assertTrue(all(any(a<=row[2]<b for a,b in plan["spans"]) for row in frames))

    def test_native_fractional_source(self):
        plan=self.make("source",source="60000/1001")
        self.assertEqual(Fraction(plan["render_rate"]),Fraction(60000,1001))
        self.assertEqual(self.make("source",source="240/1")["render_rate"],"120")
        self.assertEqual(self.make("source",source="0/0")["render_rate"],"30")

    def test_preview_cap_does_not_change_export(self):
        plan=self.make("120",True)
        self.assertEqual((plan["render_rate"],plan["export_fps"]),("30","120"))
        self.assertEqual(self.make("120",True,True)["render_rate"],"120")
        clock.configure(plan,{},None,None,False)
        self.assertEqual(plan["render_rate"],"120")
        self.assertEqual(plan["render_size"],[1080,1920])

    def test_frame_cut_keeps_adjacent_source_frames(self):
        p=self.make(120,cuts=[[1,1.25]])
        rows=list(clock.schedule(p))
        self.assertEqual(len(rows),231)
        self.assertEqual([r[0] for r in rows[:6]],[0,1,2,3,5,6])
        self.assertTrue(rows[4][3])
        self.assertEqual(clock.shifted(p,2),1.75)
        self.assertEqual(clock.original(p,1.75/30),2)

    def test_fast_preview_accumulates_short_cuts(self):
        p=self.make(120,preview=True,cuts=[[i,i+.25] for i in range(0,48,2)])
        self.assertEqual(len(list(clock.schedule(p))),52)
        clock.configure(p,{},None,None,False)
        self.assertEqual(len(list(clock.schedule(p))),208)

    def test_audio_loses_exactly_400_samples(self):
        p=self.make(120,cuts=[[1,1.25]])
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/"mix.wav"
            audio_edit(path,np.full((58,STEP),400,np.int16),[(0,58)])
            clock.trim_audio(p,path)
            with wave.open(str(path),"rb") as sound:
                self.assertEqual(sound.getnframes(),58*STEP-400)

    def test_invalid_and_overlapping_cuts(self):
        self.assertEqual(clock.merge_cuts([[6,10],[2,7]],12),[[2,10]])
        for cuts in ([[-1,1]], [[10,8]], [[0,58]], [[50,70]]):
            with self.assertRaises(SystemExit):
                self.make(120,cuts=cuts)
        with self.assertRaises(SystemExit):
            self.make(121)


class LayoutTests(unittest.TestCase):
    def test_multiple_faces_and_controls(self):
        faces=[(65,900,590,1430),(710,1020,960,1395)]
        rect=place(670,176,.68,faces)
        self.assertTrue(68<=rect[0]<rect[2]<=926 and 245<=rect[1]<rect[3]<=1500)
        self.assertFalse(any(overlap(rect,b) for b in faces))

    def test_closeup_suppresses_unreadable_type(self):
        self.assertIsNone(place(601,190,.72,[(0,0,1080,1920)]))

    def test_stability_and_relocation(self):
        rect=place(400,100,.6,[],previous=(500,1100))
        self.assertEqual(rect,(300,1050,700,1150))
        moved=place(400,100,.6,[rect],previous=(500,1100))
        self.assertFalse(overlap(rect,moved))

    def test_retry_anchor_avoids_both_obstacles(self):
        c=Captions.__new__(Captions)
        c.adjustments=[dict(caption=1),dict(caption=1)]
        c.preferred={}
        blocks={(100,760,750,1350),(700,1000,950,1470)}
        c.history={1:dict(w=620,h=130,target=.64,blocks=blocks)}
        x,y=c.corrections()["1"]
        self.assertFalse(any(overlap((x-310,y-65,x+310,y+65),b) for b in blocks))

    def test_face_loss_uses_fallback_and_cut_resets(self):
        image=np.zeros((480,270,3),np.uint8)
        tracker=FaceTrack(lambda frame:[(70,50,151,163),(158,43,212,112)])
        self.assertEqual(len(tracker.update(image,0,True)),2)
        tracker.detect=lambda frame:[]
        self.assertTrue(tracker.update(image,1,True))
        self.assertEqual(tracker.missing,1)

    def test_literal_graphics_and_local_presets(self):
        self.assertEqual(creative.cue("Step 3"),("STEP","3"))
        self.assertEqual(creative.cue("Cost \u20b950,000"),("INR","50,000"))
        self.assertIsNone(creative.cue("a huge profit"))
        self.assertEqual(creative.choose("profit investment tax","auto")[0],"finance")
        self.assertEqual(creative.choose("profit investment tax","minimal")[0],"minimal")


class ManualMediaTests(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.take=Path(tmp.name)/"sample.mp4"
        self.srt=self.take.with_suffix(".srt")

    def test_srt_uses_source_time_and_clips_at_selected_window(self):
        import manual_media
        from short_timeline import speech_words
        self.srt.write_text("1\n00:00:00,000 --> 00:00:02,000\nOne <i>two</i>\n\n"
                            "2\n00:00:02.000 --> 00:00:04.000\nThree\nfour","utf-8-sig")
        transcript=manual_media.subtitles(self.take,1.5,1.)
        self.assertEqual(transcript["text"],"two Three")
        self.assertEqual([(w["start"],w["end"]) for w in speech_words(transcript)],[(0,.5),(.5,1.)])

    def test_overlapping_srt_fails_clearly(self):
        import manual_media
        self.srt.write_text("1\n00:00:00,000 --> 00:00:02,000\nOne\n\n"
                            "2\n00:00:01,000 --> 00:00:04,000\nTwo","utf8")
        with self.assertRaisesRegex(SystemExit,"cue 2"):
            manual_media.subtitles(self.take,0,5)

    def test_missing_srt_allows_pause_cuts_and_duration_limit(self):
        import manual_media
        import short_timeline as tl
        audio=np.full((120,STEP),3000,np.int16)
        audio[20:60]=0
        spans,words,changes,_=tl.plan(audio,manual_media.subtitles(self.take,0,4),2)
        self.assertEqual(words,[])
        self.assertEqual(sum(b-a for a,b in spans),60)
        self.assertEqual([row[-1] for row in changes],["pause","duration limit"])

    def test_model_free_assets_match_filenames_only(self):
        import director_fx
        from unittest.mock import patch
        folder=self.take.parent
        (folder/"coffee.jpg").touch()
        plan=dict(model_free=True,frames=100,captions=[dict(frame=32,text="Coffee")])
        with patch.object(director_fx,"offline",side_effect=AssertionError):
            self.assertEqual(director_fx.cutaways(folder,plan,folder)[0]["reason"],"keyword")
            plan["captions"][0]["text"]="Tea"
            self.assertFalse(director_fx.cutaways(folder,plan,folder))

    def test_model_free_flag_is_opt_in(self):
        import argparse
        import short_edit
        cli=argparse.ArgumentParser()
        short_edit.arguments(cli.add_subparsers())
        self.assertFalse(cli.parse_args(["edit"]).model_free)
        self.assertTrue(cli.parse_args(["edit","--model-free"]).model_free)


if __name__=="__main__":
    unittest.main()
