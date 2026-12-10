#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
region="${AWS_REGION:-us-east-1}"
stack="${TRAFFICFLOW_STACK:-trafficflow-ai}"
dataset="${1:?Pass the original CSV path}"
python3 -B - "$dataset" <<'PY'
import hashlib, json, sys
from pathlib import Path
assert hashlib.sha256(Path(sys.argv[1]).read_bytes()).hexdigest() == json.loads(Path("metrics.json").read_text())["dataset_sha256"], "Dataset differs from training input"
PY
bucket="$(aws cloudformation describe-stacks --region "$region" --stack-name "$stack" \
  --query 'Stacks[0].Outputs[?OutputKey==`ArchiveBucket`].OutputValue | [0]' --output text)"
version="$(python3 -c 'import json; print(json.load(open("metrics.json"))["model_version"])')"
aws s3 cp "$dataset" "s3://$bucket/releases/$version/source.csv" --region "$region" --only-show-errors
for file in service/model.json.gz metrics.json historical_replay.csv; do
  aws s3 cp "$file" "s3://$bucket/releases/$version/${file##*/}" --region "$region" --only-show-errors
done
