"""Optional cloud vision backends for suspect images."""
import base64
import json
import os
import re
import urllib.request

SOURCES = ("open waste burning", "leaf or biomass burning", "incense or small flame",
           "cooking or tandoor", "vehicle exhaust", "steam or fog", "dust", "not smoke", "unclear")


def parse(text):
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
    text = re.sub(r"^~~~(?:json)?\s*|\s*~~~$", "", text.replace(chr(96)*3, "~~~"))
    data = json.loads(text)
    if (set(data) != {"is_smoke","confidence","likely_source","evidence","complaint_text"}
            or type(data["is_smoke"]) is not bool or type(data["confidence"]) not in (int, float)
            or not 0 <= data["confidence"] <= 1 or data["likely_source"] not in SOURCES
            or not isinstance(data["evidence"], str) or not data["evidence"].strip()
            or not isinstance(data["complaint_text"], str)):
        raise ValueError("Invalid vision response")
    return data


def check_images(jpeg, camera, bbox, time_ist):
    data = base64.b64encode(jpeg).decode()
    prompt = (f"Inspect the CCTV region {bbox} at {camera} at {time_ist} for visible smoke. "
              "Consider steam, fog, cloth and dust. Return JSON only: is_smoke (boolean), "
              f"confidence (probability of smoke), likely_source (one of {SOURCES}), evidence "
              "(one sentence describing visible evidence), complaint_text (empty unless open "
              "burning of waste or biomass is visible; then draft a factual report without assigning blame).")
    if os.getenv("MODEL_ID"):
        try:
            from anthropic import AnthropicBedrockMantle
            client = AnthropicBedrockMantle(aws_region=os.environ["BEDROCK_REGION"], timeout=20, max_retries=0)
            result = client.messages.create(model=os.environ["MODEL_ID"], max_tokens=2048,
                output_config={"effort":"low"}, messages=[{"role":"user","content":[
                    {"type":"image","source":{"type":"base64","media_type":"image/jpeg","data":data}},
                    {"type":"text","text":prompt}]}])
            if result.stop_reason != "end_turn":
                raise ValueError("Incomplete response")
            return "claude", parse(next(b.text for b in result.content if b.type == "text"))
        except Exception as exc:
            print("Bedrock verification failed:", type(exc).__name__)
    if os.getenv("NVIDIA_MODEL_ID") and os.getenv("NVIDIA_API_KEY"):
        try:
            payload = {"model":os.environ["NVIDIA_MODEL_ID"], "temperature":0, "max_tokens":1024,
                       "messages":[{"role":"user","content":[{"type":"image_url","image_url":{
                           "url":"data:image/jpeg;base64,"+data}},{"type":"text","text":prompt}]}]}
            url = os.environ["NIM_BASE_URL"].rstrip("/")+"/chat/completions"
            req = urllib.request.Request(url, data=json.dumps(payload).encode(), headers={
                "Content-Type":"application/json","Authorization":"Bearer "+os.environ["NVIDIA_API_KEY"]})
            with urllib.request.urlopen(req, timeout=20) as response:
                choice = json.load(response)["choices"][0]
            if choice["finish_reason"] != "stop":
                raise ValueError("Incomplete response")
            return "nemotron", parse(choice["message"]["content"])
        except Exception as exc:
            print("NVIDIA verification failed:", type(exc).__name__)
    return None
