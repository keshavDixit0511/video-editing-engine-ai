"""Local Reels Studio commands. Run with engine.cmd."""
import argparse
import html
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parent
os.environ.setdefault("MPLCONFIGDIR",str(ROOT/".cache"/"mpl"))
MODELS = ROOT / ".cache/whisper"
NODE_MODULES = Path(os.environ.get("REELS_NODE_MODULES", ROOT / "node_modules"))
HF = ["node", NODE_MODULES / "hyperframes/bin/hyperframes.mjs"]
DEMO = "One idea. One voice. Your next reel starts here."


def read(*cmd):
    return subprocess.check_output(cmd, encoding="utf-8").strip()


def run(*cmd):
    subprocess.run(cmd, check=True)


def doctor():
    print(read(*HF, "--version"))
    browser = read(*HF, "browser", "path")
    if not Path(browser).is_file():
        raise SystemExit("Run npm.cmd run hf -- browser ensure")
    print("Renderer:", browser)
    for tool in ("ffmpeg", "ffprobe"):
        print(read(tool, "-version").splitlines()[0])
    print(read("edge-tts", "--version"))
    import vision_setup
    import quality
    from importlib.metadata import version
    vision_setup.check()
    for item in ("faster-whisper","mediapipe","opencv-contrib-python","onnxruntime"):
        print(item,version(item))
    print("Local vision models verified. Encoder:",quality.encoder(False))
    import whisper
    if not (MODELS / "base.pt").is_file():
        raise SystemExit("Whisper base is missing. Transcribe a file online once to download it.")
    whisper.load_model("base", device="cpu", download_root=str(MODELS))
    print("OpenAI Whisper", whisper.__version__, "multilingual base loaded on CPU")


def speech(args, script, dest):
    import edge_tts
    print("Generating voiceover with", args.voice, flush=True)
    edge_tts.Communicate(script, args.voice).save_sync(str(dest))


def recognize(args, src, folder, fmt, prompt=""):
    # Release Whisper's memory before launching the renderer.
    command = ["whisper", src, "--output_dir", folder, "--output_format", fmt,
               "--model_dir", MODELS, "--model", "base", "--device", "cpu",
               "--fp16", "False", "--threads", "4", "--word_timestamps", "True"]
    language = args.language or (args.voice.split("-")[0] if prompt else None)
    if language:
        command += ["--language", language]
    if prompt:
        command += ["--initial_prompt", prompt[:240]]
    run(*command)
    return folder / (src.stem + "." + fmt)


def cues(data, script, duration):
    words = [w for s in data["segments"] for w in s["words"] if w["word"].strip()]
    if not words:
        raise SystemExit("Whisper found no speech.")
    original = script.split()
    # Keep script spelling when Whisper produced one timestamp per word.
    if len(original) == len(words):
        for word, token in zip(words, original):
            word["word"] = " " + token
    elif script:
        print("Word counts differ. Review the generated subtitles before sharing.")
    groups = []
    phrase = ""
    for i, word in enumerate(words):
        if not phrase:
            start = max(0, word["start"])
            first = i
        phrase += word["word"]
        following = words[i+1] if i+1 < len(words) else None
        if (not following or phrase.rstrip().endswith((".", "!", "?", "।", "。", "！", "？"))
                or following["start"] - word["end"] > .55
                or i-first >= 4 or len(phrase + following["word"]) > 26):
            if groups and (start - groups[-1][0] < .2 or start >= duration):
                groups[-1][1] += " " + phrase.strip()
            else:
                groups.append([start, phrase.strip()])
            phrase = ""
    return groups


def stamp(seconds):
    minutes, ms = divmod(round(seconds * 1000), 60000)
    return f"{minutes//60:02}:{minutes%60:02}:{ms//1000:02},{ms%1000:03}"


def make_project(folder, groups, duration):
    lines, subtitles = [], []
    for i, (start, caption) in enumerate(groups):
        end = groups[i+1][0] if i+1 < len(groups) else duration
        subtitles.append(f"{i+1}\n{stamp(start)} --> {stamp(end)}\n{caption}\n\n")
        lead, space, last = html.escape(caption).rpartition(" ")
        lines.append(f'<div class="line" data-at="{start:.3f}"><div>{lead}{space}<em>{last}</em></div></div>')
    (folder / "captions.srt").write_text("".join(subtitles), encoding="utf-8")
    template = (ROOT / "reel.html").read_text(encoding="utf-8")
    seconds = round(duration)
    page = (template.replace("__DURATION__", f"{duration:.6f}")
            .replace("__TIME__", f"{seconds//60:02}:{seconds%60:02}")
            .replace("__CAPTIONS__", "\n".join(lines)))
    (folder / "index.html").write_text(page, encoding="utf-8")
    shutil.copyfile(NODE_MODULES / "gsap/dist/gsap.min.js", folder / "gsap.min.js")


