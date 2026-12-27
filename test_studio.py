"""Check local planning and audio behavior without a GPU or network."""
import contextlib
import json
from pathlib import Path
import tempfile
from unittest import TestCase,mock

import numpy as np

import decisions
from short_timeline import FPS,STEP,read_audio
from short_sound import accents,align,mix,write
from studio_pipeline import validate
from director_fx import cutaways
from short_edit import dimensions


class StudioTests(TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root=Path(folder.name)
        self.style=dict(shot=2.5,caption_y=.70,punch=.08,words=3,title_interval=4,
                        typeface="Impact",font=94,accent=[250,211,100],transition="push")
        self.obs=[dict(t=.1,quality=.9,face_bottom=.43,hands=[[.5,.70]])]
        self.words=[dict(start=i*14,end=i*14+12,word=" "+x,segment=0)
                    for i,x in enumerate("A great idea starts a conversation right now".split())]

    def timeline(self):
        return decisions.arrange(self.words,[(0,120)],self.style,self.obs,[20,40,60,80])

    def test_bypass_hand(self):
        edit=self.timeline()
        self.assertNotEqual(edit["captions"][0]["y"],.70)
        self.assertGreater(len(edit["titles"]),0)

    def test_good_opening(self):
        data=dict(segments=[dict(words=[dict(word=" "+word,start=i,end=i+.7,probability=.96)
                                        for i,word in enumerate("Good evening. Why waste 3 hours?".split())])])
        self.assertGreater(decisions.story(data,self.obs)[1]["score"],decisions.story(data,self.obs)[0]["score"])

    def test_corrected_words(self):
        edit=self.timeline()
        edit["captions"][0]["text"]="Something new"
        validate(edit,self.style,np.zeros(120),self.root)
        self.assertEqual(edit["captions"][0]["words"][0]["word"],"Something new")

    def test_invalid_insert(self):
        edit=self.timeline()
        edit["cutaways"]=[dict(frame=0,end=20,asset="../unrelated.mp4")]
        with self.assertRaises(SystemExit):
            validate(edit,self.style,np.zeros(120),self.root)

    def test_match_local(self):
        edit=self.timeline()
        (self.root/"conversation.mp4").touch()
        with mock.patch("director_fx.offline",return_value={"conversation.mp4":[.12,.09,.12]}):
            self.assertEqual(cutaways(self.root,edit,self.root)[0]["reason"],"keyword")

    def test_beats(self):
        x=np.zeros(8000*3)
        for k in range(1,6):
            x[4000*k:4000*k+90]=.7
        self.assertEqual(accents(x),[15,30,45,60,75])
        offset,beats=align([12,27,42,57],[(0,24),(24,55)])
        self.assertEqual(offset,3)
        self.assertIn(24,beats)

    def test_audio_length(self):
        n=127
        x=.15*np.sin(np.arange(n*STEP)*.05)
        write(self.root/"edit.wav",x)
        mix(self.root,self.root,dict(frames=n,events=[]),None,-25,True,False)
        self.assertEqual(read_audio(self.root/"mix.wav").shape,(n,STEP))

    def test_learn(self):
        with mock.patch.object(decisions,"PREFS",self.root):
            path=self.root/"edit.json"
            path.write_text(json.dumps(dict(style=self.style)))
            decisions.favorite(path)
            self.assertEqual(decisions.preferences({},"learned")["accent"],[250,211,100])

    def test_phone_rotation(self):
        self.assertEqual(dimensions({"width":1920,"height":1080,"side_data_list":[{"rotation":90}]}),(1080,1920))
