"""Check local planning and audio behavior without a GPU or network."""
import json
from pathlib import Path
import tempfile
from unittest import TestCase,mock

import numpy as np

import decisions
from short_timeline import STEP,read_audio
from short_sound import accents,align,mix,write
from studio_pipeline import validate
from director_fx import cutaways
from quality import dimensions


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

    def test_studio_review_navigation(self):
        try:
            import studio
        except ImportError as error:
            self.skipTest(str(error))
        try:
            win=studio.tk.Tk()
        except studio.tk.TclError as error:
            self.skipTest(str(error))
        win.withdraw()
        self.addCleanup(win.destroy)
        with mock.patch.object(studio,"ROOT",self.root):
            ui=studio.Studio(win)
            path=self.root/"export"/"sample.edit.json"
            plan=dict(recipe=dict(take="recording.mp4",refs=["first.mp4","second.mp4"]),
                      timeline=dict(captions=[dict(frame=0,end=20,text="Hello")],
                                    titles=[],cutaways=[],events=[dict(frame=21,kind="push")]),
                      style={},output_seconds=2,review_source_seconds=[],removed_source_seconds=[],
                      story=dict(hook_options=[],notes=[]))
            path.write_text(json.dumps(plan),encoding="utf8")
            ui.load(path)
            win.update_idletasks()
            self.assertEqual(ui.inputs["flowers"].get(),"auto")
            ui.inputs["flowers"].set("off")
            self.assertEqual(ui.current_settings()["flowers"],"off")
            ui.inputs["flowers"].set("auto")
            self.assertFalse(ui.inputs["blueprint"].get())
            ui.inputs["blueprint"].set(True)
            self.assertTrue(ui.current_settings()["blueprint"])
            ui.inputs["blueprint"].set(False)
            self.assertEqual(ui.sources["ref"][0]["text"],"2 references")
            caption,transition=ui.tree.get_children()
            ui.track.set("Caption")
            ui.filter_rows()
            self.assertEqual(ui.tree.get_children(),(caption,))
            ui.jump(transition)
            self.assertEqual(ui.tree.selection(),(transition,))
            self.assertEqual(ui.tree.get_children(),(caption,transition))
            self.assertEqual(ui.track.get(),"All tracks")
            ui.dirty=True
            with mock.patch.object(studio.messagebox,"askokcancel",return_value=False):
                ui.new_reel()
                self.assertEqual(ui.report,path)
            with mock.patch.object(studio.messagebox,"askokcancel",return_value=True):
                ui.new_reel()
            self.assertIsNone(ui.data)
            self.assertEqual(ui.inputs["ref"].get(),"")
            self.assertEqual(ui.sources["ref"][0]["text"],"Auto Mix")

    def test_failed_model_download_keeps_prior_file(self):
        from io import BytesIO
        import vision_setup
        face = self.root/"face.tflite"
        face.write_bytes(b"previous")
        with mock.patch.object(vision_setup, "CACHE", self.root), \
                mock.patch("urllib.request.urlopen", return_value=BytesIO(b"bad download")), \
                self.assertRaisesRegex(SystemExit, "Model check failed"):
            vision_setup.check("face.tflite", download=True)
        self.assertEqual(face.read_bytes(), b"previous")
        self.assertFalse(list(self.root.glob("*.part")))

    def test_changed_take_stops_before_analysis(self):
        import studio_pipeline
        take = self.root/"modified.mp4"
        take.touch()
        report = {"recipe":{"signature":[str(take), 1234, 0]}}
        with mock.patch("quality.probe") as probe, self.assertRaisesRegex(SystemExit,"recording changed"):
            studio_pipeline.process(mock.Mock(take=take, seconds=30), self.root, report, [], [], {}, None)
        probe.assert_not_called()

    def test_hidden_titles_skip_rasterization(self):
        from short_type import title_masks
        with mock.patch("short_type.subprocess.check_output") as ffmpeg:
            self.assertEqual(title_masks(self.root, self.style, [dict(frame=0,end=0,word="Hidden")]), [])
        ffmpeg.assert_not_called()

    def test_phone_rotation(self):
        self.assertEqual(dimensions({"width":1920,"height":1080,"side_data_list":[{"rotation":90}]}),(1080,1920))
