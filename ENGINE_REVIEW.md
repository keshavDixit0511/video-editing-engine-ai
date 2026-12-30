# Reels Studio engineering review

## 2.3 RC release checks

Run `python -m unittest discover`, `python studio.py --check` and `python verify_exports.py` in the configured Windows environment. The last command creates disposable clips. It checks single-frame captions, excluded source colors at eight output rates, recovery after a deliberate interruption and the 56-case export matrix.

The RC2 failure fixture is green except for red frames 15–21 and 38–42 at 30 fps. Previously, red survived at zero-based frame 24 of a 24 fps export. The renderer now filters rejected source timestamps before resampling, bounds the decoder index per retained shot, verifies the schedule separately and compares decoded samples around cuts. The synthetic color check supplies an independent source reference. Ordinary exports cannot establish editorial intent or guarantee every source timestamp in a damaged file.

Draft settings now use the same preparation function in Studio and direct plan rendering. Rebuild-only changes stop batch export with an explanation. Split audio inherits its original outer fades. Preview keys include project identity. Portable recovery permits missing assets while still rejecting changed existing files. Cache storage and recovery files contain private material.

The practice reel used 600 frames at 1080 × 1920 and 120 fps with two references. Fast Anything session `mya6jpiz-f7b9e10d53` profiled the saved-plan render in 17.32 seconds. A single measurement does not establish a speedup. Recoverable software exports now use one encoding thread because repeated multithreaded runs produced small differences even with identical raw frame hashes. This can slow longer CPU exports. NVENC and previews keep their existing encoder settings.

Before a stable release, test fresh Windows installation, other GPU drivers, real long phone recordings, multi-speaker scenes, noisy microphones and projects with third-party assets. Verify the live update path only after publishing.

## 2.2 RC local verification

Run the commands in the 2.1 section. The regression suite includes `test_rc.py` for frame conversion, manual edges, speech boundaries, project state, portable media integrity, template behavior, variants and decoded pixel checks.

The local changes cover eight areas.

1. Coordinate caption timing, output frames, subtitle export and coverage checks.
2. Guard short edge words and flag potentially destructive speech cuts.
3. Measure movement by reference section and compare distinct edit decisions.
4. Add graphic and typography choices and control how templates combine.
5. Adjust local audio cleanup and sound effects using signal measurements.
6. Cache preview indexes and verified earlier render segments.
7. Save draft history and package or relink project media.
8. Compare decoded output samples with the intended composite.

Before a public release, review long recordings, low-light footage, overlapping speech and custom assets. Test installation on a clean Windows machine. A successful offline update simulation covers file replacement and rollback only.

## 2.1 release candidate

Run `python -m unittest discover`, `python studio.py --check` and `python verify_exports.py` with the configured Python environment. The export script uses temporary files. It checks pixels in a decoded 1080p, 120 fps MP4 and verifies that single-frame captions appear only at zero-based frames 31, 60 and 90. It then renders 56 short synthetic cases. Most are previews. The matrix includes seven full-size outputs and checks subtitle content separately from compositor coverage.

The six regression cases in `test_release21.py` cover caption boundaries, FPS changes, source cuts, quiet speech, template replacement and missing caption coverage. Additional cases cover mains hum, audio extensions, section timing, caption margins, low-memory thread limits and fractional cuts.

The multitrack stress fixture uses a repeated practice recording. A 59.73-second 1080p export produced 1,792 decoded frames with no reported audio duration offset. This checks stream timing, not speech alignment or artistic quality. The renderer reported 935 MiB peak sampled process memory and 350 MiB minimum free system memory during this run. Avoid concurrent large exports on a low-memory machine.

Before a stable release, review consented recordings in English, Hindi and mixed speech. Check whispered openings, negations, frequent gestures, low light, variable frame rates, multitake dialogue and captions on the destination app. Verify the complete online setup on a clean Windows machine in addition to the offline payload, upgrade and rollback tests.

## Scope

The audit followed the Windows launchers and desktop editor through media selection, speech and camera analysis, reference scoring, timeline construction, audio mixing, portrait rendering, export checks and template reuse. It also covered the separate Hyperframes narration workflow, local model setup, dependencies, guides and tests. The desktop studio, narration commands and standalone subtitles share one local speech backend. Edge TTS remains optional for generated voices.

## Laptop performance checks

### Reels Studio 2.2 renderer

For the local comparison against release b89685a, a saved two-reference Auto Mix plan produced a five-second, 600-frame portrait MP4 at 1080 × 1920 and 120 fps. The test used cached analysis and NVENC, including export checks. The timer excluded loading the Python modules and the independent stream comparison.

