"""SigV4 client shared by the dashboard and AWS smoke test."""
import argparse
import json
import os
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

def remote_predict(endpoint, payload):
    url = urlsplit(endpoint)
    host = (url.hostname or "").split(".")
    if (url.scheme != "https" or url.username or url.password or url.port
            or len(host) != 5 or host[1] != "execute-api" or host[3:] != ["amazonaws", "com"]
            or url.path != "/predict" or url.query or url.fragment):
        raise ValueError("Expected the stack HTTPS execute-api /predict endpoint.")
    import botocore.session
    from botocore.auth import SigV4Auth
    from botocore.awsrequest import AWSRequest

    credentials = botocore.session.get_session().get_credentials()
    if credentials is None:
        raise RuntimeError("Configure AWS credentials with execute-api:Invoke access.")
    body = json.dumps(payload, allow_nan=False).encode()
    request = AWSRequest(method="POST", url=endpoint, data=body, headers={"Content-Type": "application/json"})
    SigV4Auth(credentials.get_frozen_credentials(), "execute-api", host[2]).add_auth(request)
    with urlopen(Request(endpoint, data=body, headers=dict(request.headers), method="POST"), timeout=8) as reply:
        return json.load(reply)


def local_predict(endpoint, payload):
    body = json.dumps(payload, allow_nan=False).encode()
    request = Request(endpoint, data=body, headers={"Content-Type": "application/json"}, method="POST")
    with urlopen(request, timeout=8) as reply:
        return json.load(reply)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("payload", type=Path)
    args = parser.parse_args()
    print(json.dumps(remote_predict(os.environ["TRAFFICFLOW_ENDPOINT"], json.loads(args.payload.read_text())), indent=2))
