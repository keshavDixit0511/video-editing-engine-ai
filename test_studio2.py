"""Reels Studio 2 regression checks. Only temporary, generated fixtures."""
import json
from pathlib import Path
import tempfile
import unittest

import numpy as np

import quality
import reference_library
import short_sound
import short_timeline as tl
import timeline_tools
from test_reference_library import mix,ref


class AuditTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)

    def test_automatic_stop_respects_word_boundary(self):
        words=[dict(start=a,end=b,word=w,probability=.99) for a,b,w in
               [(0,.5," I"),(.5,.9," will"),(.9,1.4," never"),(1.4,1.8," go.")]]
        spans,kept,*_=tl.plan(np.full((60,tl.STEP),2000,np.int16),dict(segments=[dict(words=words)]),1)
        self.assertEqual([w["word"] for w in kept],[" I"," will"])
        self.assertEqual(spans,[[0,27]])

    def test_silent_sfx_no_dc(self):
        short_sound.write(self.root/"edit.wav",np.zeros(48000))
        short_sound.mix(self.root,self.root,dict(frames=30,events=[],allow_silence=True),None,-25,True,True)
        self.assertFalse(tl.read_audio(self.root/"mix.wav").any())

    def test_music_retains_direction(self):
        samples=np.arange(48000*4)
        short_sound.write(self.root/"edit.wav",np.zeros(len(samples)))
        bed=self.root/"bed.wav"
        short_sound.write(bed,np.column_stack([.3*np.sin(samples*.1),np.zeros(len(samples))]))
        plan=dict(frames=120,channels=1,events=[])
        short_sound.mix(self.root,self.root,plan,bed,-25,True,False)
        out=tl.read_audio(self.root/"mix.wav")
        self.assertEqual(out.shape,(120,1600,2))
        self.assertTrue(out[:,:,0].any())
        self.assertFalse(out[:,:,1].any())
        self.assertEqual(plan["channels"],2)

    def test_template_preserves_structure_without_private_data(self):
        plan=dict(frames=180,events=[],captions=[])
        data=dict(style=mix([ref("one"),ref("two")]),timeline=plan)
        original=reference_library.template(data)
        plan.update(zoom_keys=[[0,0],[30,.14]],callouts=[dict(category="Hook",card="Pill",palette="Lilac",
                    label="private name",frame=0,end=30)],tracks=[dict(kind="Video",clips=[
                    dict(start=1,length=2,offset=.2,path="private-file.mp4",level=60)])])
        new=reference_library.template(data)
        self.assertNotEqual(new,original)
        self.assertNotIn("private",json.dumps(new))
        self.assertIn("Pill",json.dumps(new))
        self.assertTrue(new["layout"]["tracks"])
        self.assertTrue(new["layout"]["zoom_keys"])

    def test_inset_crossing_between_keys(self):
        clip=dict(start=0,length=6,x=0,y=25,width=15,height=25,level=100,keys=[[5,85,25,15,25,100]])
        plan=dict(frames=300,events=[],captions=[],tracks=[dict(kind="Video",clips=[clip])])
        self.assertTrue(any("Inset" in v for v in quality.timeline_checks(plan)))

    def test_one_frame_caption(self):
        plan=dict(frames=90,full_rate="120",captions=[])
        c=timeline_tools.cue(plan,.5,1/120,"Hi")
        self.assertAlmostEqual(c["end"]-c["frame"],.25)


