#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
: "${TRAFFICFLOW_PACKAGE_BUCKET:?Set an existing private packaging bucket in the deployment region}"
: "${TRAFFICFLOW_ALERT_EMAIL:?Set the CloudWatch alarm subscription email}"
region="${AWS_REGION:-us-east-1}"
stack="${TRAFFICFLOW_STACK:-trafficflow-ai}"
python3 -B -m unittest discover -s tests
mkdir -p .build/lambda/service
cp service/__init__.py service/handler.py service/model.py service/model.json.gz .build/lambda/service/
aws cloudformation package --region "$region" --template-file template.yaml \
  --s3-bucket "$TRAFFICFLOW_PACKAGE_BUCKET" --s3-prefix "$stack" --output-template-file .build/packaged.yaml
# Prepare an inspectable change set. Execute explicitly after checking account and budget.
aws cloudformation deploy --region "$region" --template-file .build/packaged.yaml \
  --stack-name "$stack" --capabilities CAPABILITY_IAM --no-execute-changeset \
  --parameter-overrides "AlertEmail=$TRAFFICFLOW_ALERT_EMAIL"
