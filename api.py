"""FastAPI service for local or containerized use."""
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import Response
from starlette.concurrency import run_in_threadpool

from service.handler import lambda_handler, response
from service.model import DEFAULTS, LIMITS, WEATHER, load


@asynccontextmanager
async def lifespan(app):
    load()
    yield


app = FastAPI(
    title="TrafficFlow AI API",
    description="Historical weather-scenario estimates for westbound I-94 at ATR 301.",
    version="1.0.0",
    lifespan=lifespan,
)

PROPERTIES = {
    "date": {"type": "string", "format": "date", "description": "Date in the dataset's local time basis."},
    "hour": {"type": "integer", "minimum": 0, "maximum": 23},
    **{key: {"type": "number", "minimum": low, "maximum": high} for key, (low, high) in LIMITS.items()},
    "weather_main": {"type": "string", "enum": list(WEATHER)},
    "holiday": {"type": "string", "minLength": 1, "maxLength": 80},
}
for key, value in DEFAULTS.items():
    PROPERTIES[key]["default"] = value


def as_http(result):
    return Response(result["body"], status_code=result["statusCode"], headers=result["headers"])


@app.get("/healthz")
def health():
    return {"status": "ready", "model_version": load()["version"]}


@app.post(
    "/predict",
    openapi_extra={"requestBody": {"required": True, "content": {"application/json": {"schema": {
        "type": "object", "required": ["date", "hour", "temp_c"], "additionalProperties": False,
        "properties": PROPERTIES,
    }}}}},
    responses={400: {"description": "Invalid scenario"}, 413: {"description": "Payload exceeds 8 KB"},
               415: {"description": "Content type is not JSON"}, 500: {"description": "Inference unavailable"}},
)
async def prediction(request: Request):
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type != "application/json":
        return as_http(response(415, {"error": "Send Content-Type: application/json."}))
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > 8192:
            return as_http(response(413, {"error": "Send a JSON body of at most 8 KB."}))
        body.extend(chunk)
    try:
        text = body.decode("utf-8")
    except UnicodeDecodeError:
        return as_http(response(400, {"error": "Body must be UTF-8 JSON."}))
    result = await run_in_threadpool(lambda_handler, {"routeKey": "POST /predict", "body": text}, None)
    return as_http(result)
