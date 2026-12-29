"""Read local subtitle cues and measure light, contrast and detail without models."""
import re
import subprocess

import cv2
import numpy as np


STAMP = r"(\d+):([0-5]\d):([0-5]\d)[,.](\d{3})"
RANGE = re.compile(STAMP + r"\s*-->\s*" + STAMP)


def timestamp(parts):
    h, m, s, ms = map(int, parts)
    return 3600*h + 60*m + s + ms/1000


def subtitles(take, start, duration):
    path = take.with_suffix(".srt")
    segments = []
    trimmed=[]
    if path.is_file():
        try:
            data = path.read_text("utf-8-sig").strip()
        except UnicodeDecodeError as error:
            raise SystemExit(f"Save {path.name} with UTF-8 encoding.") from error
        previous = 0
        for i, block in enumerate(re.split(r"\n[ \t]*\n+", data), 1):
            lines = block.strip().splitlines()
            if lines and lines[0].strip().isdigit():
                lines.pop(0)
            match = RANGE.fullmatch(lines[0].strip()) if lines else None
            parts = re.sub(r"</?(?:i|b|u|font)(?: [^>]*)?>", "", " ".join(lines[1:]), flags=re.I).split()
            if not match or not parts:
                raise SystemExit(f"Check cue {i} in {path.name}. Use SRT timestamps followed by text.")
            a, b = timestamp(match.groups()[:4]), timestamp(match.groups()[4:])
            if a < previous or b <= a:
                raise SystemExit(f"Check cue {i} in {path.name}. Cues must be chronological and cannot overlap.")
            previous = b
            if b <= start or a >= start + duration:
                continue
            # SRT only supplies cue bounds. Approximate word highlights inside them.
            step = (b-a)/len(parts)
            words = []
            for j, part in enumerate(parts):
                low = max(0, a + j*step - start)
                high = min(duration, a + (j+1)*step - start)
                if a+j*step<start-1e-7 and a+(j+1)*step>start+1e-7:
                    trimmed.append(part)
                if low < high:
                    words.append(dict(word=" "+part, start=low, end=high, cue=i))
            if words:
                segments.append(dict(words=words, text="".join(w["word"] for w in words)))
    return dict(manual=True, trimmed=trimmed, segments=segments, text="".join(s["text"] for s in segments).strip())


def measure(take, start, duration):
    # Stream three small samples per second, regardless of the final export rate.
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-threads", "3", "-ss", str(start),
           "-i", str(take), "-an", "-t", str(duration), "-vf",
           "fps=3,scale=160:160:force_original_aspect_ratio=increase,crop=160:160",
           "-pix_fmt", "bgr24", "-f", "rawvideo", "pipe:1"]
    samples = []
    with subprocess.Popen(cmd, stdout=subprocess.PIPE) as proc:
        while raw := proc.stdout.read(160*160*3):
            if len(raw) != 160*160*3:
                raise SystemExit("Incomplete sample while analyzing the recording.")
            frame = np.frombuffer(raw, np.uint8).reshape(160, 160, 3)
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            light = float(gray.mean())
            sharp = float(cv2.Laplacian(gray, cv2.CV_32F).var())
            quality = min(1., sharp/80) * min(1., light/48, (255-light)/38)
            samples.append(dict(t=len(samples)/3, hands=[], turn=False, quality=quality,
                                sharp=sharp, light=light, bgr=cv2.mean(frame)[:3],
                                contrast=float(gray.std())))
    if proc.returncode or not samples:
        raise SystemExit("Cannot read the recording at the selected start time.")
    return samples
