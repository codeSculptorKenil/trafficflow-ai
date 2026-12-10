import base64
import csv
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from service.handler import lambda_handler
from service.model import evaluate, load

ROOT = Path(__file__).resolve().parents[1]


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.payload = json.loads((ROOT / "sample.json").read_text())

    def invoke(self, body, **event):
        return lambda_handler({"routeKey": "POST /predict", "body": body, **event}, None)

    def test_valid_prediction_matches_replay_artifact(self):
        with (ROOT / "historical_replay.csv").open() as replay:
            row = next(csv.DictReader(replay))
        expected = int(row.pop("prediction"))
        row.pop("traffic_volume")
        for key in ("temp_c", "rain_1h", "snow_1h", "clouds_all"):
            row[key] = float(row[key])
        row["hour"] = int(row["hour"])
        result = self.invoke(json.dumps(row))
        self.assertEqual(result["statusCode"], 200)
        prediction = json.loads(result["body"])
        self.assertEqual(prediction["predicted_vehicles_per_hour"], expected)
        self.assertEqual(prediction["model_version"], load()["version"])

    def test_invalid_inputs(self):
        for change in ({"hour": True}, {"hour": 24}, {"date": "2018-02-30"},
                       {"temp_c": float("nan")}, {"rain_1h": -1}, {"clouds_all": 101},
                       {"weather_main": []}, {"holiday": None}, {"traffic_volume": 100}):
            with self.subTest(change=change):
                self.assertEqual(self.invoke(json.dumps(self.payload | change))["statusCode"], 400)
        for body in ("{", "null", "{}", "x" * 8193):
            self.assertEqual(self.invoke(body)["statusCode"], 400)

    def test_base64(self):
        body = base64.b64encode(json.dumps(self.payload).encode()).decode()
        self.assertEqual(self.invoke(body, isBase64Encoded=True)["statusCode"], 200)
        self.assertEqual(self.invoke("????", isBase64Encoded=True)["statusCode"], 400)

    def test_server_error_never_returns_prediction(self):
        with patch("service.handler.predict", side_effect=RuntimeError("private details")):
            with self.assertLogs("service.handler", level="ERROR"):
                result = self.invoke(json.dumps(self.payload))
        self.assertEqual(result["statusCode"], 500)
        self.assertEqual(json.loads(result["body"]), {"error": "Prediction unavailable."})

    def test_unknown_route(self):
        self.assertEqual(lambda_handler({"routeKey": "GET /predict"}, None)["statusCode"], 404)

    def test_artifact_metadata_and_sample(self):
        metadata = json.loads((ROOT / "metrics.json").read_text())
        artifact = load()
        self.assertEqual(artifact["version"], metadata["model_version"])
        self.assertGreaterEqual(evaluate(artifact, self.payload), 0)


if __name__ == "__main__":
    unittest.main()
