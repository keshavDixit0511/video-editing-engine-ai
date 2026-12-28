"""Check bounded frame processing, cache invalidation and pixel equivalence."""
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import cv2
import numpy as np

import director_fx
import engine
from frame_review import FrameCache
from short_visuals import decode_indices, prefetched


class FrameTransferTests(unittest.TestCase):
    def test_discarded_ranges_and_repeats_use_the_same_source(self):
        indices,expr=decode_indices([(n,) for n in (0,1,2,6,18,19,20,46)],2)
        self.assertEqual(indices,[0,0,1,3,4,4,5,6])
        self.assertEqual(expr,",select='not(between(n,4,8)+between(n,11,22))'")
        samples=bytes(n for i in (0,1,2,3,9,10,23) for n in (i,)*3)
        with ThreadPoolExecutor(1) as pool:
            actual=[int(x[0,0,0]) for x in prefetched(BytesIO(samples),indices,1,1,pool)]
        self.assertEqual(actual,[0,0,1,3,9,9,10,23])

    def test_initial_cut_and_many_ranges(self):
        self.assertEqual(decode_indices([(12,),(13,)],1),([0,1],",select='not(between(n,0,11))'"))
        original=list(range(0,1500,10))
        self.assertEqual(decode_indices([(n,) for n in original],1),(original,""))

    def test_partial_frame_fails(self):
        with ThreadPoolExecutor(1) as pool, self.assertRaisesRegex(SystemExit,"Video ends"):
            list(prefetched(BytesIO(b"12345"),[0,1],1,1,pool))

    def test_grade_is_exact_and_previous_frame_is_immutable_during_next_write(self):
        plan=dict(cutaways=[],grade=dict(contrast=1.032,offset=[-4.,3.,1.5]))
        with TemporaryDirectory() as d, patch.object(director_fx,"ROOT",Path(d)):
            fx=director_fx.Effects(plan,Path(d),dict(accent=[12,90,32]),[])
        rng=np.random.default_rng(34)
        previous=None
        for i in range(3):
            src=rng.integers(0,256,(1920,1080,3),np.uint8)
            expected=cv2.LUT(src,fx.table)
            small=cv2.resize(src,(135,240))
            skin=cv2.inRange(cv2.cvtColor(small,cv2.COLOR_BGR2YCrCb),(0,131,77),(255,177,133))
            cv2.copyTo(cv2.addWeighted(src,.60,expected,.40,0),
                       cv2.resize(skin,(1080,1920),interpolation=cv2.INTER_NEAREST),expected)
            got=fx.apply(src,i,i,None)
            self.assertTrue(np.array_equal(got,expected))
            if previous is not None:
                self.assertTrue(np.array_equal(*previous))
            previous=(got,expected)


class ReviewTests(unittest.TestCase):
    def test_stepping_back_does_not_reseek_or_persist_overlays(self):
        class Capture:
            index=reads=seeks=0
            def set(self,prop,n):
                self.seeks+=1
                self.index=n
                return True
            def read(self):
                self.reads+=1
                self.index+=1
                return True,np.full((16,9,3),self.index-1,np.uint8)

        cap=Capture()
        cache=FrameCache(cap,16)
        for i in (0,1,0,1,2,1,3):
            image=cache.read(i)
            self.assertEqual(int(image[0,0,0]),i)
            image[:]=99
        self.assertEqual((cap.reads,cap.seeks),(4,0))
        for i in range(6,35):
            cache.read(i)
        self.assertEqual(len(cache.frames),16)
        self.assertEqual(int(cache.read(1)[0,0,0]),1)
        self.assertEqual(cap.seeks,2)

    def test_subtitle_cache_tracks_source_and_language(self):
        with TemporaryDirectory() as d, patch("local_analysis.ROOT",Path(d)):
            media=Path(d)/"sample.wav"
            media.write_bytes(b"one")
            def worker(command,**kwargs):
                Path(command[-1]).write_text('{"segments":[{"words":[{"word":" Hello","start":0,"end":1}]}]}',"utf8")
            with patch("local_analysis.subprocess.run",side_effect=worker) as run:
                engine.subtitles(media,"en",Path(d))
                engine.subtitles(media,"en",Path(d))
                self.assertEqual(run.call_count,1)
                engine.subtitles(media,"hi",Path(d))
                media.write_bytes(b"two changed")
                engine.subtitles(media,"hi",Path(d))
                self.assertEqual(run.call_count,3)
