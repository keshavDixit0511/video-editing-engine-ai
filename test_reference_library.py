import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import reference_library as lib
from reference_style import combine


def ref(name,shot=2,own=False,captions=9):
    profile=dict(reference=name,seconds=12,shot=shot,cuts=[2,5],motion=4,accent=[255,110,64],
                 text_height=.044,density=3,caption_y=.68,caption_samples=captions,zoom=.02,slide=.02,
                 light=120,contrast=55,onset_rate=1,cut_on_sound=.5,bgr=[115,120,130])
    return (profile,combine([profile]),own)


def mix(items):
    return lib.select(items,[dict(word="word")]*28,10,[dict(light=120,contrast=55,face_bottom=.45,hands=[])])


class ReferenceTests(unittest.TestCase):
    def test_mix(self):
        plan=mix([ref("quick",2),ref("captions",3),ref("saved",2,True),ref("second",2,True)])
        labels={x["reference"] for x in plan["sources"].values()}
        self.assertGreaterEqual(len(labels),2)
        self.assertLessEqual(len(labels & {"saved","second"}),1)
        self.assertEqual(set(plan["sources"]),set(lib.ROLES))

    def test_duplicate_and_take_ignored(self):
        with tempfile.TemporaryDirectory() as t:
            folder=Path(t)
            paths=[folder/name for name in ("take.mp4","one.mp4","copy.mp4")]
            for p,b in zip(paths,(b"raw",b"style",b"style")):
                p.write_bytes(b)
            with patch("reference_style.sample",return_value=ref("one")[0]) as read:
                with self.assertRaises(SystemExit):
                    lib.candidates(paths,paths[0],folder/"cache")
                read.assert_called_once()

    def test_save_only_finals(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t)
            video=root/"result.mp4"
            video.write_bytes(b"final")
            path=root/"result.edit.json"
            report=dict(style=mix([ref("A"),ref("B")]),original_transcript="private",
                        timeline=dict(events=[dict(kind="wipe",frame=30)],captions=[],frames=180),
                        checks=dict(video=[1080,1920],full_decode=True))
            path.write_text(json.dumps(report))
            args=SimpleNamespace(task="edit",preview=True,plan_only=False)
            self.assertIsNone(lib.save_final(args,video,path,root))
            args.preview=False
            args.plan_only=True
            self.assertIsNone(lib.save_final(args,video,path,root))
            args.plan_only=False
            output=lib.save_final(args,video,path,root)
            self.assertEqual(output.read_bytes(),video.read_bytes())
            raw=output.with_suffix(".style.json").read_text()
            self.assertNotIn("private",raw)
            self.assertEqual(json.loads(raw)["style"]["transition"],"wipe")
            self.assertEqual(lib.save_final(args,video,path,root),output)
            report["checks"].update(review_digest=lib.digest(video),review_required=True)
            path.write_text(json.dumps(report))
            self.assertIsNone(lib.save_final(args,video,path,root))
            self.assertEqual(lib.archive(video,path,root/lib.SAVED,approved=True),output)
            video.write_bytes(b"changed")
            self.assertIsNone(lib.archive(video,path,root/lib.SAVED,approved=True))
            report["checks"].clear()
            report["checks"].update(video=[1080,1920],full_decode=True)
            path.write_text(json.dumps(report))
            self.assertNotEqual(lib.save_final(args,video,path,root),output)
            self.assertEqual(output.read_bytes(),b"final")
