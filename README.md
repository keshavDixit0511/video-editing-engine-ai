# Reels Studio

## Start with the desktop editor

Double-click **Open Studio.cmd**. Choose your recording with **Take** or leave it blank for the newest take. Put at least two different reference videos in **style reference** and leave **Styles** blank. Studio chooses the mix automatically for each take.

### Automatic reference mix

**Build plan** scores the reference library against the edited speech rate, framing, hand positions, lighting and contrast. Studio assigns two to five distinct sources across pacing, captions, motion, color and sound. Extra sources are used when their measured fit warrants a change. The first rows in Edit Review show which clips guided each decision. Match scores are estimates of stylistic fit, not ratings of video quality.

To restrict the pool, click **Styles** and Ctrl-select at least two files. Choosing just one adds it to the library candidates for that run. The raw take and byte-identical copies are excluded. Previously analyzed clips are cached locally. Your first run with many references may take longer.

**Export 1080p** keeps a separate MP4 and compact .style.json file in **style reference / Studio edits** after the export checks pass. The next automatic mix considers these alongside your original references. It can use up to one previous edit when at least two original references are available. Plans and previews do not enter the library. Keep each pair together. This uses additional disk space, roughly the size of one extra MP4 per export.

The style template contains settings for new footage. Your words, cut list and original recording stay out of the template. To reuse the settings directly, use `--style "style reference\Studio edits\render.style.json"` with the actual saved filename. **Load edit** instead opens a specific finished project with its original footage. **Save favorite** remains optional.

1. **Build plan** shows the proposed edits. “Raw” timestamps are in the original take. Captions and transitions use the edited video clock. Check the candidate openings and any uncertain words. For a long recording, turn on **Find opening** before building.
2. Double-click a caption to correct it or a transition to change its effect. Enter unwanted source ranges like `3-4.5, 13-15` in Remove and click **Build plan** again. Rebuilding replaces unsaved hand edits, so make the cuts first.
3. **Preview** renders a 540 × 960 draft and six sample frames. **Play video** opens the draft in your normal player. Check names, Hinglish, lip sync, title edges and the insert choices. **Export 1080p** renders the same timeline at full size. Use **Load edit** to reopen an exported .edit.json plan.
4. **Save favorite** stores preferred timing, font, color and motion settings on this PC. Choose **learned** in Pace on a future edit to combine the last 12 favorites with extra weight on recent ones. Other pace options follow the current references.

| Studio folder | What goes there |
| --- | --- |
| raw videos | Your camera recording with sound |
| style reference | Two or more different local reference videos |
| style reference / Studio edits | Finished reels and their reusable style templates |
| B-roll | Optional clips, photos and screenshots you can use. Descriptive filenames help matching |
| Music | Optional instrumental tracks you can use. Choose Music to force one file |
| Sound effects | Optional short effect. With Sound effects enabled, the first file alphabetically replaces the generated sweep |
| Brand assets | Optional transparent logo.png |
| export | MP4, SRT, review contact sheet and local edit report |

Only share the MP4 or your intended subtitles. The edit JSON includes local paths, source dialogue, confidence flags, timing and settings. Local analysis stays in `.cache/analysis`. Dashboard review files and favorites are in `.studio`. References are analyzed for visual and sound cues. Their music and video are never copied into the final cut.

### How the editor decides

The planner scores candidate openings from spoken phrases, confidence, questions, numbers and face visibility. Find opening keeps dialogue in order. It examines up to five minutes from the selected start for a normal 60-second short. For longer recordings, set Start to the relevant part. It can trim isolated, high-confidence filler sounds and exact repeated takes. Similar phrases and possible corrections are flagged for a person to judge. It cannot verify facts or reliably fix missing or mispronounced speech.

