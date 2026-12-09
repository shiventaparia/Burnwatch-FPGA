"""S3-triggered smoke-label verification and notification."""
import json
import os
import re
import time
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from urllib.parse import unquote_plus

import boto3
if __package__:
    from .vision import check_images
else:
    from vision import check_images


def classify(labels, threshold):
    smoke = max((float(label["Confidence"]) / 100 for label in labels
                 if label["Name"].casefold() == "smoke"), default=0.0)
    return dict(is_smoke=smoke > 0, confidence=round(smoke, 2),
                likely_source="unclear", verifier="rekognition",
                state="CONFIRMED" if smoke > 0 and smoke >= threshold else "REJECTED",
                evidence=(f"Rekognition reported a Smoke label at {smoke:.0%} confidence."
                          if smoke else "Rekognition returned no Smoke label."))


def process(record):
    bucket = record["s3"]["bucket"]["name"]
    key = unquote_plus(record["s3"]["object"]["key"])
    match = re.fullmatch(r"frames/([a-z0-9-]+)/(\d+)\.jpg", key)
    if not match:
        raise ValueError("Unexpected frame key")
    camera, timestamp = match.groups()
    ts = int(timestamp)
    metadata = boto3.client("s3").head_object(Bucket=bucket, Key=key)["Metadata"]
    if metadata["camera"] != camera or metadata["ts"] != timestamp:
        raise ValueError("Frame metadata disagrees with object key")
    start = time.monotonic()
    threshold = float(os.environ["CONF_THRESHOLD"])
    when = datetime.fromtimestamp(ts, timezone(timedelta(hours=5, minutes=30))).isoformat()
    model_result = None
    if os.getenv("MODEL_ID") or os.getenv("NVIDIA_MODEL_ID"):
        body = boto3.client("s3").get_object(Bucket=bucket, Key=key)["Body"]
        try:
            model_result = check_images(body.read(), camera, metadata["bbox"], when)
        finally:
            body.close()
    complaint = ""
    if model_result is None:
        result = boto3.client("rekognition").detect_labels(
            Image={"S3Object": {"Bucket": bucket, "Name": key}}, MaxLabels=100, MinConfidence=60)
        verdict = classify(result["Labels"], threshold)
    else:
        verifier, verdict = model_result
        complaint = verdict.pop("complaint_text")
        verdict["state"] = "CONFIRMED" if verdict["is_smoke"] and verdict["confidence"] >= threshold else "REJECTED"
        verdict["confidence"] = round(verdict["confidence"], 2)
        verdict["verifier"] = verifier
    verdict.update(camera=camera, ts=ts)
    duration = round((time.monotonic()-start)*1000)
    event_time = datetime.fromisoformat(record["eventTime"].replace("Z", "+00:00"))
    ist = timezone(timedelta(hours=5, minutes=30))
    item = dict(verdict, confidence=Decimal(str(verdict["confidence"])),
                score=Decimal(metadata["score"]), tiles=int(metadata["tiles"]),
                bbox=json.loads(metadata["bbox"]), s3_key=key, verify_ms=duration,
                time_ist=datetime.fromtimestamp(ts, ist).isoformat(),
                latency_ms=round((time.time()-event_time.timestamp())*1000), complaint_text=complaint)
    boto3.resource("dynamodb").Table(os.environ["TABLE"]).put_item(Item=item)
    client = boto3.client("iot-data", endpoint_url="https://"+os.environ["IOT_ENDPOINT"])
    client.publish(topic=f"burnwatch/{camera}/verdict", qos=1, payload=json.dumps(verdict).encode())
    if verdict["state"] == "CONFIRMED":
        link = boto3.client("s3").generate_presigned_url("get_object", Params={"Bucket":bucket, "Key":key}, ExpiresIn=43200)
        boto3.client("sns").publish(TopicArn=os.environ["TOPIC_ARN"], Subject="BurnWatch smoke review",
                                    Message=f"Review camera {camera} at {item['time_ist']}. {verdict['evidence']} Image: {link}\nDraft for human review: {complaint}")


def lambda_handler(event, context):
    for record in event["Records"]:
        process(record)
    return {"processed": len(event["Records"])}
