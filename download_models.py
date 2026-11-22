"""Download the large optional models that aren't kept in the repo.

    .venv\\Scripts\\python.exe download_models.py

- Kokoro (offline voice, ~340 MB). Without it JARVIS uses the online Microsoft voice.
- Whisper (speech to text) downloads itself the first time JARVIS listens; nothing to do here.
"""

import urllib.request
from pathlib import Path

HERE = Path(__file__).parent
FILES = {
    HERE / "models" / "kokoro" / "kokoro-v1.0.onnx":
        "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.onnx",
    HERE / "models" / "kokoro" / "voices-v1.0.bin":
        "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin",
}


def main():
    for path, url in FILES.items():
        if path.exists() and path.stat().st_size > 1_000_000:
            print(f"Already have {path.name}")
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        print(f"Downloading {path.name} ...")
        tmp = path.with_suffix(path.suffix + ".part")
        urllib.request.urlretrieve(url, tmp)
        tmp.replace(path)
        print(f"  saved {path.stat().st_size / 2**20:.0f} MB")
    print("Done.")


if __name__ == "__main__":
    main()
