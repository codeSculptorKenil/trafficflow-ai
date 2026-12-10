"""HTTP API v2 inference entry point."""
import base64
import binascii
import json
import logging
import time

from service.model import predict, validate

LOGGER = logging.getLogger(__name__)
LOGGER.setLevel(logging.INFO)


def response(status, payload):
    return {
        "statusCode": status,
        "headers": {"content-type": "application/json", "cache-control": "no-store"},
        "body": json.dumps(payload, allow_nan=False),
    }


def lambda_handler(event, context):
    start = time.perf_counter()
    version = None
    route = event.get("routeKey")
    if route != "POST /predict":
        return response(404, {"error": "Route not found."})
    body = event.get("body")
    try:
        if not isinstance(body, str) or len(body) > 8192:
            raise ValueError("Send a JSON body of at most 8 KB.")
        if event.get("isBase64Encoded"):
            body = base64.b64decode(body, validate=True).decode("utf-8")
        payload = json.loads(body)
        validate(payload)
    except (ValueError, binascii.Error) as exc:
        result = response(400, {"error": str(exc)})
    else:
        try:
            prediction = predict(payload)
            version = prediction["model_version"]
            result = response(200, prediction)
        except Exception:
            LOGGER.exception("Inference failed")
            result = response(500, {"error": "Prediction unavailable."})
    LOGGER.info(json.dumps(dict(
        status=result["statusCode"], model_version=version,
        request_id=event.get("requestContext", {}).get("requestId"),
        latency_ms=round((time.perf_counter() - start) * 1000, 2),
    )))
    return result