The style analyzer samples color, contrast, text-like regions and camera motion at 5 fps, checks scene changes at source frame spacing and measures sound accents in the first 45 seconds of each reference. Fonts are estimates from local options. Use a saved report with `--style` to reuse a look without the reference file. The scene, motion, hand, mask, audio and wording checks are estimates. Check detailed effects, quick gestures and mixed languages before publishing.

Local CLIP scores your B-roll against caption context. Filenames matching key words take priority. An insert can play at a varying speed, while talking-head speech stays at its original speed. Wide images use perspective insets. Titles use a person mask. The editor uses visible hands to position captions and gesture marks and can draw percentage rings. It applies restrained exposure, contrast and tint corrections with partial skin protection.

Voice processing uses gentle noise reduction, filtering, a gate for quiet room tails and loudness normalization. Severe echo and clipped speech can still require a new recording. Auto music compares onset rates for up to 16 tracks, shifts musical accents toward cuts and reduces music volume while you talk. Without a local track, the voice plays alone. Sound effects are optional.

### Performance and review

The speech, face and CLIP passes run one at a time. The editor caches analysis by file path, size, modification time and settings. It tries the laptop's NVIDIA encoder and uses CPU encoding if the probe fails. Use `--cpu` to force it. The model checks and final decode run locally. Timing checks compare track lengths and frame count. Black frames, long stills, audio peaks, tracking failures and suppressed titles are recorded for review. A passing check does not prove lip sync or sentence accuracy.

```powershell
.\engine.cmd edit --plan-only --best --tight --name first
.\engine.cmd edit --plan export\first.edit.json --preview --name draft
.\engine.cmd edit --plan export\draft.edit.json --name final
.\engine.cmd edit --style export\final.edit.json --hint "Reels Studio, Hyperframes" --sfx
.\engine.cmd edit --pace quiet --no-grade --no-clean --music off --no-broll --cpu
.\.venv\Scripts\python.exe -m unittest -v test_short test_studio
```

A plan stores the exact cut list, narration settings and media paths. Rebuild after changing source media or raw cuts. For captions or transitions open the plan in Studio. For template changes edit a copy of the JSON. Use only trusted local plans.

## Edit your on-camera recording

1. Put one recording with your voice in **raw videos**. The newest video by modification time is selected.
2. Put at least two different videos in **style reference**. Studio selects the combination automatically.
3. Double-click **Edit Short.cmd**. Keep the window open until processing finishes.
4. Check **export** for the numbered MP4, subtitle file and edit report. The MP4 has visible captions. Review it before uploading. Originals remain untouched.

Record one person, preferably in vertical orientation. Leave some space above your hair for the title. To redo a line, pause for a second and start the sentence again. The editor cuts long quiet pauses and can remove the first of two adjacent, confidently recognized identical phrases of three or more words. It flags some uncertain words and possible retakes in the report. It cannot judge the accuracy of your claims or reliably recognize every spoken mistake.

The editor samples up to 45 seconds per reference for pace, motion, likely text height and placement, and accent color. It estimates the style, with defaults for missing cues. It uses your own pictures and audio, tracks one face, places occasional animated words behind the speaker where space permits, highlights spoken words, levels voice volume and adds push or whip transitions. It does not import music, branding, graphics, or footage from references. There is no automatic publishing.

This mode uses Faster Whisper small with 8-bit CPU inference and a local Whisper base fallback. Full exports are 1080 × 1920, 30 fps, H.264/AAC. By default it starts at the beginning and aims for a sentence break within 60 edited seconds. Without Find opening it analyzes up to twice the requested duration plus 15 seconds, starting at the selected offset.

### Fine-tune an edit from PowerShell

```powershell
.\engine.cmd edit
.\engine.cmd edit "raw videos\take.mov" --ref "style reference\first.mp4" --ref "style reference\second.mp4" --seconds 45 --language hi
.\engine.cmd edit --start 20 --seconds 35 --remove 26.2-29.4 --fix "drill=reel" --name revised
.\engine.cmd edit --keep-retakes --no-titles
```

