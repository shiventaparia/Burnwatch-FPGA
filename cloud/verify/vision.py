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
    model = "Qwen/Qwen3.5-9B"
    payload = {"model": model, "chat_template_kwargs": {"enable_thinking": False}, "temperature": 0, "max_tokens": 1024,
               "messages": [{"role": "user", "content": [
                   {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + data}},
                   {"type": "text", "text": prompt}]}]}
    headers = {"Content-Type": "application/json"}
    if os.getenv("VISION_API_KEY"):
        headers["Authorization"] = "Bearer " + os.environ["VISION_API_KEY"]
    endpoint = os.environ["VISION_BASE_URL"].rstrip("/") + "/chat/completions"
    request = urllib.request.Request(endpoint, data=json.dumps(payload).encode(), headers=headers)
    with urllib.request.urlopen(request, timeout=60) as response:
        choice = json.load(response)["choices"][0]
    if choice["finish_reason"] != "stop":
        raise ValueError("Incomplete vision response")
    return model, parse(choice["message"]["content"])