| Three alternating runs per version | 2.2 RC | Revised |
|---|---:|---:|
| Median elapsed time | 15.676 s | 14.969 s |
| Observed range | 13.552–15.763 s | 13.532–15.115 s |
| Largest sampled process tree | 701 MiB | 704 MiB |

The median was 4.5% lower. The ranges overlap, so the size of any gain on another recording is uncertain. All six exports and two additional GPU-test exports matched byte for byte for the MP4, subtitle file, cover and review sheet. The independently decoded video and audio stream hashes also matched.

Fast Anything 4.0.1 identified grading and foreground titles as major costs. A bounding-box blend experiment failed to show an improvement and was discarded. Studio now checks all 256 possible input values per channel before replacing a lookup table with an exact constant adjustment. It skips redundant blends and keeps the original processing for mixed masks. Title masks use the upper half only when the complete title and interpolation margin fit. Crop buffers alternate while the previous output is being encoded. Each caption stream retains at most one prepared tile, with a 400,000-pixel limit on cached output.

A separate Fast Anything grading benchmark exercised four cases with 45 frames each, including neutral, uniform-shift, empty skin mask and mixed skin mask. Five runs were inconclusive. With nine runs per version the median fell from 1.225 to 1.076 seconds, with a 95% speedup interval of 1.10–1.18×. Session `mya5x7sc-688423892a` selected trial `a1` with exact output hashes. This measures the grading benchmark only.

**Test GPU** includes transfers in its timings. In the completed RTX 3050 comparison, the CPU won crop (0.95 vs 9.71 ms), grade (1.99 vs 4.70 ms) and blend (0.84 vs 5.73 ms). The encoder still used NVENC. See `checks.gpu_status` and `checks.gpu_comparison` in the edit report for per-run results. Low memory can skip the test. Use `python -m unittest test_rc.RenderParity` to check the optimized paths without any model downloads.

### Earlier renderer benchmark

On the RTX 3050 laptop, a saved Auto Mix plan rendered a 4.23-second practice reel with 508 frames at 1080 × 1920 and 120 fps. The 50 fps stock footage includes held frames, captions, a masked headline, a transition and grading. NVENC used the same preset and quality settings throughout. Fast Anything 4.0.1 measured three runs per version with cached analysis and Python profiling enabled. The timing includes local output checks. It excludes first-time speech transcription and reference analysis.

| Measurement | Before | After |
|---|---:|---:|
| Median elapsed time | 27.28 s | 18.46 s |
| Observed range | 26.81–27.56 s | 16.63–19.06 s |
| Median CPU time across processes | 56.39 s | 50.84 s |
| Median peak committed memory across processes | 1,303 MiB | 1,329 MiB |

The baseline and revised MP4, SRT, cover and contact sheet were byte-identical. Equivalent file and quality checks also passed for a 30 fps preview, a 720p CPU export with frame cuts, a B-roll insert and transitions, and a native 120 fps CPU preview with one removed frame. Three references gave identical measurements in a separate single comparison (4.85 s before and 3.33 s after). The profiler could not attribute GPU time or VRAM across child processes. Results depend on footage, heat, power mode, available memory and background load.

The renderer reads one frame ahead, overlaps writing the previous frame, skips long discarded ranges in the FFmpeg pipe and alternates two color buffers. Title compositing reuses unchanged shapes and masks. Reference analysis shares one video decode between style sampling and scene detection. A single output decode checks the complete export and builds the review sheet. The frame viewer retains at most 16 display-sized images. No profiler or new model is required at runtime.

## Portrait editing update

Saved automatic decisions remain in 30 ticks per second for compatibility. The renderer independently schedules source and output frames at a rational rate, rounds cumulative edit boundaries and trims the mixed waveform at sample precision for frame edits. At 120 fps one frame is 400 audio samples at 48 kHz. The SRT retains the phrase text when a cut spans part of a phrase.

Caption highlights are rendered into transparent tiles using local libass font shaping. The compositor measures their actual pixel bounds, checks the current portrait frame, protects faces tracked with MediaPipe and sparse optical flow and treats hand positions as soft constraints. When needed, one additional pass tries to keep a moving caption in a single safe area. The report records fallback frames, positions, suppressed text and layout retries. A detector miss or an incorrect detection can still change placement. Fixed protected areas apply to foreground text and callouts.

The content chooser uses speech keywords and editing rules. It can miss the subject or suggest an unsuitable profile. Style favorites store motion and grade choices. Reference measurements include text position changes. The optional interpolation filter runs before compositing. Higher output resolutions use a scaled 1080-wide composition. The 540-wide proxy is for review.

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
