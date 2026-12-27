# Reels Studio engineering review

## Scope

The audit followed the Windows launchers and desktop editor through media selection, speech and camera analysis, reference scoring, timeline construction, audio mixing, portrait rendering, export checks and template reuse. It also covered the separate Hyperframes narration workflow, local model setup, dependencies, guides and tests. The desktop studio, narration commands and standalone subtitles share one local speech backend. Edge TTS remains optional for generated voices.

## Speech and cleanup checks

- Reels Studio uses the multilingual Faster Whisper small model in CPU INT8 mode for Auto Mix, standalone subtitles and narration timing. Run `.\engine.cmd doctor` offline to check the local model. Setup can download it with `.\engine.cmd doctor --download-speech`.
- On the same 6.28-second English practice clip, median standalone subtitle time including process startup fell from 18.20 seconds to 6.89 seconds. Each command ran three times with four CPU threads and models already on disk. The old command used Whisper base and the new command used Faster Whisper small. This compares the two configurations on one laptop. Auto Mix already used Faster Whisper, so the timing does not predict full export speed.
- The project environment went from 67 Python packages to 51. Its file sizes totaled about 580 MiB after cleanup, down from 1,295 MiB. Those are logical sizes. Package caches and hard links affect actual disk use.
- The engine reads a saved plan once, verifies the source before analysis and uses its chosen titles. It checks local vision files when needed, skips foreground segmentation when there are no visible titles and passes contiguous frames to FFmpeg without a second byte buffer. The installer includes the illustrated guide once.
- A fresh Python environment built offline from the project package cache passed both a 1080 × 1920 NVIDIA Auto Mix export and a 540 × 960 software preview with titles disabled. Both outputs decoded fully with 127 frames and 0 ms of measured audio duration difference. The first word was flagged for review.

## What changed

| Finding | Implementation | How to check |
| --- | --- | --- |
| One typography treatment served every subject. | Auto chooses from three looks using saved style, shot rhythm and speech rate. A manual choice can change an existing plan without recutting the audio. | Compare looks with one saved timeline. Inspect the explanation under Why these? |
| Clock-driven zoom and flashes competed with gestures. | Camera scale now follows planned pushes with eased endpoints and holds. Whips use recorded pixels at the edges. A cutaway can suppress a competing transition and sound. | Check the moments before and after a join. Try the match and push options. |
| Captions moved with brief hand gestures and shrank with character count. | Placement considers the phrase window and prior lane. Font measurements select a fixed break for all highlights. Multi-word corrections use estimated highlights inside their original cue. | Compare captions with the SRT and review fast lines, especially mixed scripts. |
| Titles could change shape or collide with inserts. | The person mask resets at joins, title proportions stay fixed, mask visibility has a threshold for hiding unreadable text, and inserts take priority. A speaker introduction needs a clear reading window. | Double-click a Headline, then place and remove an overlapping insert. |
| A single frame represented an entire clip and the renderer started from its beginning. | CLIP compares up to three moments, stores the best source frame and seeks near it. Photos use an image decoder. Manual inserts support whole-image framing or center crop. | Inspect match_frame and placement in an edit report. Check the graphic in the preview. |
| Keeping one better take disabled detection of later restarts. | Protection now applies only to the affected repeat. Similar phrases are still flagged for human judgment. | Run the multiple-retake regression test. |
| Output review lacked a full-size cover and integrated audio measurements. | Cover scoring prefers visible faces and settled text away from transitions. Reports include integrated loudness, true peak, audio length and full decode results. Music gain ramps between frames. | Open Cover and inspect checks in the report. |
| Encoder loss could interrupt a render. | A hardware pipe or encoder failure prompts one software encoding attempt using the same plan. | Force CPU with --cpu. The recovery path was also exercised with a simulated failure. |

## Verification on the development laptop

The practice take was 6.28 seconds of stock footage with separate synthetic narration. It is useful for testing the pipeline, graphics and timing. It cannot establish lip sync, the quality of a real microphone recording or the accuracy of automatic cuts on the owner's footage.

Three 127-frame exports passed full decoding at 1080 × 1920 and 30 fps. The two NVIDIA runs took 9.39 s and 8.38 s. The software run took 10.30 s. The runs used cached analysis where available and varied in effects. These timings describe this short example only. Each report recorded 0 ms of track length difference, −16.1 LUFS integrated and −2.0 dBTP. Whisper flagged the first word for review. The generated film-reel image was selected for the phrase “your next reel” in the Auto Mix example.

Additional checks covered the Tk insert dialog and save/reopen flow, a mixed Hindi and English preview with repeated video inserts, a separate temporary reference library and template reuse. Run `.\.venv\Scripts\python.exe -m unittest discover -v` for automated regression checks and `.\engine.cmd doctor` for local dependency checks.

## What still needs real footage

- Check one long take, a tight crop and a take with fast hand movement. Inspect hair edges, face framing, transitions, names and deliberate repeats before uploading.
- Speaker tracking follows one prominent face. Multiple people, major camera movement, heavy occlusion and bad lighting can need manual intervention.
- Matching uses the local asset folder. It can miss relevant material or choose an unrelated clip. A visual match score describes similarity. It cannot establish accuracy or rights to use a file.
- Correcting a caption changes the on-screen words. Wrong spoken facts, missing content and badly clipped audio may require a new recording.
- The editor does not learn a custom model from exports. It reuses saved settings and scores available references for each new take.
