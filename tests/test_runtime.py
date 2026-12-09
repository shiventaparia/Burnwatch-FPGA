from unittest.mock import MagicMock, patch

import numpy as np

from detector.regions import RegionTracker
from cloud.verify import app


def test_static_region_does_not_trigger_but_rising_region_does():
    tracker = RegionTracker()
    scores = np.zeros((45, 80), dtype=np.uint8)
    scores[20:25, 20:25] = 255
    for t in range(10):
        tracker.update(scores, False, t)
        assert tracker.candidate() is None
    scores[19, 20:25] = 255
    for t in range(10, 17):
        scores[19:25, 20:25] = 80 if t % 2 else 255
        scores[18, 20:25] = 255 if t == 16 else 0
        tracker.update(scores, False, t)
    assert tracker.candidate().bbox_tiles == (20, 18, 25, 25)


def test_cloud_event_to_notification(monkeypatch):
    for k, v in dict(TABLE="events", CONF_THRESHOLD="0.6", TOPIC_ARN="alerts", IOT_ENDPOINT="endpoint").items():
        monkeypatch.setenv(k, v)
    service = {name: MagicMock() for name in ("s3", "iot-data", "sns")}
    service["s3"].head_object.return_value = {"Metadata": dict(camera="gate", ts="12", score="0.8",
                                                               tiles="4", bbox="[0,0,32,32]")}
    import io
    import json
    from cloud.verify import vision
    monkeypatch.setenv("VISION_BASE_URL", "https://vision.example/v1")
    service["s3"].get_object.return_value = {"Body": io.BytesIO(b"sample-jpeg")}
    def reply(request, timeout):
        payload = json.loads(request.data)
        assert payload["model"] == "Qwen/Qwen2.5-VL-7B-Instruct"
        assert request.full_url == "https://vision.example/v1/chat/completions"
        assert payload["messages"][0]["content"][0]["image_url"]["url"].endswith("c2FtcGxlLWpwZWc=")
        result = dict(is_smoke=True, confidence=.88, likely_source="unclear", evidence="Smoke.", complaint_text="")
        choice = {"finish_reason":"stop","message":{"content":json.dumps(result)}}
        return io.BytesIO(json.dumps({"choices":[choice]}).encode())
    monkeypatch.setattr(vision.urllib.request, "urlopen", reply)
    record = dict(eventTime="2026-10-10T00:00:00Z", s3={"bucket":{"name":"frames"},
                                                          "object":{"key":"frames/gate/12.jpg"}})
    with patch.object(app.boto3, "client", side_effect=lambda name, **kw: service[name]), patch.object(app.boto3, "resource") as resource:
        assert app.lambda_handler({"Records":[record]}, None) == {"processed": 1}
        item = resource.return_value.Table.return_value.put_item.call_args.kwargs["Item"]
        assert item["state"] == "CONFIRMED"
        service["sns"].publish.assert_called_once()
        service["iot-data"].publish.assert_called_once()
        assert item["verifier"] == "Qwen/Qwen2.5-VL-7B-Instruct"

def test_vision_schema_and_fenced_json():
    import json
    import pytest
    from cloud.verify.vision import parse
    result = dict(is_smoke=True, confidence=0.7, likely_source="unclear",
                  evidence="A plume is visible.", complaint_text="")
    assert parse("<think>analysis</think>" + chr(96)*3+"json\n"+json.dumps(result)+"\n"+chr(96)*3) == result
    with pytest.raises(ValueError):
        parse(json.dumps(dict(result, confidence=3)))


def test_pl_driver_buffer_order_and_offsets():
    from device.pl_engine import PlEngine

    class Buffer(np.ndarray):
        def flush(self):
            self.flushed = True

        def invalidate(self):
            self.invalidated = True

    engine = PlEngine.__new__(PlEngine)
    engine.ip = MagicMock()
    engine.frame = np.zeros(1, "uint32").view(Buffer)
    engine.scores = np.full((45, 80), 7, "uint8").view(Buffer)
    engine.reset_pending = True
    engine.ip.read.side_effect = lambda offset: {0:2, 0x80:1, 0x90:123}[offset]
    scores, gate, changed = engine.step(np.array([[[1,2,3]]], dtype="uint8"))
    assert engine.frame[0] == 0x030201 and engine.frame.flushed
    assert engine.scores.invalidated and gate and changed == 123 and np.all(scores == 7)
    assert not engine.active and not engine.reset_pending
