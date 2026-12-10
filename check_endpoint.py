"""Measure signed prediction latency, HTTP failures, and historical replay error."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import csv
import json
import math
import os
from pathlib import Path
import statistics
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from client import local_predict, remote_predict
from service.model import LIMITS, predict

ROOT = Path(__file__).resolve().parent


def request(send, endpoint, payload):
    start = time.perf_counter()
    try:
        prediction = send(endpoint, payload)
    except HTTPError as error:
        return error.code, time.perf_counter() - start, None
    except (TimeoutError, OSError):
        return "transport_error", time.perf_counter() - start, None
    return 200, time.perf_counter() - start, prediction


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rate", type=int, choices=(1, 5, 20), default=1)
    parser.add_argument("--seconds", type=int, choices=range(1, 301), default=20, metavar="1-300")
    parser.add_argument("--replay", action="store_true", help="Use later observed hours as payloads.")
    parser.add_argument("--local", action="store_true", help="Use the FastAPI service.")
    args = parser.parse_args()
    send = local_predict if args.local else remote_predict
    endpoint = (os.getenv("TRAFFICFLOW_LOCAL_API", "http://127.0.0.1:8000/predict")
                if args.local else os.environ["TRAFFICFLOW_ENDPOINT"])
    sample = json.loads((ROOT / "sample.json").read_text())
    good, _, remote = request(send, endpoint, sample)
    if good != 200 or remote != predict(sample):
        raise SystemExit("Smoke check failed or local and remote releases differ.")
    bad, _, _ = request(send, endpoint, sample | {"hour": 24})
    if bad != 400:
        raise SystemExit("Expected HTTP 400 for an invalid request.")
    if not args.local:
        try:
            with urlopen(Request(endpoint, data=b"{}", method="POST"), timeout=8):
                raise SystemExit("Unsigned request unexpectedly succeeded.")
        except HTTPError as error:
            if error.code not in (401, 403):
                raise
    scenarios = [(sample, None)]
    if args.replay:
        scenarios = []
        with (ROOT / "historical_replay.csv").open() as replay:
            for record in csv.DictReader(replay):
                target = float(record.pop("traffic_volume"))
                record.pop("prediction")
                record["hour"] = int(record["hour"])
                for key in LIMITS:
                    record[key] = float(record[key])
                scenarios.append((record, target))
    count = args.rate * args.seconds
    if args.replay:
        count = min(count, len(scenarios))
    jobs = []
    with ThreadPoolExecutor(max_workers=32) as pool:
        start = time.monotonic()
        for i in range(count):
            delay = start + i / args.rate - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            payload, target = scenarios[i % len(scenarios)]
            jobs.append((target, pool.submit(request, send, endpoint, payload)))
    results = [(target, *job.result()) for target, job in jobs]
    counts = Counter(str(status) for _, status, _, _ in results)
    latencies = sorted(elapsed for _, status, elapsed, _ in results if status == 200)
    errors = [out["predicted_vehicles_per_hour"] - target for target, status, _, out in results
              if target is not None and status == 200]
    p95 = latencies[math.ceil(.95 * len(latencies)) - 1] if latencies else None
    output = dict(requests=count, statuses=counts, success_fraction=len(latencies) / count, p95_seconds=p95)
    if errors:
        output.update(replay_count=len(errors), replay_mae=statistics.mean(map(abs, errors)),
                      replay_rmse=math.sqrt(statistics.mean(value ** 2 for value in errors)))
    print(json.dumps(output, indent=2))
    if not latencies or len(latencies) / count < .99 or p95 > 2:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
