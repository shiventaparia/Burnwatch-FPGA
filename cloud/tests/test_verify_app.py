"""Idempotency tests for the S3-triggered verifier Lambda (no AWS or network)."""
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from botocore.exceptions import ClientError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "verify"))
import app  # noqa: E402


def sample_record():
    return {
        "eventTime": "2026-12-28T10:00:00.000Z",
        "s3": {
            "bucket": {"name": "burnwatch-frames-test"},
            "object": {"key": "frames/rwa-gate-2/1791622800.jpg"},
        },
    }


def sample_verdict():
    return {
        "is_smoke": True,
        "confidence": 0.9,
        "likely_source": "open waste burning",
        "evidence": "Grey plume rising from waste pile.",
        "complaint_text": "Draft report.",
    }


class VerifyIdempotencyTests(unittest.TestCase):
    def _mock_clients(self, table):
        s3 = Mock()
        s3.head_object.return_value = {
            "Metadata": {
                "camera": "rwa-gate-2",
                "ts": "1791622800",
                "score": "0.50",
                "tiles": "12",
                "bbox": "[100,100,200,200]",
            }
        }
        body = Mock()
        body.read.return_value = b"jpeg-bytes"
        s3.get_object.return_value = {"Body": body}
        s3.generate_presigned_url.return_value = "https://example.invalid/frame.jpg"
        iot, sns = Mock(), Mock()
        ddb = Mock()
        ddb.Table.return_value = table

        def client(service, **kwargs):
            return {"s3": s3, "iot-data": iot, "sns": sns}[service]

        return client, ddb, iot, sns

    def test_first_delivery_persists_conditionally_and_alerts_once(self):
        table = Mock()
        client, ddb, iot, sns = self._mock_clients(table)
        env = {"TABLE": "burnwatch-events", "CONF_THRESHOLD": "0.6",
               "IOT_ENDPOINT": "example.iot", "TOPIC_ARN": "arn:aws:sns:test"}
        with patch.dict(app.os.environ, env, clear=False), \
             patch.object(app.boto3, "client", side_effect=client), \
             patch.object(app.boto3, "resource", return_value=ddb), \
             patch.object(app, "check_images", return_value=("model", sample_verdict())):
            app.process(sample_record())
        table.put_item.assert_called_once()
        self.assertEqual(
            table.put_item.call_args.kwargs["ConditionExpression"],
            "attribute_not_exists(camera) AND attribute_not_exists(ts)",
        )
        iot.publish.assert_called_once()
        sns.publish.assert_called_once()

    def test_duplicate_delivery_skips_verdict_and_email(self):
        table = Mock()
        table.put_item.side_effect = ClientError(
            {"Error": {"Code": "ConditionalCheckFailedException", "Message": "duplicate"}},
            "PutItem",
        )
        client, ddb, iot, sns = self._mock_clients(table)
        env = {"TABLE": "burnwatch-events", "CONF_THRESHOLD": "0.6",
               "IOT_ENDPOINT": "example.iot", "TOPIC_ARN": "arn:aws:sns:test"}
        with patch.dict(app.os.environ, env, clear=False), \
             patch.object(app.boto3, "client", side_effect=client), \
             patch.object(app.boto3, "resource", return_value=ddb), \
             patch.object(app, "check_images", return_value=("model", sample_verdict())):
            app.process(sample_record())
        iot.publish.assert_not_called()
        sns.publish.assert_not_called()

    def test_other_dynamodb_error_propagates(self):
        table = Mock()
        table.put_item.side_effect = ClientError(
            {"Error": {"Code": "ProvisionedThroughputExceededException", "Message": "throttled"}},
            "PutItem",
        )
        client, ddb, iot, sns = self._mock_clients(table)
        env = {"TABLE": "burnwatch-events", "CONF_THRESHOLD": "0.6",
               "IOT_ENDPOINT": "example.iot", "TOPIC_ARN": "arn:aws:sns:test"}
        with patch.dict(app.os.environ, env, clear=False), \
             patch.object(app.boto3, "client", side_effect=client), \
             patch.object(app.boto3, "resource", return_value=ddb), \
             patch.object(app, "check_images", return_value=("model", sample_verdict())):
            with self.assertRaises(ClientError):
                app.process(sample_record())
        iot.publish.assert_not_called()
        sns.publish.assert_not_called()


if __name__ == "__main__":
    unittest.main()
