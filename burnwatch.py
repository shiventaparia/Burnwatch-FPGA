"""Run BurnWatch locally on a fixed camera, a recording, or the synthetic demo."""
import argparse
import json
import math
import time
from pathlib import Path
from uuid import uuid4

import cv2
import numpy as np

from detector.config import ArmParams, Params, IMG_W, IMG_H
from detector.golden import TileEngine
from detector.pipeline import FPS, Pipeline, Sampler, to_rgb
from device.axis_engine import InputFrameDropped
from tools.camfeed import letterbox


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
                frame[480-(i-5)*6:560, 560:720] = 65 if i % 2 else 128
            yield i/FPS, frame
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
    parser = argparse.ArgumentParser(description=__doc__, epilog=(
        "The default tracker follows the largest region. A larger moving object can hide smoke. "
        "Multi-region tracking can raise more false alarms. Hybrid checks smaller sources over time."))
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--hdmi", action="store_true", help="PYNQ-Z2 base overlay HDMI input")
    source.add_argument("--camera", type=int)
    source.add_argument("--video")
    source.add_argument("--demo", action="store_true")
    parser.add_argument("--pl-bit", type=Path, help="PYNQ memory-fed tile-engine overlay")
    parser.add_argument("--rtl-bit", type=Path, help="PYNQ overlay with the handwritten core and AXI DMA")
    parser.add_argument("--bucket", help="Upload suspect JPEGs to this configured BurnWatch S3 bucket")
    parser.add_argument("--camera-id", default="rwa-gate-2")
    parser.add_argument("--view", action="store_true")
    tracking = parser.add_mutually_exclusive_group()
    tracking.add_argument("--multi-region", action="store_true", help="track all eligible regions")
    tracking.add_argument("--hybrid", action="store_true", help="verify persistent sources on secondary tracks")
    tracking.add_argument("--plume", action="store_true", help="experimental hybrid plus RGB plume localization")
    parser.add_argument("--output", type=Path, default=Path("runs"))
    args = parser.parse_args()
    if args.pl_bit and args.rtl_bit:
        parser.error("choose one of --pl-bit and --rtl-bit")
    if (args.pl_bit or args.rtl_bit) and args.hdmi:
        parser.error("--hdmi loads a different overlay. Use a video or USB camera with --pl-bit or --rtl-bit.")
    from tools.contracts import check_camera, s3_metadata
    check_camera(args.camera_id)
    s3 = None
    if args.bucket:
        import boto3
        s3 = boto3.client("s3")
    out = args.output / uuid4().hex[:12]
    out.mkdir(parents=True)
    params = Params()
    if args.rtl_bit:
        from device.axis_engine import AxisEngine
        engine = AxisEngine(args.rtl_bit, params)
    elif args.pl_bit:
        from device.pl_engine import PlEngine
        engine = PlEngine(args.pl_bit, params)
    else:
        engine = TileEngine(params, tile=8)     # the evaluated ARM-fast mode
    arm = ArmParams(MULTI_REGION=args.multi_region, HYBRID=args.hybrid, PLUME=args.plume)
    pipe = Pipeline(engine, params, arm, args.camera_id, time.time())
    print(f"Tracker: {arm.tracker}")
    sampler = Sampler(FPS)
    count = events = dropped = 0
    last_t = box = None
    label = "CLEAR"
    slow = False
    stream = frames(args)
    try:
        with (out/"events.jsonl").open("w", encoding="utf8") as log:
            for t, frame in stream:
                due = sampler.due(t)
                if due or args.view:
                    frame = letterbox(frame)
                if due:
                    if last_t is not None and t-last_t > 1.5/FPS and not slow:
                        slow = True
                        print(f"Warning: sampling below {FPS:g} fps; detection was not evaluated at this rate.", flush=True)
                    last_t = t
                    try:
                        result = pipe.step(t, to_rgb(frame, engine.tile))
                    except InputFrameDropped as exc:
                        # The driver has already reset DMA and verified IDLE.
                        # Other timeouts remain fatal because buffers may still be in use.
                        pipe.tracker.break_track()
                        dropped += 1
                        box, label, actions = None, "FRAME DROPPED", ()
                        print(f"Warning at {t:.1f}s: {exc}", flush=True)
                    else:
                        box = result["region"].bbox if result["region"] else None
                        label = "GATED" if result["gate"] else result["state"]
                        actions = result["actions"]
                    for action in actions:
                        if action["type"] == "verdict_timeout":
                            print("No verdict received for the open event.", flush=True)
                        if action["type"] != "upload":
                            continue
                        event = action["event"]
                        x,y,r,b = event["bbox"]
                        marked = frame.copy()
                        cv2.rectangle(marked,(x,y),(r-1,b-1),(0,191,255),3)
                        photo = f"suspect-{count}.jpg"
                        if not cv2.imwrite(str(out/photo), marked):
                            raise OSError("Could not save suspect image")
                        record = dict(frame=count, elapsed_s=round(t,3), state="SUSPECT", tiles=event["tiles"],
                                      tracker=arm.tracker,
                                      score=event["score"], bbox_pixels=event["bbox"], image=photo)
                        if arm.PLUME:
                            record["evidence"] = result["region"].evidence
                        print(json.dumps(record), file=log, flush=True)
                        print(f"SUSPECT at {t:.1f}s: {out/photo}", flush=True)
                        if s3:
                            ok, jpeg = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 80])
                            if not ok:
                                raise OSError("Could not encode evidence")
                            s3.put_object(Bucket=args.bucket, Key=event["s3_key"], Body=jpeg.tobytes(),
                                          ContentType="image/jpeg", Metadata=s3_metadata(event))
                        events += 1
                count += 1
                if args.view:
                    view = frame.copy()
                    if box:
                        cv2.rectangle(view,(box[0],box[1]),(box[2]-1,box[3]-1),(0,191,255),2)
                    cv2.putText(view,label,(20,45),0,1,(0,200,255),2)
                    cv2.imshow("BurnWatch | Q to quit",view)
                    if cv2.waitKey(1)&255 in (27,ord("q")):
                        break
    finally:
        stream.close()
        if args.pl_bit or args.rtl_bit:
            engine.close()
        if args.view:
            cv2.destroyAllWindows()
    print(f"{count} frames, {events} suspect events. Results: {out}")
    if dropped:
        print(f"Input frames dropped after recovery: {dropped}")


if __name__ == "__main__":
    main()