class Studio2Integration(unittest.TestCase):
    def test_clock_matrix(self):
        import render_clock as clock
        from fractions import Fraction
        for width in clock.SIZES:
            for rate in (*clock.RATES,"source"):
                for n in range(16):
                    with self.subTest(width=width,rate=rate,n=n):
                        plan=dict(frames=90,spans=[[0,31],[44,103]],pad_samples=n*99,
                                  frame_cuts=[[i*4+.25,i*4+.5] for i in range(n)])
                        clock.configure(plan,dict(avg_frame_rate="30000/1001"),rate,width,False)
                        frames=list(clock.schedule(plan))
                        self.assertEqual(len(frames),plan["render_frames"])
                        self.assertEqual(plan["render_size"],[width,width*16//9])
                        seconds=clock.shifted(plan,90)/30
                        self.assertLessEqual(abs(len(frames)-seconds*float(Fraction(plan["render_rate"]))),.500001)
                        self.assertTrue(all(a[1]<b[1] for a,b in zip(frames,frames[1:])))

    def test_grouped_template_refill(self):
        import style_layout as layout
        source=dict(frames=120,tracks=[dict(kind="Video",lock=True,clips=[
            dict(start=i,length=1,offset=0,path="old.mp4",keys=[[.5,0,0,40,40,80]]) for i in (0,2)])])
        plan=dict(frames=60,events=[],captions=[])
        self.assertEqual(layout.adapt(plan,layout.capture(source)),2)
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"new.png"
            path.touch()
            for slot in plan["template_slots"]:
                layout.fill_media(plan,slot,str(path))
        self.assertEqual(len(plan["tracks"]),1)
        self.assertTrue(plan["tracks"][0]["lock"])
        a,b=plan["tracks"][0]["clips"]
        self.assertEqual((a["keys"][0][0],b["start"]),(.25,1))

    def test_music_continues_after_fractional_cut(self):
        import wave
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            bed=root/"test.wav"
            short_sound.write(root/"edit.wav",np.zeros(96000))
            short_sound.write(bed,np.sin(np.arange(96000)*.11)*.2)
            plan=dict(frames=60,events=[],frame_cuts=[[24,27.25]])
            short_sound.mix(root,root,plan,bed,-23,False,False)
            with wave.open(str(root/"mix.wav")) as f:
                self.assertEqual(f.getnframes(),96000-5200)
                f.setpos(24*1600-30)
                region=np.frombuffer(f.readframes(60),"<i2")[::2]
                self.assertGreater(region.std(),1000)
                self.assertLess(np.abs(np.diff(region)).max(),500)

    def test_hooks_exclude_removed_take(self):
        import decisions
        rows=[dict(start=i,end=i+1,text="Why?",score=5-i,quality=.9,confidence=.9) for i in range(3)]
        best=decisions.openings(rows,[(0,1)],2,3)[0]
        self.assertEqual(best["start"],1)
        self.assertIn("sentence ending",best["reason"])

    def test_number_units(self):
        for text in ("120 fps","50 प्रतिशत","10 kg"):
            words=[dict(start=i,end=i+1,word=w,segment=0) for i,w in enumerate(text.split())]
            self.assertEqual(tl.phrases(words,1),[words])

    def test_subtick_words(self):
        words=[dict(start=a,end=b,word=w) for a,b,w in [(0,.42," One"),(.42,.91," more"),(.91,1.4," line")]]
        spans,kept,*_=tl.plan(np.full((60,tl.STEP),1000,np.int16),dict(segments=[dict(words=words)]),1)
        self.assertEqual(spans,[[0,27]])
        self.assertEqual(len(kept),2)

    def test_shot_matching_limits(self):
        from director_fx import shot_light
        values=[dict(t=i/3,light=v) for i,v in enumerate([40]*3+[200]*3)]
        self.assertEqual(shot_light([[0,30],[30,60]],values,1),[[0,7],[30,-7]])
        self.assertFalse(shot_light([[0,30],[30,60]],values,0))

    def test_duplicate_broll(self):
        import director_fx
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for name in ("forest.png","trees.png"):
                (root/name).write_bytes(b"duplicate")
            plan=dict(frames=300,model_free=True,captions=[dict(frame=35,text="forest"),dict(frame=220,text="trees")])
            self.assertEqual(len(director_fx.cutaways(root,plan,root)),1)

    def test_negation_warning(self):
        from studio_pipeline import render_view
        plan=dict(frame_cuts=[[10,20]],captions=[dict(frame=0,end=30,words=[
            dict(start=i*10,end=i*10+10,word=w) for i,w in enumerate(("I","never","agreed"))])],
            titles=[],cutaways=[],callouts=[])
        notes=[]
        view=render_view(plan,notes)
        self.assertTrue(any("never" in msg for msg in notes))
        self.assertEqual(view["captions"][0]["text"],"I agreed")
        self.assertEqual(len(plan["captions"][0]["words"]),3)

    def test_roll_stabilization(self):
        import cv2
        from render_compute import Stabilizer
        frame=np.random.default_rng(12).integers(70,175,(300,180,3),dtype=np.uint8)
        moved=cv2.warpAffine(frame,cv2.getRotationMatrix2D((90,150),.52,1),(180,300),borderMode=cv2.BORDER_REPLICATE)
        stab=Stabilizer()
        stab.update(frame,0,True)
        stab.update(moved,1,False)
        self.assertAlmostEqual(stab.angle,-.52,delta=.18)
        stab.update(frame,2,True)
        self.assertEqual(stab.angle,0)
