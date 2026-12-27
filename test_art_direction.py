"""Regression tests for timing, graphics layout, reference reuse and inserts."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

import art_direction as art
import decisions
import director_fx as fx
import quality
import reference_library
import short_type
from short_timeline import STEP
from short_visuals import movement
from studio_pipeline import validate


class ArtDirectionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.style = art.standalone("editorial")
        words=[dict(word=" "+word, start=i*14+3, end=i*14+12,segment=0)
               for i,word in enumerate("One idea. One voice. Your next reel starts here.".split())]
        self.plan=decisions.arrange(words,[[0,150]],self.style,[],[])

    def test_look_override_keeps_cuts_and_reuses_original_font_size(self):
        report=dict(recipe={},style=self.style,timeline=self.plan)
        art.override(report,"look","impact")
        first=self.style["font"]
        art.override(report,"look","clean")
        art.override(report,"look","impact")
        self.assertEqual(first,self.style["font"])
        self.assertEqual(self.plan["spans"],[[0,150]])

    def test_frame_change_retains_selected_source(self):
        original=art.place(self.plan,30,"video.mp4",2)
        original["match_frame"]=80
        edited=art.place(self.plan,30,"video.mp4",1,"frame")
        self.assertEqual(edited["match_frame"],80)
        replacement=art.place(self.plan,30,"other.mp4",1,"fill")
        self.assertNotIn("match_frame",replacement)

    def test_auto_respects_palette_and_reference_font(self):
        self.style.pop("look")
        self.style.update(shot=1.3,accent=[211,23,80],typeface="Arial")
        art.direct(self.style,"auto")
        self.assertEqual(self.style["look"],"impact")
        self.assertEqual(self.style["accent"],[211,23,80])
        self.assertEqual(self.style["typeface"],"Arial")

    def test_template_keeps_look_without_name(self):
        art.arrange_graphics(self.plan,"Sample name | Designer")
        out=reference_library.template(dict(style=self.style,timeline=self.plan))
        self.assertEqual(out["look"],"editorial")
        self.assertNotIn("Sample name",str(out))
        self.assertNotIn("reel",str(out))
        self.assertEqual(art.direct(out,"auto")["look"],"editorial")

    def test_standalone_requires_explicit_selection(self):
        with self.assertRaises(SystemExit):
            art.standalone("auto")

    def test_opening_and_conflicts_are_reversible(self):
        self.plan["events"]=[dict(frame=24,kind="whip")]
        title=self.plan["titles"][0]
        self.assertEqual(title["frame"],0)
        art.place(self.plan,8,"clip.mp4",1)
        art.arrange_graphics(self.plan)
        self.assertEqual(title["end"],0)
        self.assertIn("render_y",self.plan["captions"][0])
        self.assertTrue(self.plan["events"][0]["covered"])
        self.plan["cutaways"].clear()
        art.arrange_graphics(self.plan)
        self.assertEqual(title["end"],40)
        self.assertNotIn("render_y",self.plan["captions"][0])
        self.assertFalse(self.plan["events"][0]["covered"])

    def test_speaker_reading_window(self):
        art.arrange_graphics(self.plan," Maya  |  Design ")
        item=self.plan["lower_third"]
        self.assertEqual(item["role"],"Design")
        self.assertGreaterEqual(item["frame"],self.plan["titles"][0]["end"])
        art.place(self.plan,41,"image.jpg",4)
        art.arrange_graphics(self.plan,"Maya")
        self.assertNotIn("lower_third",self.plan)

    def test_manual_overrides_and_bounds(self):
        art.place(self.plan,22,"wide.jpg",1)
        art.place(self.plan,51,"other.jpg",1,"frame")
        art.place(self.plan,135,"other.jpg",2,"fill")
        a,b=self.plan["cutaways"]
        self.assertEqual((a["frame"],b["end"]),(51,150))
        with self.assertRaises(ValueError):
            art.place(self.plan,0,"a",float('nan'))
        with self.assertRaises(ValueError):
            art.place(self.plan,30,"a",1,"stretch")
        (self.folder/"other.jpg").touch()
        b["frame"]=65
        with self.assertRaises(SystemExit):
            validate(self.plan,self.style,np.zeros(150),self.folder)

    def test_match_uses_winning_sample(self):
        (self.folder/"voice.mp4").touch()
        scores=[dict(index=234,score=.11)]*len(self.plan["captions"])
        with patch.object(fx,"offline",return_value={"voice.mp4":scores}):
            shot=fx.cutaways(self.folder,self.plan,self.folder)[0]
        self.assertEqual((shot["reason"],shot["match_frame"]),("keyword",234))

    def test_fit_box(self):
        for iw,ih in [(720,1280),(1280,720),(1000,1000),(940,1080),(321,80)]:
            w,h=fx.fit_box(iw,ih,886,940)
            self.assertLessEqual(w,886)
            self.assertLessEqual(h,940)
            self.assertAlmostEqual(iw/ih,w/h,delta=.012)

    def test_push_settles_and_resets(self):
        self.assertFalse(movement([],[[0,90]],90,self.style).any())
        curve=movement([dict(frame=15,kind="push")],[[0,60],[75,105]],90,self.style)
        self.assertEqual(curve[14],0)
        self.assertGreater(curve[22],0)
        self.assertEqual(curve[34],curve[59])
        self.assertEqual(curve[60],0)

    def test_corrected_phrase_has_individual_highlights(self):
        words=[dict(start=3,end=31,word="That sounds great")]
        result=short_type.timed_words(words)
        self.assertEqual(len(result),3)
        self.assertEqual((result[0]["start"],result[-1]["end"]),(3,31))
        self.assertEqual(result[0]["end"],result[1]["start"])
        short_type.captions(self.folder,[words],self.style,40)
        ass=(self.folder/"words.ass").read_text(encoding="utf-8-sig")
        self.assertEqual(ass.count(r"{\1c&HFFFFFF&}"),3)
        self.assertIn("That sounds great",(self.folder/"short.srt").read_text(encoding="utf8"))

    def test_wrapping_and_unsafe_markup(self):
        size,split,width=short_type.layout("Longer phrases stay together".split(),"Segoe UI",110)
        self.assertIsNotNone(split)
        self.assertLessEqual(width,806)
        self.assertGreaterEqual(size,32)
        self.assertNotIn("\\",short_type.safe(r"{\pos(2,3)}"))

    def test_hindi_word_marks(self):
        self.assertIn("कैसे",decisions.tokens("कैसे बनाएं?"))

    def test_cover_avoids_inserts(self):
        art.place(self.plan,0,"photo.png",1.3)
        art.arrange_graphics(self.plan)
        self.assertGreaterEqual(quality.cover_frame(self.plan,[]),39)

    def test_multiple_retakes_protect_only_the_best(self):
        audio=np.full((270,STEP),2400,np.int16)
        words=[]
        observations=[]
        for i,phrase in enumerate(["This looks great."]*2+["Watch my demo."]*2):
            start=i*2
            words.extend(dict(start=start+j*.3,end=start+j*.3+.27,probability=.98,word=" "+w)
                         for j,w in enumerate(phrase.split()))
            audio[start*30+28:start*30+60]=0
            observations.append(dict(t=start+.2,quality=.3 if i==1 else .95))
        _,kept,changes,_,_=decisions.editorial(audio,dict(segments=[dict(words=words)]),
                                               observations,30,[],False,False,False)
        self.assertIn("lower-quality repeated take",[c[2] for c in changes])
        self.assertTrue(any(c[2].startswith("exact restart") for c in changes))
        self.assertEqual(len(kept),6)
