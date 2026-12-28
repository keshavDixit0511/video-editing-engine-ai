import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
import wave
import numpy as np
import render_clock as clock
import short_timeline as tl
import short_type


class PrecisionTests(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work=Path(tmp.name)
        self.words=[dict(start=i*20,end=i*20+20,word=" "+w) for i,w in enumerate("I never agreed.".split())]

    def test_exact_tail(self):
        path=self.work/"a.wav"
        with wave.open(str(path),"wb") as w:
            w.setparams((1,2,48000,0,"NONE",""))
            w.writeframes(np.full(49200,2000,np.int16))
        audio=tl.read_audio(path)
        self.assertEqual(len(audio),31)
        p=dict(frames=31,spans=[[0,31]],pad_samples=400)
        clock.configure(p,{"avg_frame_rate":"120/1"},120,1080,False)
        self.assertEqual(len(list(clock.schedule(p))),123)
        self.assertEqual(clock.shifted(p,31),30.75)
        tl.audio_edit(path,audio,p["spans"])
        clock.trim_audio(p,path)
        with wave.open(str(path)) as f:
            self.assertEqual(f.getnframes(),49200)

    def test_removed_word_not_in_either_caption_track(self):
        plan=dict(frame_cuts=[[20,40]],frames=60)
        style=dict(font=84,accent=[255,255,255],caption_y=.7)
        tiles=short_type.captions(self.work,[self.words],style,60,plan=plan)
        self.assertEqual(len(tiles),2)
        for filename in ("words.ass","short.srt"):
            self.assertNotIn("never",(self.work/filename).read_text("utf8"))
        self.assertEqual(len(self.words),3)

    def test_silent_manual_timeline(self):
        p=tl.plan(np.zeros((61,tl.STEP),np.int16),dict(manual=True,segments=[]),2)
        self.assertEqual(p[0],[[0,60]])

    def test_no_partial_srt_word_at_limit(self):
        words=[dict(w,start=w["start"]/30,end=w["end"]/30) for w in self.words]
        p=tl.plan(np.full((60,tl.STEP),2000,np.int16),dict(manual=True,segments=[dict(words=words)]),1)
        self.assertEqual([w["word"] for w in p[1]],[" I"])
        self.assertLessEqual(p[0][-1][1],20)

    def test_adjacent_subtitle_cues(self):
        from manual_media import subtitles
        path=self.work/"a.mp4"
        path.with_suffix(".srt").write_text("1\n00:00:00,000 --> 00:00:00,500\nhello\n\n2\n00:00:00,600 --> 00:00:01,000\nworld")
        _,words,*_=tl.plan(np.zeros((60,tl.STEP),np.int16),subtitles(path,0,2),2)
        self.assertEqual(len(tl.phrases(words,4)),2)

    def test_transitions(self):
        import motion
        for kind in motion.KINDS:
            with self.subTest(kind=kind):
                fx=motion.Transition()
                event=dict(frame=1,kind=kind)
                for t in (0,1,3,10):
                    frame=np.full((320,180,3),t*20,np.uint8)
                    out=fx.paint(frame,t,event)
                    self.assertEqual(out.shape,frame.shape)
                    self.assertEqual(out.dtype,np.uint8)

    def test_graphic_variants_and_protection(self):
        import accents
        from itertools import product
        for shape,color,entry in product(accents.SHAPES,accents.COLORS,accents.ENTRIES):
            item=dict(shape=shape,color=color,entry=entry,slot="High")
            frame=np.zeros((430,640,3),np.uint8)
            self.assertIsNone(accents.draw(frame,item,2,(255,255,255),lambda box:False))
            self.assertFalse(frame.any())
            self.assertTrue(accents.draw(frame,item,2,(255,255,255),lambda box:True))
            self.assertTrue(frame.any())

    def test_preview_invalidation(self):
        from timeline_tools import preview_key
        take=self.work/"take.mp4"
        take.write_bytes(b"clip")
        data=dict(recipe=dict(take=str(take)),timeline=dict(cutaways=[]))
        def key():
            return preview_key(self.work,data,take,False)
        original=key()
        self.assertIsNotNone(original)
        self.assertEqual(original,key())
        take.write_bytes(b"new media")
        self.assertNotEqual(original,key())
        old=key()
        data["timeline"]["zoom_keys"]=[[0,.1]]
        self.assertNotEqual(old,key())

    def test_tracking_holds_at_cut(self):
        from safe_type import RegionTracker
        tracker=RegionTracker([[0,80,80,400,400]])
        frame=np.zeros((480,270,3),np.uint8)
        frame[25:95,25:95]=np.random.default_rng(1).integers(0,256,(70,70,3),dtype=np.uint8)
        tracker.update(frame,0,False)
        moved=tracker.update(np.roll(frame,5,axis=1),1,False)
        self.assertAlmostEqual(moved[0][0],100,delta=2)
        self.assertEqual(moved,tracker.update(frame,2,True))
        self.assertEqual(tracker.failures,1)

    def test_restore_linked_graphics(self):
        from studio_pipeline import render_view
        plan=dict(frames=60,frame_cuts=[[20,40]],captions=[dict(frame=0,words=self.words)],
                  titles=[dict(frame=0)],cutaways=[dict(frame=0,reason="manual")],callouts=[])
        view=render_view(plan,[])
        self.assertFalse(view["titles"])
        self.assertEqual(view["captions"][0]["text"],"I agreed.")
        self.assertEqual(view["cutaways"],plan["cutaways"])
        self.assertTrue(plan["titles"])

    def test_stereo_trim(self):
        path=self.work/"stereo.wav"
        samples=np.tile(np.array([1000,-1200],np.int16),(48000,1))
        with wave.open(str(path),"wb") as w:
            w.setparams((2,2,48000,0,"NONE",""))
            w.writeframes(samples)
        cuts=clock.manual_edges([[0,30]],[(.5,.5+1/120)])
        clock.trim_audio(dict(frames=30,frame_cuts=cuts),path)
        with wave.open(str(path)) as f:
            self.assertEqual(f.getnframes(),47600)
            # The first 120 samples fade in to prevent clicks.
            f.setpos(200)
            np.testing.assert_array_equal(np.frombuffer(f.readframes(1),np.int16),samples[0])
