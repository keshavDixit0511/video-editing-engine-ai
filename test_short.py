"""Offline regression checks for cut selection and subtitle timing."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np

import engine
import local_analysis
import short_type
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

    def test_clipped_negative_samples_are_detected(self):
        self.audio[4] = -32768
        _, _, _, review = plan(self.audio, self.transcript, 60)
        self.assertIn([0, "audio may be clipped"], review)

    def test_silent_input(self):
        with self.assertRaises(SystemExit):
            plan(self.audio*0,self.transcript,60)


class SpeechTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.work = Path(folder.name)

    def test_cached_model_and_word_timing(self):
        backend = Mock()
        backend.download_model.return_value = str(self.work)
        (self.work / "tokenizer.json").touch()
        word = SimpleNamespace(start=.2, end=.6, word=" Hello", probability=.99)
        segment = SimpleNamespace(start=.2, end=.6, text=word.word, words=[word])
        model = backend.WhisperModel.return_value
        model.transcribe.return_value = (iter([segment]), SimpleNamespace(language="en"))
        with patch.dict("sys.modules", faster_whisper=backend):
            transcript = local_analysis.transcribe("take.wav", language="auto", hint="Hello")
        backend.download_model.assert_called_once_with("small", local_files_only=True)
        self.assertEqual(backend.WhisperModel.call_args.kwargs["compute_type"], "int8")
        self.assertIsNone(model.transcribe.call_args.kwargs["language"])
        self.assertEqual(model.transcribe.call_args.kwargs["initial_prompt"], "Hello")
        self.assertTrue(model.transcribe.call_args.kwargs["word_timestamps"])
        self.assertEqual(transcript["segments"][0]["words"], [vars(word)])

    def test_missing_tokenizer_stops_offline(self):
        backend = Mock()
        backend.download_model.return_value = str(self.work)
        with patch.dict("sys.modules", faster_whisper=backend):
            with self.assertRaisesRegex(SystemExit, "doctor --download-speech"):
                local_analysis.speech_model()
            backend.WhisperModel.assert_not_called()
            (self.work / "tokenizer.json").touch()
            local_analysis.speech_model(download=True)
            backend.download_model.assert_called_with("small", local_files_only=False)

    def test_narration_does_not_reuse_other_audio(self):
        stale = self.work/"speech.json"
        stale.write_text('{"text":"wrong"}')
        with patch("local_analysis.subprocess.run", side_effect=lambda *a, **k: stale.write_text('{"text":"new"}')):
            result = local_analysis.transcribe("new.wav", self.work, "hi")
        self.assertEqual(result["text"], "new")

    def test_captions_keep_word_times_and_script_spelling(self):
        words = [dict(word=" one", start=.125, end=.4), dict(word=" drill", start=1.2, end=1.9)]
        data = {"segments":[{"words":words}]}
        with patch("engine.transcribe", return_value=data):
            result = engine.subtitles("test.wav", "en", self.work).read_text("utf8")
        self.assertEqual(result, "1\n00:00:00,125 --> 00:00:00,400\none\n\n2\n00:00:01,200 --> 00:00:01,900\ndrill\n\n")
        self.assertEqual(engine.cues(data, "One reel", 2)[-1], [1.2, 1.9, "reel"])
        self.assertIn("01:00:00,000 --> 01:00:01,001", short_type.srt_cue(1, 3599.9999, 3601.001, "hi"))

    def test_silent_transcript_does_not_export_empty_file(self):
        with patch("engine.transcribe", return_value={"segments":[]}), self.assertRaisesRegex(SystemExit,"No speech"):
            engine.subtitles("silent.wav", None, self.work)
        self.assertFalse((self.work/"transcript.srt").exists())


if __name__=="__main__":
    unittest.main()
