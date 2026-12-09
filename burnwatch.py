"""Run BurnWatch locally on a fixed camera, a recording, or the synthetic demo."""
import argparse
import json
import math
import time
from collections import deque
from pathlib import Path
from uuid import uuid4

import cv2
import numpy as np

from detector.config import Params, IMG_W, IMG_H, TILE_FULL
from detector.golden import TileEngine


class Tracker:
    def __init__(self):
        self.history = deque()
        self.smooth = None
        self.box = None

    def step(self, scores, threshold, t):
        self.smooth = scores * .4 if self.smooth is None else .6*self.smooth + .4*scores
        mask = (self.smooth >= threshold).astype(np.uint8)
        n, labels, stats, centers = cv2.connectedComponentsWithStats(mask, connectivity=8)
        if n == 1 or max(stats[1:, 4]) < 4:
            self.history.clear()
            self.box = None
            return None
        idx = 1 + np.argmax(stats[1:, 4])
        x, y, w, h, area = map(int, stats[idx])
        box = (x, y, x+w, y+h)
        old = self.box
        if old and (min(old[2],box[2]) <= max(old[0],x) or min(old[3],box[3]) <= max(old[1],y)):
            self.history.clear()
        self.box = box
        self.history.append((t, area, y, centers[idx,1]))
        while len(self.history)>1 and self.history[1][0] <= t-6:
            self.history.popleft()
        start, old_area, top, center = self.history[0]
        if t-start >= 6 and (area >= old_area*1.25 or y < top or centers[idx,1] < center):
            return box, area, round(float(scores[labels == idx].mean())/255, 2)


def hdmi_frames():
    from pynq.lib.video import PIXEL_RGB
    from pynq.overlays.base import BaseOverlay

    base = BaseOverlay("base.bit")
    hdmi = base.video.hdmi_in
    try:
        hdmi.configure(PIXEL_RGB)
        hdmi.start()
        start = time.monotonic()
        while True:
            dma = hdmi.readframe()
            try:
                frame = cv2.cvtColor(dma, cv2.COLOR_RGB2BGR)
            finally:
                dma.freebuffer()
            yield time.monotonic() - start, frame
    finally:
        hdmi.close()


def frames(args):
    if args.hdmi:
        yield from hdmi_frames()
        return
    if args.video is None and args.camera is None:
        for i in range(48):
            frame = np.full((IMG_H, IMG_W, 3), 38, np.uint8)
            if i >= 5:
                frame[480-(i-5)*6:560, 560:720] = 128
            yield i/3, frame
        return
    cap = cv2.VideoCapture(args.video if args.video is not None else args.camera)
    try:
        if not cap.isOpened():
            raise ValueError("Could not open input. Check the camera index or video path.")
        fps = cap.get(cv2.CAP_PROP_FPS)
        if args.video and not (math.isfinite(fps) and fps > 0):
            raise ValueError("Video has no usable frame rate.")
        start = time.monotonic()
        index = 0
        while True:
            ok, frame = cap.read()
            if not ok:
                if index == 0 or args.camera is not None:
                    raise ValueError("Camera disconnected or input frame could not be decoded.")
                break
            yield index/fps if args.video else time.monotonic()-start, frame
            index += 1
    finally:
        cap.release()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--hdmi", action="store_true", help="PYNQ-Z2 base overlay HDMI input")
    source.add_argument("--camera", type=int)
    source.add_argument("--video")
    source.add_argument("--demo", action="store_true")
    parser.add_argument("--pl-bit", type=Path, help="PYNQ memory-fed tile-engine overlay")
    parser.add_argument("--bucket", help="Upload suspect JPEGs to this configured BurnWatch S3 bucket")
    parser.add_argument("--camera-id", default="rwa-gate-2")
    parser.add_argument("--view", action="store_true")
    parser.add_argument("--output", type=Path, default=Path("runs"))
    args = parser.parse_args()
    if args.pl_bit and args.hdmi:
        parser.error("--hdmi and --pl-bit load different overlays. Use a video or USB camera with --pl-bit.")
    from tools.contracts import check_camera, s3_key, s3_metadata
    check_camera(args.camera_id)
    s3 = None
    if args.bucket:
        import boto3
        s3 = boto3.client("s3")
    out = args.output / uuid4().hex[:12]
    out.mkdir(parents=True)
    params = Params()
    if args.pl_bit:
        from device.pl_engine import PlEngine
        engine = PlEngine(args.pl_bit, params)
    else:
        engine = TileEngine(params)
    tracker = Tracker()
    state = "CLEAR"
    last_event = -math.inf
    count = events = 0
    stream = frames(args)
    try:
        with (out/"events.jsonl").open("w", encoding="utf8") as log:
            for t, frame in stream:
                frame = cv2.resize(frame, (IMG_W, IMG_H))
                scores, gate, _ = engine.step(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
                region = None if gate else tracker.step(scores, params.T_FLAG, t)
                if region and state == "CLEAR" and t-last_event >= 120:
                    box, area, score = region
                    x,y,r,b = [v*TILE_FULL for v in box]
                    raw = frame.copy() if s3 else None
                    cv2.rectangle(frame,(x,y),(r-1,b-1),(0,191,255),3)
                    photo = f"suspect-{count}.jpg"
                    if not cv2.imwrite(str(out/photo), frame):
                        raise OSError("Could not save suspect image")
                    record = dict(frame=count, elapsed_s=round(t,3), state="SUSPECT", tiles=area,
                                  score=score, bbox_pixels=[x,y,r,b], image=photo)
                    print(json.dumps(record), file=log, flush=True)
                    print(f"SUSPECT at {t:.1f}s: {out/photo}", flush=True)
                    if s3:
                        ts = int(time.time())
                        key = s3_key(args.camera_id, ts)
                        ok, jpeg = cv2.imencode(".jpg", raw, [cv2.IMWRITE_JPEG_QUALITY, 80])
                        if not ok:
                            raise OSError("Could not encode evidence")
                        event = dict(camera=args.camera_id, ts=ts, tiles=area, score=score, bbox=[x,y,r,b])
                        s3.put_object(Bucket=args.bucket, Key=key, Body=jpeg.tobytes(),
                                      ContentType="image/jpeg", Metadata=s3_metadata(event))
                    state, last_event = "SUSPECT", t
                    events += 1
                elif not gate and tracker.box is None:
                    state = "CLEAR"
                count += 1
                if args.view:
                    cv2.putText(frame,"GATED" if gate else state,(20,45),0,1,(0,200,255),2)
                    cv2.imshow("BurnWatch | Q to quit",frame)
                    if cv2.waitKey(1)&255 in (27,ord("q")):
                        break
    finally:
        stream.close()
        if args.pl_bit:
            engine.close()
        if args.view:
            cv2.destroyAllWindows()
    print(f"{count} frames, {events} suspect events. Results: {out}")


if __name__ == "__main__":
    main()
