"""Download the public held-out clips listed in testdata/heldout_labels.csv. Videos are not committed.

  python tools/fetch_public_clips.py
"""
import csv
import os
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = "https://raw.githubusercontent.com/"
MEDIA = "https://media.githubusercontent.com/media/"
SOURCES = {   # folder: (URL prefix at a pinned revision, licence)
    "furg": (RAW + "steffensbola/furg-fire-dataset/6aff09d7baa27425f31d1df685284c26cbffe7af/", "CC0-1.0"),
    "intel": (RAW + "intel-iot-devkit/sample-videos/57978890822836f2b4743852f04f62fc511757e4/", "CC-BY-4.0"),
    "opencv": (RAW + "opencv/opencv/6a7fb30566b9beb73d19433f5f445ec9d988d1fe/samples/data/", "Apache-2.0"),
}


def main():
    with open(os.path.join(ROOT, "testdata", "heldout_labels.csv"), newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for row in rows:
        folder, name = row["clip"].split("/")
        ext = ".avi" if folder == "opencv" else ".mp4"
        path = os.path.join(ROOT, "testdata", "clips", folder, name + ext)
        if os.path.exists(path):
            continue
        os.makedirs(os.path.dirname(path), exist_ok=True)
        print("downloading", row["clip"], flush=True)
        urllib.request.urlretrieve(SOURCES[folder][0] + name + ext, path + ".part")
        os.replace(path + ".part", path)


if __name__ == "__main__":
    main()
