"""Download and validate the two small local MediaPipe models."""
import hashlib
from pathlib import Path
import urllib.request

CACHE = Path(__file__).resolve().parent / ".cache/vision"
EXTRA = {
    "hands.task": ("https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task",
                   "fbc2a30080c3c557093b5ddfc334698132eb341044ccee322ccf8bcf3607cde1"),
    "clip.onnx": ("https://huggingface.co/Xenova/clip-vit-base-patch32/resolve/main/onnx/model_quantized.onnx",
                  "0898a3facfdb27f0a041e57649b4989cfd094e4a0040d6ae75ed69917dfc7328"),
    "tokenizer.json": ("https://huggingface.co/Xenova/clip-vit-base-patch32/resolve/main/tokenizer.json",
                       "f7f3b7af117d467b58374797691a6438d3e6b9e9cef800dfd5dced7f697a90cd")
}
MODELS = {
    "face": ("face_detector/blaze_face_short_range",
             "b4578f35940bf5a1a655214a1cce5cab13eba73c1297cd78e1a04c2380b0152f"),
    "person": ("image_segmenter/selfie_segmenter",
               "191ac9529ae506ee0beefa6b2c945a172dab9d07d1e802a290a4e4038226658b"),
}


def check(download=False):
    for filename,(url,digest) in EXTRA.items():
        path=CACHE/filename
        if path.is_file():
            with path.open("rb") as f:
                if hashlib.file_digest(f,"sha256").hexdigest()==digest:
                    continue
        if not download:
            raise SystemExit(f"{filename} is missing or invalid. Run .venv\\Scripts\\python.exe vision_setup.py")
        CACHE.mkdir(parents=True,exist_ok=True)
        temp=path.with_suffix(".part")
        urllib.request.urlretrieve(url,temp)
        with temp.open("rb") as f:
            if hashlib.file_digest(f,"sha256").hexdigest()!=digest:
                raise SystemExit(f"Model check failed for {filename}.")
        temp.replace(path)
    for name, (model, digest) in MODELS.items():
        path = CACHE / (name + ".tflite")
        if path.exists() and hashlib.sha256(path.read_bytes()).hexdigest() == digest:
            continue
        if not download:
            raise SystemExit("Model missing or invalid. Run .venv\\Scripts\\python.exe vision_setup.py")
        url = f"https://storage.googleapis.com/mediapipe-models/{model}/float16/1/{model.split('/')[-1]}.tflite"
        with urllib.request.urlopen(url, timeout=45) as response:
            data = response.read()
        if hashlib.sha256(data).hexdigest() != digest:
            raise SystemExit(f"Model check failed for {name}.")
        CACHE.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


if __name__ == "__main__":
    check(download=True)
    print("Face, hand, foreground and cutaway models ready.")
