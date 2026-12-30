"""2.3 release gates for real editing operations."""
import json
from pathlib import Path
import tempfile
import unittest
import wave
import numpy as np
import projects
import render_clock
import timeline_tools
import tracks


class Release(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.source=self.root/"take.wav"
        self.wav(self.source,12000)
        self.data=dict(recipe=dict(take=str(self.source),signature=projects.signature(self.source)),
                       timeline=dict(cutaways=[],frames=30,export_fps="24",export_width=720))

    def wav(self,path,value):
        with wave.open(str(path),"wb") as f:
            f.setparams((2,2,48000,0,"NONE",""))
            f.writeframes(np.full((48000,2),value,np.int16).tobytes())

    def test_cut(self):
        p=dict(frames=78,spans=[[0,15],[22,38],[43,90]])
        render_clock.configure(p,{},24,720,False)
        self.assertLess(list(render_clock.schedule(p))[24][0],30)

    def test_verify(self):
        p=dict(frames=78,spans=[[0,15],[22,38],[43,90]])
        render_clock.configure(p,{},24,720,False)
        rows=list(render_clock.schedule(p))
        rows[24]=(30,*rows[24][1:])
        with self.assertRaises(SystemExit):
            render_clock.audit_schedule(p,rows)

    def test_draft(self):
        self.data["_draft"]=dict(base=dict(width=720,fps="24"),values=dict(width=1080,fps="60"))
        plan=projects.materialize(self.data)["timeline"]
        self.assertEqual((plan["export_width"],plan["export_fps"]),(1080,"60"))

    def test_split(self):
        clip=dict(path=str(self.source),length=1.,offset=0.,start=0.,fade=.012)
        def mix(clips):
            out=self.root/"out.wav"
            self.wav(out,0)
            tracks.audio(dict(tracks=[dict(kind='Audio',clips=clips)]),out)
            return out.read_bytes()
        self.assertTrue(mix([clip])==mix(tracks.split(clip,.5)))

    def test_preview(self):
        def key(c):
            return timeline_tools.preview_key(self.root,dict(self.data,project_id=c*32),self.source,True)
        self.assertNotEqual(key("a"),key("b"))

    def test_portable(self):
        path=projects.portable(self.data,self.root/"copy")
        next((path.parent/"media").iterdir()).unlink()
        plan=projects.resolve(json.loads(path.read_text("utf8")),path,recover=True)
        self.assertEqual(len(projects.missing(plan)),1)

    def test_audio_steps(self):
        import short_sound
        with wave.open(str(self.source),"wb") as f:
            f.setparams((1,2,48000,0,"NONE",""))
            f.writeframes(np.repeat(np.array([-12000,12000],np.int16),24000).tobytes())
        plan={}
        short_sound.finish_mix(self.source,plan,False)
        self.assertIn("abrupt",plan["audio_notes"][0])

    def test_room_balance(self):
        import short_sound
        dry=np.full((32,1600),50,np.int16)
        dry[16:]=200
        plan=dict(spans=[[0,16],[22,38]],captions=[])
        self.assertLess(short_sound.room_balance(dry,plan)[16],1)
        plan["captions"]=[dict(frame=10,end=18)]
        self.assertTrue((short_sound.room_balance(dry,plan)==1).all())

    def test_assets(self):
        sounds=self.root/"Sound effects"
        sounds.mkdir()
        self.wav(sounds/"tap.wav",123)
        self.data["recipe"].update(sfx=True,refs=[str(self.source)])
        path=projects.portable(self.data,self.root/"packed",self.root,True)
        loaded=projects.resolve(json.loads(path.read_text("utf8")),path)
        self.assertFalse(projects.missing(loaded))
        self.assertEqual(loaded["recipe"]["assets"][0]["name"],"tap.wav")
        self.assertTrue(Path(loaded["recipe"]["refs"][0]).is_file())

    def test_pacing(self):
        import decisions
        audio=np.full((240,1600),300,np.int16)
        profile=dict(shot=2,caption_y=.6,words=4,transition="match")
        plan=decisions.choose_rhythm([],[[0,240]],profile,[],[],False,audio)
        review=plan["rhythm_review"]
        self.assertEqual(len(review["choices"]),3)
        self.assertEqual(max(review["choices"],key=lambda r:r["score"])["name"],review["selected"])
        self.assertEqual(plan["spans"],[[0,240]])

    def test_checkpoints_include_every_cut(self):
        import quality
        p=dict(spans=[[0,25],[29,50]],frames=46,frame_cuts=[[11,12]],captions=[])
        render_clock.configure(p,{},120,720,False)
        self.assertTrue({43,44,95,96}.issubset(quality.checkpoints(p)))

    def test_non_integer_and_high_fps(self):
        for rate in ["24000/1001","30000/1001","60000/1001","120"]:
            for a in range(10,40):
                p=dict(spans=[[0,a],[a+5,a+22],[a+28,a+65]],frames=a+54)
                render_clock.configure(p,{"avg_frame_rate":rate},"source",720,False)
                rows=list(render_clock.schedule(p))
                render_clock.audit_schedule(p,rows)
                self.assertEqual(len(rows),p["render_frames"])

    def test_pacing_avoids_gesture_and_labels_ties(self):
        import decisions
        profile=dict(shot=2,caption_y=.6,words=4,transition="whip")
        audio=np.full((240,1600),500,np.int16)
        obs=[{"t":0,"turn":True}]
        plan=decisions.choose_rhythm([],[[0,240]],profile,obs,[],False,audio)
        self.assertEqual(plan["rhythm_review"]["selected"],"Spacious")
        short=decisions.choose_rhythm([],[[0,30]],profile,obs,[],False,audio)
        self.assertEqual(short["rhythm_review"]["choices"][1]["same_as"],"Reference")
