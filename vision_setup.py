"""Fetch and verify local MediaPipe and CLIP model files."""
import hashlib
from pathlib import Path
import shutil
from tempfile import NamedTemporaryFile
import urllib.request

CACHE = Path(__file__).resolve().parent / ".cache/vision"
GOOGLE = "https://storage.googleapis.com/mediapipe-models"
MODELS = {
    "face.tflite": (f"{GOOGLE}/face_detector/blaze_face_short_range/float16/1/blaze_face_short_range.tflite",
                    "b4578f35940bf5a1a655214a1cce5cab13eba73c1297cd78e1a04c2380b0152f"),
    "person.tflite": (f"{GOOGLE}/image_segmenter/selfie_segmenter/float16/1/selfie_segmenter.tflite",
                      "191ac9529ae506ee0beefa6b2c945a172dab9d07d1e802a290a4e4038226658b"),
    "hands.task": (f"{GOOGLE}/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task",
                   "fbc2a30080c3c557093b5ddfc334698132eb341044ccee322ccf8bcf3607cde1"),
    "clip.onnx": ("https://huggingface.co/Xenova/clip-vit-base-patch32/resolve/main/onnx/model_quantized.onnx",
                  "0898a3facfdb27f0a041e57649b4989cfd094e4a0040d6ae75ed69917dfc7328"),
    "tokenizer.json": ("https://huggingface.co/Xenova/clip-vit-base-patch32/resolve/main/tokenizer.json",
                       "f7f3b7af117d467b58374797691a6438d3e6b9e9cef800dfd5dced7f697a90cd")
}


def valid(path, digest):
    if not path.is_file():
        return False
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() == digest


def check(*files, download=False):
    for filename in files or MODELS:
        url, digest = MODELS[filename]
        path = CACHE / filename
        if valid(path, digest):
            continue
        if not download:
            raise SystemExit(f"{filename} is missing or invalid. Run .venv\\Scripts\\python.exe vision_setup.py")
        CACHE.mkdir(parents=True, exist_ok=True)
        temp = NamedTemporaryFile(dir=CACHE, suffix=".part", delete=False)
        part = Path(temp.name)
        try:
            with temp, urllib.request.urlopen(url, timeout=60) as response:
                shutil.copyfileobj(response, temp)
            if not valid(part, digest):
                raise SystemExit(f"Model check failed for {filename}.")
            part.replace(path)
        finally:
            part.unlink(missing_ok=True)


if __name__ == "__main__":
    check(download=True)
    print("Face, hand, foreground and cutaway models ready.")