Use original recording seconds for `--start` and `--remove`. Repeat `--remove` for more cuts. The .edit.json report lists source timestamps for removals and review flags. Use `--fix` to replace an exact misheard word in all captions including titles. It leaves your speech unchanged. Re-render to change burned-in text. Use `--keep-retakes` if deliberate repetition matters. If hair edges, fast gestures or a very tight crop cause masking issues, use `--no-titles`. For a specific visual effect, share the reference timestamp in chat.

## Other engine commands

Open PowerShell in `C:\reels studio`. The launcher selects this folder's Python environment and Hyperframes installation automatically.

```powershell
.\engine.cmd doctor
.\engine.cmd demo
.\engine.cmd reel --audio "raw videos\my voice.m4a" --name my-take
.\engine.cmd reel --text "A new story starts today." --name story
.\engine.cmd reel --file script.txt --voice hi-IN-SwaraNeural --name hindi
.\engine.cmd voice --text "Welcome to the studio." --name intro
.\engine.cmd transcribe "raw videos\clip.mp4" --language en
```

Replace the example paths with your own. Save scripts in UTF-8. Files go in `export`. A repeated name gets a numeric suffix.

## Use your own voice

Record the full narration in a quiet room, as if you were talking to one friend. Leave the natural pauses in. Save the take in `raw videos` and run the `--audio` command above with its actual filename. M4A, WAV, MP3 and the first audio track of a video work. The template supplies the visuals.

This path runs locally and skips Edge TTS. It keeps your performance and leaves the original file untouched. For quiet or uneven audio, add `--level` to normalize loudness. Add `--language hi` or `--language en` to guide Whisper if automatic detection misses the language. Check captions for names and mixed-language phrases.

To speak a different script, record a new take or supply an audio file generated separately with a voice-cloning service. The engine itself does not train a voice model.

## Commands

- **reel** creates a 1080 × 1920, 30 fps MP4 with animated captions, a standalone MP3 and an editable SRT. The video already includes visible captions. Editing the SRT only changes the separate subtitle file. Review wording and timing before posting.
- **voice** creates an MP3 only. When you use text or a script file, voice and reel send the script to Microsoft's online Edge TTS service. The default voice is `en-IN-NeerjaNeural`. Run `.\.venv\Scripts\edge-tts.exe --list-voices` for other options.
- **transcribe** uses the local multilingual Whisper base model on CPU. It accepts videos and audio files. Omit `--language` for automatic detection. For generated narration, the engine takes the language from the voice unless you override it.
- **doctor** checks the local renderer, tools and model. **demo** also tests live speech synthesis and a complete render.

## Customize

Edit `reel.html` to change the typography, animated waveform or Reels Studio branding. The launcher fills the template in a temporary project. Hyperframes renders the frames using one worker to limit memory use. FFmpeg combines them with the narration. Use `npm.cmd run hf -- --help` for standalone Hyperframes commands. Hyperframes' optional whisper.cpp and Kokoro integrations are separate from this launcher's Python Whisper and Edge TTS.

## Rebuild on Windows

The tested machine has Node 24, Python 3.11, uv, FFmpeg and FFprobe on PATH. Keep the project in a writable directory.

```powershell
npm.cmd ci
npm.cmd run hf -- browser ensure
uv venv --python 3.11 .venv
uv pip install --python .venv\Scripts\python.exe -r requirements.txt
.\.venv\Scripts\python.exe vision_setup.py
.\.venv\Scripts\python.exe -c "from faster_whisper import WhisperModel; WhisperModel('small',device='cpu',compute_type='int8')"
.\.venv\Scripts\python.exe -c "import whisper; whisper.load_model('base', device='cpu', download_root='.cache/whisper')"
.\engine.cmd doctor
```

The model lives in `.cache\whisper`. The browser lives in the user's Hyperframes cache. Keep both caches for offline transcription and local rendering.
# video-editing-engine-ai
