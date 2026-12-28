"""Download the public held-out clips listed in testdata/heldout_labels.csv. Videos are not committed.

  python tools/fetch_public_clips.py
"""
import csv
import os
import shutil
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = "https://raw.githubusercontent.com/"
SOURCES = {   # folder: (URL prefix at a pinned revision, licence)
    "furg": (RAW + "steffensbola/furg-fire-dataset/6aff09d7baa27425f31d1df685284c26cbffe7af/", "CC0-1.0"),
    "intel": (RAW + "intel-iot-devkit/sample-videos/57978890822836f2b4743852f04f62fc511757e4/", "CC-BY-4.0"),
    "opencv": (RAW + "opencv/opencv/6a7fb30566b9beb73d19433f5f445ec9d988d1fe/samples/data/", "Apache-2.0"),
}


def download(clip):
    folder, name = clip.split("/")
    ext = ".avi" if folder == "opencv" else ".mp4"
    path = Path(ROOT, "testdata", "clips", folder, name + ext)
    if path.is_file() and path.stat().st_size:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    print("downloading", clip, flush=True)
    part = path.with_suffix(ext + ".part")
    with urllib.request.urlopen(SOURCES[folder][0] + name + ext, timeout=60) as response:
        size = response.headers.get("Content-Length")
        with part.open("wb") as out:
            shutil.copyfileobj(response, out)
    with part.open("rb") as video:
        header = video.read(12)
    if (size and part.stat().st_size != int(size)) or not (
            header[4:8] == b"ftyp" if ext == ".mp4" else header[8:12] == b"AVI "):
        raise OSError(f"{clip}: incomplete or invalid video. Retry the download.")
    part.replace(path)


def main():
    with open(os.path.join(ROOT, "testdata", "heldout_labels.csv"), newline="", encoding="utf-8") as f:
        clips = [row["clip"] for row in csv.DictReader(f)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(download, clips))


if __name__ == "__main__":
    main()