def render(args, script, work):
    mp3 = work / "voice.mp3"
    if getattr(args, "audio", None):
        print("Using recorded narration locally. Edge TTS is off.", flush=True)
        source = work / "narration.wav"
        filters = ["-af", "loudnorm=I=-16:TP=-1.5:LRA=11"] if args.level else []
        run("ffmpeg", "-nostdin", "-v", "error", "-i", args.audio.resolve(),
            "-map", "0:a:0", "-vn", *filters, "-ar", "48000", "-c:a", "pcm_s24le", source)
        run("ffmpeg", "-nostdin", "-v", "error", "-i", source, "-c:a", "libmp3lame",
            "-q:a", "2", mp3)
    else:
        source = mp3
        speech(args, script, source)
    result = recognize(args, source, work, "json", script)
    duration = float(read("ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "csv=p=0", source))
    duration = math.ceil(duration*30)/30
    groups = cues(json.loads(result.read_text(encoding="utf-8")), script, duration)
    project = work / "project"
    project.mkdir()
    make_project(project, groups, duration)
    silent = work / "silent.mp4"
    run(*HF, "render", project, "--output", silent, "--workers", "1",
        "--low-memory-mode", "--strict", "--fps", "30")
    run("ffmpeg", "-v", "error", "-i", silent, "-i", source, "-map", "0:v:0",
        "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac", "-b:a", "160k",
        "-ar", "48000", "-movflags", "+faststart", work / "reel.mp4")
    return {".mp4": work / "reel.mp4", ".srt": project / "captions.srt", ".mp3": mp3}


def main():
    import short_edit
    cli = argparse.ArgumentParser(description="Reels Studio video engine")
    commands = cli.add_subparsers(dest="task", required=True)
    short_edit.arguments(commands)
    commands.add_parser("doctor", help="check local tools and model")
    for name, help_text in [("demo", "render a narrated sample"), ("reel", "render a vertical text reel"),
                            ("voice", "generate an MP3"), ("transcribe", "create an SRT from local media")]:
        sub = commands.add_parser(name, help=help_text)
        sub.add_argument("--name", help="base filename in export")
        if name == "transcribe":
            sub.add_argument("media", type=Path)
        else:
            sub.add_argument("--voice", default="en-IN-NeerjaNeural")
            if name != "demo":
                src = sub.add_mutually_exclusive_group(required=True)
                src.add_argument("--text")
                src.add_argument("--file", type=Path, help="UTF-8 script")
                if name == "reel":
                    src.add_argument("--audio", type=Path, help="use your recording directly, skipping Edge TTS")
                    sub.add_argument("--level", action="store_true", help="normalize recorded speech volume")
        if name != "voice":
            sub.add_argument("--language", help="Whisper language code, e.g. en or hi")
    args = cli.parse_args()
    if args.task == "doctor":
        return doctor()
    out = ROOT / "export"
    out.mkdir(exist_ok=True)
    base = args.name or (args.media.stem if args.task == "transcribe" else args.task)
    if Path(base).name != base or Path(base).is_reserved() or any(c in base for c in '<>:"|?*'):
        cli.error("Use a plain filename for --name.")
    (ROOT / ".work").mkdir(exist_ok=True)
    with TemporaryDirectory(dir=ROOT / ".work") as tmp:
        work = Path(tmp)
        if args.task == "edit":
            files = short_edit.edit(args, work, recognize)
        elif args.task == "transcribe":
            if not args.media.is_file():
                cli.error("Media file not found.")
            files = {".srt": recognize(args, args.media.resolve(), work, "srt")}
        elif args.task == "reel" and args.audio:
            if not args.audio.is_file():
                cli.error("Recording not found. Pass the path to your audio or video file.")
            files = render(args, "", work)
        else:
            if getattr(args, "level", False):
                cli.error("--level requires --audio.")
            script = DEMO if args.task == "demo" else (
                args.file.read_text(encoding="utf-8-sig") if args.file else args.text)
            if not script.strip():
                cli.error("Empty script.")
            if args.task == "voice":
                speech(args, script, work / "voice.mp3")
                files = {".mp3": work / "voice.mp3"}
            else:
                files = render(args, script, work)
        label, index = base, 1
        while any((out / (label + ext)).exists() for ext in files):
            index += 1
            label = f"{base}-{index}"
        for ext, path in files.items():
            dest = out / (label + ext)
            path.rename(dest)
            print(dest)
        if args.task=="edit" and not args.plan_only and not args.preview and not args.no_archive:
            from reference_library import save_final
            try:
                saved=save_final(args,out/(label+".mp4"),out/(label+".edit.json"),ROOT/"style reference")
                if saved:
                    print("Saved reference and style template:",saved)
            except (OSError,ValueError,KeyError,IndexError) as issue:
                raise SystemExit(f"MP4 exported to {out}. Reference copy failed: {issue}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
