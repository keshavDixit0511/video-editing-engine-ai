"""Offline regression checks for cut selection and subtitle timing."""
import unittest

import numpy as np
from short_timeline import STEP, plan, phrases


class TestEdits(unittest.TestCase):
    def setUp(self):
        self.audio = np.full((150,STEP),3000,np.int16)
        self.audio[30:60] = 0
        self.words = [dict(word=" "+word, start=t, end=t+.25, probability=.98)
                      for word,t in zip("let me show let me show you".split(),(0,.33,.66,2,2.33,2.66,3))]
        self.transcript = {"segments":[{"words":self.words}]}

    def test_exact_restart(self):
        spans,words,changes,review = plan(self.audio,self.transcript,60)
        self.assertEqual([w["word"].strip() for w in words],["let","me","show","you"])
        self.assertTrue(any("exact restart" in c[2] for c in changes))
        self.assertTrue(review)

    def test_keep_repetitions_and_split_at_cut(self):
        spans,words,changes,_ = plan(self.audio,self.transcript,60,keep_repeats=True)
        self.assertEqual(len(words),7)
        self.assertEqual(len(spans),2)
        self.assertEqual(len(phrases(words,5)[0]),3)
        self.assertEqual(sum(b-a for a,b in spans),130)

    def test_manual_and_max_duration(self):
        spans,words,changes,_ = plan(self.audio,self.transcript,2,[(0,.32)],True)
        total = sum(b-a for a,b in spans)
        self.assertLessEqual(total,60)
        self.assertTrue(all(0<=w["start"]<w["end"]<=total for w in words))
        self.assertTrue(all(a>=9 for a,b in spans))

    def test_uncertain_retakes(self):
        self.words[2]["probability"] = .1
        _,words,_,review = plan(self.audio,self.transcript,60)
        self.assertEqual(len(words),7)
        self.assertTrue(review)

    def test_silent_input(self):
        with self.assertRaises(SystemExit):
            plan(self.audio*0,self.transcript,60)


if __name__=="__main__":
    unittest.main()
