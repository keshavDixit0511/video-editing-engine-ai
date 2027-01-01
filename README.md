# Reels Studio

Turn a talking-head recording into a vertical short with your own voice, timed captions, automatic cuts, graphics and optional B-roll. Export portrait MP4 at up to 120 fps, a cover and a subtitle file. You can start with **one video** and a built-in look, or supply two or more reference videos for Auto Mix.

**[Download Reels Studio Setup for Windows x64](https://github.com/keshavDixit0511/video-editing-engine-ai/raw/refs/heads/main/installer/ReelsStudioSetup.exe)** · [SHA-256 checksum](https://github.com/keshavDixit0511/video-editing-engine-ai/blob/main/installer/ReelsStudioSetup.exe.sha256)

[One-click setup](#install-on-windows) · [Automatic updates](#automatic-updates) · [Edit your first reel](#edit-your-first-reel) · [Auto Mix](#automatic-reference-mix) · [Troubleshooting](#troubleshooting) · [Manual install](#manual-install) · [Command line](#other-engine-commands)

## Reels Studio 3.2 Preview

This build runs on the existing 3.1 dependencies. There are no new models or paid services. The optional Edge TTS voiceover command still requires a connection. The editing pipeline can use your original audio offline.

### What's changed

- **Why these references?** shows candidate fit, transition sources and frame-change evidence. The scores are relative measurements, not probabilities of a successful edit. Two files with the same name have separate labels. Caption quality takes priority over variety.
- **Flowers** stays off when browsing a mixed library automatically. Select a flower clip under **Refs** to include that effect with other clips. Turning Flowers on explicitly still forces Style only.
- Double-click a transition to try **light-leak**, **film-grain** or **focus-pull**. The last effect softens the edges around the upper center. Reference-driven motion can use measured acceleration, braking and directional movement.
- Captions try to avoid hands, retain a steady safe position and darken busy or bright backgrounds. **Auto polish** holds music ducking through short pauses and reduces transition sounds during speech.
- The export report includes `checks.quality_summary` with decoded sample counts, caption contrast corrections, beat conflicts, flower visibility and review counts. Review flags require a manual check before a finished reel enters Auto Mix.
- For a saved `--plan`, rebuild to change trims, source selections, music mix settings, cleanup or pace. Studio rejects unsupported changes before export. Output width, frame rate and preview options remain available.

### Choose an editing mode

Choose **Take**, check the mode shown beneath the file selectors, then click **Build plan**.

| Your choice | What Studio uses |
| --- | --- |
| **Style only** | Select editorial, clean or impact in **Style**, choose a Content preset, or turn Flowers on. Attached references stay inactive until you reset these choices to auto. |
| **Single reference** | Keep Style, Content and Flowers on auto and choose one clip under **Refs**. Only that clip guides the style. |
| **Auto Mix** | Ctrl-select multiple clips under **Refs**. Studio scores this group for pacing, type, motion, color and sound. One clip can win several roles. A floral overlay can accompany another clip's transitions. |

With no selection Studio searches your local reference library. An empty library needs a style or a reference. Selecting a style or attaching references also disables automatic library music and B-roll. You can still select music and add your own tracks. Changing the mode requires rebuilding the plan.

1. Frame Blueprint runs automatically on winning timing, caption and motion sources. It scans up to 180 seconds per source. It approximates supported effects and can miss unfamiliar graphics.
2. For a flower portrait with speech, enable **Flower speech** (CLI `--preserve-speech`) to use the existing offline transcription tool while preserving timing. **Skip models** uses sidecar subtitles.
3. Open **Why these references?** to compare reference timestamps with the planned transitions and their timing cues. Preview before exporting. Adjust transitions in the timeline if a detected flash, large color region or uniform ending was misclassified.
4. Reuse an edit with `--style` and `--blueprint`. The edit JSON contains timing, movement and color measurements. The frame scan cache under `.cache/references` stores no source images or sound.

```powershell
.\engine.cmd edit "raw videos\take.mp4" --ref "style reference\example.mp4" --blueprint --preview
```

The mapper preserves speech cuts and maps effects to nearby edit joins, gestures, beats and phrases. It estimates lettering from shapes and uses your own words. A text window reveals incoming frames through an expanding word over a held outgoing frame. Without nearby caption text it falls back to an iris. **Skip models** uses matching SRT cues and disables person masking and gesture detection. Automatic title positioning, mask smoothing and zoom are bounded for a portrait canvas. No new models, services or dependencies are required. The preview does not guarantee a specific visual similarity.

### Floral double exposure

Choose your recording and select the flower video under **Refs**. For Auto Mix, select several clips. Leave **Flowers** set to **auto**, build a new plan, then open **Why these references?** to see the match and timing. **On** forces the treatment even without a reference. **Off** disables it. Rebuild the plan after changing this setting.

The detector checks the first 45 seconds of reference footage at five samples per second. It looks for repeated warm, petal-shaped changes over a persistent background. It can miss cool, subtle or static overlays and mistake other changing shapes for petals. Studio draws four original flower designs locally. It never imports the reference soundtrack, faces or watermarks.

Flower-only plans use the full recording up to the duration limit and respect manual cuts. They use the recording's audio at normal speed unless you select music. They skip speech-based cuts and transcription, so add a matching SRT for captions. Mixed speech edits retain their regular planning. Existing MediaPipe tracking reduces flower opacity near the eyes and softens the background. **Skip models** uses a fixed position without segmentation.

```powershell
.\engine.cmd edit "raw videos\take.mp4" --ref "style reference\flowers.mp4" --blueprint --flowers auto --fps source --preview
```

## Auto polish and editing controls

1. Select your recording and at least two distinct reference videos. Turn on **Auto polish** and build the plan. Review the **Pacing** rows to compare Reference, Spacious and Brisk. Their scores weigh beats, pauses, speech energy, gesture activity and motion density. These choices preserve the same dialogue. Scores describe the initial plan before manual or template edits.
2. Open **Why these references?** for source choices. Studio samples caption size, occupancy, movement and lighting to estimate compatibility. These measurements are approximate. Open **Library** for Newsroom, Showcase, Chapter and Versus cards. Use Chapter or Showcase under **Statistic** for an animated percentage.
3. If you will preview several edits of the same footage, try **Cache lossless preview source**. The first pass creates a local FFV1 file and can take longer. Subsequent previews can reuse decoded footage. The cache targets 512 MiB under `.work/proxies`. Low disk space or oversized entries cause a fallback. Final rendering always reads the original source.
4. **Projects and revisions** includes version comparison, storage and recent exports. A portable copy can include the logo, sound library and explicitly selected reference clips. Review all files and project metadata before sharing. Windows fonts must be available on the destination PC. Open a project with missing media and choose **Relink files**. If an existing file fails integrity checks, restore the original copy.
5. **Batch** can resume unfinished plans after a restart. Successful exports may still have editorial flags. Check the report and listen to speech before posting. Auto polish measures the combined soundtrack after mixing, limits loudness corrections and flags possible clicks. **Skip models** remains available with manual SRT captions.

The update uses existing local tools. No new models, subscriptions or API keys are needed.

### Rendering and project controls

Studio optimizes color grading, foreground masks, camera cropping and caption rendering. **Test GPU** compares CPU and GPU results including transfer time. Open the exported edit report to see `checks.gpu_status` and `checks.gpu_comparison`. [See the laptop benchmarks](ENGINE_REVIEW.md#laptop-performance-checks).

- Use **Compare 3 paces** to generate alternatives. Equivalent edits can produce fewer than three choices.
- Use **Template mode** before applying a saved layout. **Preserve** keeps manual transitions and zoom curves. **Merge** combines motion with existing keys and keeps caption positions. **Replace** resets transitions and zoom before applying the layout. Review the result before saving.
- Open **Projects and revisions** to save a version, reopen a draft, relink media or copy a portable project. Each project retains its latest draft and up to 12 earlier autosaves. Settings changes count as edits.
- Choose a new folder for **Copy portable project**. Move the whole folder and open `project.edit.json`. The copy contains the original take, selected music, timeline clips and used B-roll. Media hashes are checked on open. Keep separate copies of custom fonts and references you did not bundle. Check private footage and paths before sharing.
- For full exports of at least nine seconds with recovery enabled, a late caption or callout edit can reuse earlier completed segments. The cache in `.work/last-segments` targets 256 MiB. Timing changes and edits close to segment boundaries can force a fresh render.
- Review the exported MP4 and the edit report. Studio checks up to 192 general samples plus frames around every planned cut. Sampling can miss errors between checks. Review speech flags by listening to the original take.

### More editing controls

- **Compare 3 paces** tries quiet, balanced and energetic settings. Open a compare plan from the export folder and preview it. Existing manual timeline changes are not copied into these new plans.
- With two or more references and at least four seconds of material, open **Why these references?** to see target pacing, motion and reference choices for the opening, body and close. Longer reels include a development section. The labels describe timeline positions. They do not imply semantic understanding.
- **Caption area** offers conservative margins for Reels, Shorts and TikTok. These are estimates. Review the actual app overlay before posting. Changing FPS updates the caption duration prompt and playhead. It preserves existing cue times.
- In **Tracks**, select a video overlay with audio and choose **J / L cut**. Enter a negative duration to start its audio earlier or a positive duration to continue it after the picture. Leave enough media before or after the trim. Adjust the new audio lane to balance it against the original voice.
- **Auto polish** and clean audio work locally. Cleaning checks for sustained 50 or 60 Hz hum. Review cuts marked **Check meaning** against the original speech. Subtitle-only timing is approximate.
- The checks section records compositor coverage for captions, graphics and overlays before encoding. Review flags can include protective hiding and unintentional omissions. A full decode checks the finished file separately. Neither proves that every word is legible.
- An audio-only change can reuse the video stream of the last verified full export. The engine checks the picture settings, input file metadata and previous export hash before reuse. Keep the previous MP4 in the export folder. Picture changes invalidate whole-video reuse.

1. Load a recording and choose Auto Mix with at least two references. For editing without models, use the model-free option and put an optional UTF-8 subtitle file beside the recording with the same base name.
2. Review **Hook raw** for possible openings. Estimated speech duration and ending punctuation help compare candidates. Read through the cut before accepting a suggested opening.
3. Choose your target FPS before using **+ Text**. Duration is in export frames. Use precise preview to check single-frame inserts. A standard preview can skip them.
4. After a finished export, **Template** opens a Studio 2 style from `style reference/Studio edits`. Zoom, transitions and layout timing scale to the new edit. Choose replacement media and enter new labels. Cancel leaves slots open. Click **Template** again to continue. Empty slots are skipped. A style file omits original dialogue and media paths. The adjacent archived MP4 still contains the finished video and its audio.
5. Check the rendered review rows for audio levels, timing, possible inset collisions and changes in meaning. A warning does not restore a word you cut. Review the actual recording before publishing.

Polish applies bounded exposure matching across kept shots. Stabilization compensates for small shifts and roll. Cleaned dialogue of at least three seconds gets a loudness measurement before normalization when measurable. Music stays continuous across frame cuts. These changes use existing local dependencies.

For development checks, run `python -m unittest discover` and `python verify_exports.py` in the configured environment. The latter checks exact caption frames in a decoded 1080p MP4, then encodes 56 short synthetic cases into temporary storage. It includes full-size exports and precise previews. It does not evaluate performance on long recordings or judge translation, speech accuracy or visual quality.

## Install on Windows

**Windows 10 or 11 on an Intel or AMD 64-bit PC.** Keep your internet connection active and allow at least 6 GB of free space for setup and caches, plus room for recordings and exports. An NVIDIA GPU is optional. The editor also supports CPU encoding.

1. Download **[ReelsStudioSetup.exe](https://github.com/keshavDixit0511/video-editing-engine-ai/raw/refs/heads/main/installer/ReelsStudioSetup.exe)** and double-click it. You only need this file. Setup starts automatically without a terminal, Git or a separate Python installation.
2. Leave the setup window open while it downloads and checks Python, editing libraries, FFmpeg, Node.js, Hyperframes, the rendering browser, and the speech and vision models. It can take several minutes. If a required Visual C++ runtime is missing, Windows may ask for permission to install Microsoft's package.
3. Choose **Open Studio**. Use the **Reels Studio** desktop shortcut next time. Jump to [your first reel](#edit-your-first-reel).

This is an **online installer**. It includes the editor, templates, guide and sample image. Larger components download on first setup. Windows may show an unknown publisher warning because the installer is unsigned. Use the download from this repository and check the [published checksum](https://github.com/keshavDixit0511/video-editing-engine-ai/blob/main/installer/ReelsStudioSetup.exe.sha256) if needed. Keep your Windows security settings enabled.

Studio installs to `%LOCALAPPDATA%\ReelsStudio` for your Windows account. Paste that path into File Explorer to find `Open Studio.cmd`, `raw videos`, `style reference` and `export`. The private tools don't replace your system's Python, Node.js or FFmpeg. A previous Git clone stays separate. Copy any media you want to reuse into the new installation or select it with **Take** and **Refs**.

- **Interrupted setup** — Use **View log**, check your connection and select **Retry**. You can also close Studio and run the same installer again. Verified tool downloads are reused. Once setup succeeds, running the installer again checks for updates.
- **Privacy** — Editing a recording runs locally after setup. The updater reads public files from GitHub without uploading your recordings, plans or settings. There is no paid API key. The optional **demo** and text-to-speech commands send the supplied script to Microsoft Edge TTS over the internet.
- **Removal** — Back up your media, exports, templates and favorites first. Close Studio, remove its shortcut, then remove the dedicated `%LOCALAPPDATA%\ReelsStudio` folder. Shared package caches and the Microsoft runtime may remain.

[Installer source, build and verification notes](https://github.com/keshavDixit0511/video-editing-engine-ai/tree/main/installer#readme)

## Automatic updates

**Studio 3.2 Preview** reuses the tools and models installed with 1.5.0. It retains multitrack editing, native 4K graphics, presets and render recovery. If Studio has an **Updates** button, follow the steps below to upgrade without rerunning Setup.

**Already using the first Windows installer?** If there is no **Updates** button next to Reels Studio, finish your export, close Studio and run the [new Windows setup](https://github.com/keshavDixit0511/video-editing-engine-ai/raw/refs/heads/main/installer/ReelsStudioSetup.exe) **once**. It adds the updater to your existing installation and reuses its tools, models and projects. Keep using the same desktop shortcut. New installations include the updater.

By default, existing updater installations follow `main`, including previews. On 3.2 and later, **Updates > Stable releases only** selects the `stable` branch. This setting waits for a forward release if that branch is unavailable or older. Finish or cancel pending updates before switching. Switching channels does not downgrade your install.

1. Open **Reels Studio**. It checks the selected branch in the background at startup and every four hours while open. If GitHub is unavailable you can keep editing.
2. When **Update ready** appears, save your work. Close and reopen Studio when convenient, or click **Update ready → Restart & update**. Studio waits for you to restart. It won't interrupt a running export.
3. Open **Updates** to see the installed commit, select **Check now**, open the update **Log**, or turn automatic downloads off. Turning them off cancels a pending update. You can still check manually.
4. If an installed change causes problems, save your plan and use **Updates → Restore previous**. This restarts Studio and pauses automatic updates. Turn the checkbox back on when you're ready.

Only changed application files download during a normal update. A change to the Python or Node dependencies can take longer and use additional disk space. Keep the `.updates` folder for recovery. If a check fails during installation, Studio keeps the previous version. Choose **Check now** to retry or wait for a newer push. Your media, references, edit plans, settings and exports stay in place.

Automatic updates trust code published to this repository's `main` branch. Studio checks the repository identity, commit history and file hashes over HTTPS. The current release is unsigned. [Publisher signing instructions](installer/README.md#publisher-signing) are available for maintainers. Use the checkbox to opt out. Git clones and manual source installs stay under your control. See [publishing updates](installer/README.md#publishing-updates) for maintainer instructions.

## Manual install

Skip this section if you used the installer. These instructions are for running from source or developing the editor.

### 1. Install the tools

| Tool | What to install |
| --- | --- |
| [Python 3.11](https://www.python.org/downloads/release/python-3119/) | Choose the Windows 64-bit installer. Keep Tcl/Tk and IDLE enabled for the desktop interface. |
| [uv](https://docs.astral.sh/uv/getting-started/installation/) | Install the Python package manager. On PCs with WinGet, use `winget install --id astral-sh.uv -e`. |
| [Node.js](https://nodejs.org/en/download/) | Choose the Node 24 Windows installer with npm for Hyperframes. |
| [FFmpeg and FFprobe](https://www.gyan.dev/ffmpeg/builds/) | Use the full release build. With WinGet, use `winget install --id Gyan.FFmpeg -e`. If installing manually, add the extracted `bin` directory to your user PATH. |
| [Git for Windows](https://git-scm.com/install/windows) | Optional if you use the ZIP download below. |

Close and reopen PowerShell after installation. Run these checks. Each command should print a version.

```powershell
uv --version
node --version
npm.cmd --version
ffmpeg -version
ffprobe -version
```

### 2. Get the project

**With Git**, open PowerShell in a folder where you can save files and run the following commands.

```powershell
git clone https://github.com/keshavDixit0511/video-editing-engine-ai.git
Set-Location .\video-editing-engine-ai
```

**Without Git**, choose **Code → Download ZIP** on GitHub, extract the ZIP and open the folder containing `engine.cmd` and `requirements.txt`. Type `powershell` into the File Explorer address bar and press Enter.

### 3. Install the editor and download the models

Run these commands in that project folder, one at a time. Stop if a command fails. The first setup can take a while. You don't need to activate the virtual environment.

```powershell
uv venv --python 3.11 .venv
uv pip install --python .\.venv\Scripts\python.exe -r requirements.txt
npm.cmd ci
npm.cmd run hf -- browser ensure
```

Download the vision models and multilingual Faster Whisper small. Use the same Windows account that will run Studio so it can find the model caches.

```powershell
.\.venv\Scripts\python.exe vision_setup.py
.\engine.cmd doctor --download-speech
```

### 4. Check the installation and launch

```powershell
.\.venv\Scripts\python.exe -c "import tkinter; print('Tk', tkinter.TkVersion)"
.\.venv\Scripts\python.exe -m unittest discover
& ".\Open Studio.cmd"
```

Look for a Tk version, the message `Faster Whisper small loaded on CPU (INT8)`, and `OK` from the tests. For later sessions, just double-click **Open Studio.cmd** in File Explorer.

## Edit your first reel

From the start screen, select **Choose recording** or reopen a project from **Recent edits**. **Ctrl+O** opens a saved plan and **Ctrl+S** saves a copy.

1. **Take** opens your recording. Choose a video with audible speech, ideally a vertical clip of one person. Studio creates its media folders on first launch. You can also put your recording in `raw videos` and leave Take blank to use the newest file.
2. **Choose a style or references.** Select a built-in Style or leave it on auto and choose clips under **Refs**.
3. **Build plan** analyzes the clip. Use **Fine tune** to start with a 30-second maximum and **No music** to hear the original voice. Check the suggested cuts and uncertain words. For Auto Mix, click **Why these?** to see which clips contributed and why.
4. **Preview** renders a draft. Click **Play video** to check the crop, timing and spelling. Click a colored timeline block to select its row, or filter **All tracks** to **Caption**. Double-click a caption or press Enter to revise it. Select a caption and choose **+ Insert** to try the included `samples\cutaways\reel-film.png` or your own media. Preview again after any changes.
5. **Export video** saves the final video. Click **Open exports** to find the MP4, SRT, cover, review sheet and edit plan. Use **Load edit** to reopen the `.edit.json` file. Keep the original footage and any inserts in place.

![Studio with a caption selected and the Insert and Save plan buttons highlighted](Auto%20Mix%20Screenshots/07-Insert.png)

For the illustrated walkthrough, click **Guide** in Studio or open `Auto Mix Guide.html` locally. You can also [browse the screenshots on GitHub](https://github.com/keshavDixit0511/video-editing-engine-ai/tree/main/Auto%20Mix%20Screenshots).

## Frame editing and safe captions

These settings apply to **Studio** and `engine.cmd edit`. The separate Hyperframes narration command uses its own template and frame rate. The illustrated guide shows the earlier name of the export button.

1. In **Fine tune**, choose **Content**, **Caption font**, **Text motion** and **Color** before building a plan. Auto uses local speech terms and reference measurements. Explicit content presets set pacing and graphics. Choose a different preset before building a fresh plan. You can change font, motion and color on an existing plan.
2. Set **Export FPS** to **source** to follow the average source rate up to 120, or pick 24, 25, 30, 50, 60, 90 or 120. A variable-rate recording exports at a constant rate. With **Smooth FPS** off, slower footage repeats frames while graphics animate at export speed. The optional FFmpeg motion interpolation estimates new images locally. It can be slow and introduce distortions. **B-roll ramp** eases playback speed on video inserts.
3. Choose a portrait width. 720 and 1080 are recommended. 1440 and 2160 process the camera image at the requested portrait size. Captions, behind-subject titles and motion graphics rasterize at the larger output size using a shared 1080-wide layout grid. A larger output cannot recover missing source detail. The 540-wide preview defaults to at most 30 fps. Enable **Preview at export FPS** for exact single-frame review. **Pause** waits at the next frame and **Resume** continues in the same process.
4. Click **Preview**, then **Frames**. Use the arrow keys or slider. Click **Cut** to remove the displayed frame. For a range, choose **Mark start**, move to the final frame and click **Cut**. Both ends count. **Clear cuts** restores all such cuts. Changes affect video, mixed audio and SRT timing. Check wording when removing speech. Re-render before making another frame selection. Cuts stay at the same times when changing FPS, rounded to the nearest output boundary.
5. For a product or an existing label, drag over the image in **Frames** and select **Protect**. The reserved rectangle stays fixed across the entire reel. Use **Clear areas** to reset it. Save the plan and preview again.
6. Review **Check edit** before sharing. The renderer tracks detected faces and checks caption bounds on every output frame. It reserves a central area when detection fails. No tracker catches every face. A caption may move, shrink or be hidden if space runs out. A second layout pass can stabilize moving captions when a common safe location exists.

Normal Auto Mix keeps the existing Faster Whisper, MediaPipe and CLIP tools on your PC. Frame scheduling, typography and style selection use local rules. No additional model, account or API key is required. The separate text-to-speech commands still require internet access.

### Editing the timeline

- Click the waveform to set the playhead. Use **+** and **−** to zoom the timeline. Drag captions or inserts into empty time on the same track. Select a caption, insert, graphic, headline or transition row and press **Delete** to remove it.
- Use **+ Text** or **+ Insert** at the playhead, even without a transcript. For an insert, clear the row selection by clicking the waveform first. Use **Art** for a short animated graphic. Graphics hide during B-roll and when their position is protected.
- Use **FX** to choose a transition. The controls depend on the effect. For a gradual push, set a **Zoom** key of 0 at the beginning and another at the desired magnification later.
- **Undo** and **Redo** use Ctrl+Z and Ctrl+Y. Studio keeps one local autosave in `.studio/autosave.edit.json`. Load it from the home screen or **Recover** before editing another project. Use **Save plan** for permanent copies.
- Preview before opening **Frames**. Playback there is visual only. Use **Play video** to check audio. Draw a region and use **Track** for image-based motion tracking, or set **Key box** positions manually. Check the result at cuts. Tracking holds the last known position if it loses detail.
- **Preview** reuses the current preview when the plan, settings and media file details are unchanged.
- **Batch** renders saved plans in sequence using each plan's settings. Finished exports enter the reference library. Check individual review flags before publishing.

Frame removals update the subtitle file and burned-in text while the original words remain in the saved plan for undo. Partially cut words need review. Imported SRT cues use a 30-unit-per-second timing grid. Audio-free recordings receive a silent track. Stereo recordings keep both channels. Available lettering depends on installed Windows fonts.

### Multitrack editing in Studio 1.5

1. Choose a recording. Under **Fine tune**, enable **Auto polish** to score emphasis, beat timing, shot rhythm and brightness. **Stabilize** uses optical flow to smooth small translations and crops the image by about 5%. Leave stabilization off for locked camera shots. Build a plan.
2. Click the waveform, then **Tracks**. Click a lane at the desired start and choose **Add clip**. Video lanes accept video or images including transparent PNGs. For clip sound, add the same file separately on an audio lane. These lanes follow the finished reel clock. Trimming the main take does not ripple the added clips.
3. Drag a clip horizontally or double-click to edit its source offset, start, duration, opacity or volume. To split, click inside the clip and select **Split clip**. Use separate lanes for overlapping clips. Later video lanes draw over earlier ones. **Hide / mute** switches a lane off. **Lock** protects its clips from editing. **Main mix %** controls the original edited soundtrack including any automatic bed and effects.
4. Enter optional keyframes as comma-separated numbers, one line per key. Times are seconds from the start of the clip. For a video starting at left 5%, top 10%, width 40%, height 35%, enter `2, 55, 10, 40, 35, 80` to move it across the screen and reach 80% opacity at two seconds. For an audio fade-out enter `2, 0`. Levels interpolate linearly. Use **Keep captions away** to keep captions away from the overlay.
5. Select **Save tracks** to return. **Undo** reverts the whole track editing session. Use **Save plan** for a permanent project copy. Keep all linked source files at their original paths.
6. Open **Library** for 793 procedural combinations across ten categories. Select a template, enter your own text or a percentage where applicable, then apply. Hooks start at the opening and end cards use the final two seconds. Split screens create two editable video lanes. Caption and color choices apply throughout. Camera moves and transitions start at the playhead. Cards can hide behind B-roll or when there is no safe placement.
7. Preview and review check rows before a full export. Studio can reuse up to eight matching previews within a session. For a long export interrupted during rendering, reopen **Resume export** under recent edits and click **Export video** again. For batch or command-line use, run the same saved plan again. Keep the source media and render settings unchanged.

Final renders lasting at least nine seconds checkpoint video roughly every eight seconds away from transitions. The next matching export verifies each completed segment and its layout state, then resumes from the last valid continuous segment. Audio is remixed once across the edited timeline. Final assembly copies the encoded video without a second lossy encode. A layout correction pass may require another render. Successful verified exports clear their checkpoint files. Abandoned exports can leave files under `.work/checkpoints`. Previews and short renders start from the beginning.

The default uses software decoding and available NVENC encoding with a CPU fallback. **Test GPU** is optional and adds benchmarking time to final renders. It compares a local decode sample and individual OpenCL operations with software, including transfers. Only faster matching samples qualify. The edit report records the selected decoder, accelerated operations, timings and resumed frame count. A sampled comparison cannot guarantee identical output for every frame. Source resolution, supported codecs, installed fonts and available memory affect results. Use 540p previews for complex timelines and check the final file at export size.

For command-line edits the optional switches are `--polish`, `--stabilize` and `--benchmark-gpu`. Use `--cpu` to force software encoding. No new model downloads or service accounts are needed.

**Optional lighter edit** — Enable **Fine tune → Skip models** before building a plan, or add `--model-free` to `engine.cmd edit`. For captions, put a UTF-8 subtitle file like `take.srt` beside `take.mp4`. Use chronological, non-overlapping cues timed to the original recording. Word highlighting is approximate within a cue. Rebuild the plan after changing the SRT. Without subtitles, Studio uses pauses and reference pacing. You can add captions manually.

This option uses a center crop, a fixed upper-middle exclusion zone for captions, and keyword matching against local B-roll filenames. Use **Frames → Protect** for an off-center subject. It skips automatic transcription, subject tracking, masked headlines, filler and retake removal, and visual matching. **Find opening** needs subtitles. Saved plans retain this setting. The installer still supplies the original tools for normal edits.

```powershell
.\engine.cmd edit "raw videos\take.mp4" --preset education --fps source --width 1080 --name lesson
.\engine.cmd edit --plan "export\lesson.edit.json" --preview --precise-preview --fps 120 --name check
```

## Troubleshooting

| Problem | What to try |
| --- | --- |
| Setup is interrupted | Close Studio, relaunch the installer and retry. Read `%LOCALAPPDATA%\ReelsStudio\setup.log` for the failing step. |
| The shortcut is missing | Open `%LOCALAPPDATA%\ReelsStudio` in File Explorer and double-click `Open Studio.cmd`. |
| A command is not recognized | Open a new PowerShell window. Check the tool's installation and PATH. Use `npm.cmd` for the commands above. |
| Studio closes immediately | Open PowerShell in the project folder and run `.\.venv\Scripts\python.exe studio.py` to see the error. If Tk is missing, enable Tcl/Tk in the Python installer. |
| A model or the browser is missing | Reconnect to the internet and rerun the corresponding download command in step 3. Keep the project `.cache` and your user account's Hugging Face and Hyperframes caches. |
| Studio needs a reference | Choose a built-in Style or pick one or more distinct readable clips different from your take. |
| Rendering is slow | Start with a shorter draft, close memory-heavy apps and preview before exporting. The command-line `--cpu` flag forces software encoding. |

## Desktop editing controls

### Choose a look and place graphics

- Leave **Style** and **Content** on **auto** for reference matching. Open **Why these references?** to review each choice.
- Try **editorial** for a serif headline, dark caption strip and a light photo frame. **impact** uses uppercase captions, an animated underline and faster camera moves. **clean** uses a smaller caption treatment and simpler inserts. A chosen reference palette stays in the mix.
- Enter `Keshav | Video editor` in **Name | Role** to add a speaker introduction. If there's no clear reading window near the opening, Studio skips it and adds a note.
- Click **Build plan**. Double-click **Headline** to change the large word behind the speaker. Select a **Caption** and click **+ Insert** to put an image or clip at that exact line. **Frame** preserves all edges, **fill** center-crops to portrait and **auto** chooses by aspect ratio. Set 0.5 to 15 seconds. Overlapping inserts are replaced. Double-click a **B-roll** row to remove it or change its framing.
- A standard plan copies external picks into **B-roll** without overwriting files. A custom `--broll` folder uses files already inside it. An optional generated practice photo is in `samples/cutaways`. It stays outside the automatic asset library.
- **Save plan** keeps a separate editable timeline. **Preview** or **Export video** can apply a new Look or speaker label without changing your manual inserts, caption corrections or cuts. **Cover** opens a JPEG selected from the finished video. A saved plan needs the original media files to stay in place.

Read the [engineering review](ENGINE_REVIEW.md) for test results and known limitations.

### Automatic reference mix

**Build plan** scores the reference library against the edited speech rate, framing, hand positions, lighting and contrast. Studio assigns sources across pacing, captions, motion, color and sound. Extra sources are used when their measured fit warrants a change. The first rows in Edit Review show which clips guided each decision. Match scores are estimates of stylistic fit, not ratings of video quality.

Click **Refs** to restrict the pool. One clip stays isolated. Ctrl-select several to mix. Choose distinct files different from your take. Measurements are cached locally.

**Export video** keeps a separate MP4 and compact .style.json file in **style reference / Studio edits** after the export checks pass. The next automatic mix considers these alongside your original references. It can use up to one previous edit when at least two original references are available. Plans and previews do not enter the library. Keep each pair together. This uses additional disk space, roughly the size of one extra MP4 per export. Flagged exports stay in export. Review the result, then choose **Save favorite** and confirm to approve the checked video for Auto Mix.

The style template contains settings for new footage. Your words, cut list and original recording stay out of the template. To reuse the settings directly, use `--style "style reference\Studio edits\render.style.json"` with the actual saved filename. **Load edit** instead opens a specific finished project with its original footage. **Save favorite** remains optional.

1. **Build plan** shows the proposed edits. “Raw” timestamps are in the original take. Captions and transitions use the edited video clock. Check the candidate openings and any uncertain words. For a long recording, turn on **Find opening** before building.
2. Double-click a caption to correct it or a transition to change its effect. Enter unwanted source ranges like `3-4.5, 13-15` in Remove and click **Build plan** again. Rebuilding replaces unsaved hand edits, so make the cuts first.
3. **Preview** renders a 540 × 960 draft and six sample frames. **Play video** opens the draft in your normal player. Check names, Hinglish, lip sync, title edges and the insert choices. **Export video** renders the same timeline at full size. Use **Load edit** to reopen an exported .edit.json plan.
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
| export | MP4, SRT, cover JPEG, review contact sheet and local edit report |

Only share the MP4 or your intended subtitles. The edit JSON includes local paths, source dialogue, confidence flags, timing and settings. Local analysis stays in `.cache/analysis`. Dashboard review files and favorites are in `.studio`. References are analyzed for visual and sound cues. Their music and video are never copied into the final cut.

### How the editor decides

The planner scores candidate openings from spoken phrases, confidence, questions, numbers and face visibility. Find opening keeps dialogue in order. It examines up to five minutes from the selected start for a normal 60-second short. For longer recordings, set Start to the relevant part. It can trim isolated, high-confidence filler sounds and exact repeated takes. Similar phrases and possible corrections are flagged for a person to judge. It cannot verify facts or reliably fix missing or mispronounced speech.

The style analyzer samples color, contrast, text-like regions and camera motion at 5 fps, checks scene changes at source frame spacing and measures sound accents in the first 45 seconds of each reference. Fonts are estimates from local options. Use a saved report with `--style` to reuse a look without the reference file. The scene, motion, hand, mask, audio and wording checks are estimates. Check detailed effects, quick gestures and mixed languages before publishing.

Local CLIP scores your B-roll against caption context. Filenames matching key words take priority. The matcher samples up to three points in a clip and uses the best match to choose the excerpt. Inserts run silently at normal speed. Wide shots and screenshots can keep all their edges on a softened backdrop. Titles use a person mask. The editor uses visible hands to position captions and gesture marks and can draw percentage rings. It applies restrained exposure, contrast and tint corrections with partial skin protection.

Voice processing uses gentle noise reduction, filtering, a gate for quiet room tails and loudness normalization. Severe echo and clipped speech can still require a new recording. Auto music compares onset rates for up to 16 tracks, shifts musical accents toward cuts and reduces music volume while you talk. Without a local track, the voice plays alone. Sound effects are optional.

### Performance and review

Studio automatically overlaps video input and output with frame processing. It checks the full export while making the review sheet. See the [laptop benchmark and limits](ENGINE_REVIEW.md#laptop-performance-checks). Fast Anything is only a development tool.

Repeated subtitle and narration jobs reuse local word timings from `.cache/analysis`. This cache can contain transcript text. Close Studio before clearing that folder if you want to remove the cached text or force fresh analysis. Your exported videos and saved plans are separate.

The speech, face and CLIP passes run one at a time. The editor caches analysis by file path, size, modification time and settings. It tries the laptop's NVIDIA encoder and uses CPU encoding if the probe fails or the hardware encoder stops during rendering. Use `--cpu` to force it. The model checks and final decode run locally. Timing checks compare track lengths and frame count. Integrated loudness, true peak, black frames, long stills, audio peaks, tracking failures and suppressed titles are recorded for review. A passing check does not prove lip sync or sentence accuracy.

```powershell
.\engine.cmd edit --plan-only --best --tight --name first
.\engine.cmd edit --look editorial --speaker "Keshav | Video editor" --broll samples\cutaways --no-archive --name practice
.\engine.cmd edit --plan export\first.edit.json --preview --name draft
.\engine.cmd edit --plan export\draft.edit.json --name final
.\engine.cmd edit --style export\final.edit.json --hint "Reels Studio, Hyperframes" --sfx
.\engine.cmd edit --pace quiet --no-grade --no-clean --music off --no-broll --cpu
.\.venv\Scripts\python.exe -m unittest discover -v
```

Use `--no-archive` to keep a test export out of future Auto Mix selections. A plan stores the exact cut list, narration settings and media paths. Rebuild after changing source media or raw cuts. For captions or transitions open the plan in Studio. For template changes edit a copy of the JSON. Use only trusted local plans.

## Edit your on-camera recording

1. Put one recording with your voice in **raw videos**. The newest video by modification time is selected.
2. Put at least two different videos in **style reference**. Studio selects the combination automatically.
3. Double-click **Edit Short.cmd**. Keep the window open until processing finishes.
4. Check **export** for the numbered MP4, subtitle file and edit report. The MP4 has visible captions. Review it before uploading. Originals remain untouched.

Record one person, preferably in vertical orientation. Leave some space above your hair for the title. To redo a line, pause for a second and start the sentence again. The editor cuts long quiet pauses and can remove the first of two adjacent, confidently recognized identical phrases of three or more words. It flags some uncertain words and possible retakes in the report. It cannot judge the accuracy of your claims or reliably recognize every spoken mistake.

The editor samples up to 45 seconds per reference for pace, motion, likely text height and placement, and accent color. It estimates the style, with defaults for missing cues. It uses your own pictures and audio, tracks one face, places occasional animated words behind the speaker where space permits, highlights spoken words, levels voice volume and adds push or whip transitions. It does not import music, branding, graphics, or footage from references. There is no automatic publishing.

Auto Mix, narration captions and standalone transcription share Faster Whisper small with 8-bit CPU inference. Recordings are transcribed offline. Run `.\engine.cmd doctor` to verify your local models. If the speech model is missing, run `.\engine.cmd doctor --download-speech` while online. Exports default to 1080 × 1920, 30 fps, H.264/AAC. By default it starts at the beginning and aims for a sentence break within 60 edited seconds. Without Find opening it analyzes up to twice the requested duration plus 15 seconds, starting at the selected offset.

### Fine-tune an edit from PowerShell

```powershell
.\engine.cmd edit
.\engine.cmd edit "raw videos\take.mov" --ref "style reference\first.mp4" --ref "style reference\second.mp4" --seconds 45 --language hi
.\engine.cmd edit --start 20 --seconds 35 --remove 26.2-29.4 --fix "drill=reel" --name revised
.\engine.cmd edit --keep-retakes --no-titles
```

Use original recording seconds for `--start` and `--remove`. Repeat `--remove` for more cuts. The .edit.json report lists source timestamps for removals and review flags. Use `--fix` to replace an exact misheard word in all captions including titles. It leaves your speech unchanged. Re-render to change burned-in text. Use `--keep-retakes` if deliberate repetition matters. If hair edges, fast gestures or a very tight crop cause masking issues, use `--no-titles`.

## Other engine commands

Open PowerShell in the folder containing `engine.cmd`. For the installer version, that folder is `%LOCALAPPDATA%\ReelsStudio`. The launcher selects this folder's Python environment and Hyperframes installation automatically.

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
- **transcribe** uses the local multilingual Faster Whisper small model on CPU. It accepts videos and audio files. Omit `--language` for automatic detection. For generated narration, the engine takes the language from the voice unless you override it.
- **doctor** checks the local renderer, tools and model. **demo** also tests live speech synthesis and a complete render.

## Customize

Edit `reel.html` to change the typography, animated waveform or Reels Studio branding. The launcher fills the template in a temporary project. Hyperframes renders the frames using one worker to limit memory use. FFmpeg combines them with the narration. Use `npm.cmd run hf -- --help` for standalone Hyperframes commands. Hyperframes' optional whisper.cpp and Kokoro integrations are separate from this launcher's Faster Whisper and Edge TTS.
