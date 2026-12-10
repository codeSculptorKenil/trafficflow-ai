# Deploy TrafficFlow AI on AWS

This guide starts with an AWS account and ends with an invite-only dashboard URL. Run the command blocks from the project directory in a **Mac Terminal or a VS Code terminal using zsh**. Keep one deployment terminal open so its exported variables carry through the steps. Each numbered step includes a checkpoint.

**Stage A, steps 1–7:** Your laptop runs Streamlit and calls the cloud model through a signed HTTPS API. This is a complete inference demo and a good stopping point for the first session.

**Stage B, steps 8–12:** A classmate opens your custom HTTPS address, signs in through Cognito, and uses Streamlit running on ECS Fargate. The dashboard uses its task role to call the same API. The load balancer and task run continuously until removed. The architecture's example for 730 hours is about **US$45.40/month** for one x86 task (0.5 vCPU, 1 GB), the load balancer's base hours and three public IPv4 addresses, before load balancer capacity units, DNS, storage, monitoring, API usage, tax or credits. A weekend demo costs a fraction of a continuous month if you remove the hosting stack afterwards. [Fargate](https://aws.amazon.com/fargate/pricing/) · [Load balancing](https://aws.amazon.com/elasticloadbalancing/pricing/) · [IPv4](https://aws.amazon.com/vpc/pricing/)

## Stage A · Deploy and prove the model API

### 1. Establish team access in the correct account

1. The account owner signs in to the AWS Console. In the account menu, record the **12-digit account ID**. Add MFA to the root user and store recovery details with the owner. Give each teammate their own identity.
2. Choose **N. Virginia (us-east-1)** for **project resources**. Billing is account-wide. An existing IAM Identity Center directory may use another region.
3. If this is a school-managed account, use the supplied portal or lab role. Ask the administrator whether it allows CloudFormation and IAM role creation. If this is your team's own account, use an IAM Identity Center deployment profile. In the account's **organization instance** of Identity Center, create or select your user/group. Under **AWS accounts**, select the project account, assign the group and an approved deployment permission set. An account administrator can set up the organization instance if one does not already exist. Record the access portal **start URL**, **SSO region**, account and role offered to your user.
4. The deployment identity needs CloudFormation and access to provision the resources in the templates: Budgets, S3, Lambda, API Gateway v2, CloudWatch, Logs, SNS, and the IAM roles in Stage A. Stage B adds EC2 networking, ELBv2, ECS, ECR, Cognito and ACM/DNS access. It also needs scoped IAM role creation and passing where the services require it. The identity creating the Cognito-authenticated listener needs cognito-idp:DescribeUserPoolClient. The first ECS/ELB deployment in a new account may require creation of their service-linked roles. A presenter who only calls the deployed API needs `execute-api:Invoke` on the specific route ARN from step 6. The hosted task receives that permission automatically.
5. Review your account plan, available credits and applicable school restrictions in **Billing and Cost Management**. Account-level limits can affect service availability. Keep the project confined to the account you identified above. [Root user guidance](https://docs.aws.amazon.com/IAM/latest/UserGuide/id_root-user.html) · [Assign account access](https://docs.aws.amazon.com/singlesignon/latest/userguide/assignusers.html)

**Checkpoint:** You can sign in individually and see the intended project account and assigned role.

### 2. Open the project and connect the AWS CLI

On this Mac, use the commands below. If a teammate unzipped the project elsewhere, use their own extracted `trafficflow` folder. Install AWS CLI v2 if `aws --version` fails. Python 3.13 and the dashboard dependencies are needed for the local UI and smoke tests.

```sh
# Run these commands from the TrafficFlow repository root.
aws --version
aws configure sso --profile trafficflow
```

At the prompts, enter a session name, your start URL and **your directory's SSO region**, accept the default registration scope, authorize in the browser, select the project account/role, and choose `us-east-1` and `json` as CLI defaults. If you already have a working, authorized profile for this **same account**, substitute that profile in the next block and use its login method. For a course lab that issues temporary credentials, follow its login instructions and supply the session token as directed by the lab.

```sh
export AWS_PROFILE=trafficflow
export AWS_REGION=us-east-1
export AWS_DEFAULT_REGION=us-east-1
export AWS_PAGER=""
aws sso login --profile "$AWS_PROFILE"
aws sts get-caller-identity --query '{Account:Account,Role:Arn}'
```

**Checkpoint:** The returned account ID matches the account menu. This check proves identity. CloudFormation stack events will show any missing deployment permissions. On a previous check the earlier profile lacked CloudFormation access, so verify this account/role before continuing. [AWS CLI installation](https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html) · [SSO configuration](https://docs.aws.amazon.com/cli/latest/userguide/cli-configure-sso.html)

### 3. Set up the local test client and verify the release

```sh
python3.13 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-api.txt -r requirements-dashboard.txt
python -m unittest discover -s tests -v
python -c 'import json; from service.model import predict; print(predict(json.load(open("sample.json"))))'
```

If this same project already has an installed environment, activate that environment instead of creating another one. The trained model is included. **Expected:** eight tests pass, and the sample returns **6,131** with model version `seasonal_residual_fine-96c8640a02be`.

### 4. Create spending alerts and private packaging storage

The following commands **create AWS resources**. Replace the example email with a monitored team address. The separate budget covers actual monthly spend for the entire AWS account and emails when it exceeds US$5 and US$15. Billing notifications can be delayed and spending can continue beyond the thresholds.

```sh
export TRAFFICFLOW_ALERT_EMAIL='replace-with-your-team-email@example.com'
export TRAFFICFLOW_STACK=trafficflow-ai
aws cloudformation deploy --stack-name trafficflow-demo-budget \
  --template-file budget.yaml --parameter-overrides "AlertEmail=$TRAFFICFLOW_ALERT_EMAIL"

aws cloudformation deploy --stack-name trafficflow-packages \
  --template-file infra/packages.yaml

stack_output () {
  aws cloudformation describe-stacks --stack-name "$1" \
    --query "Stacks[0].Outputs[?OutputKey=='$2'].OutputValue | [0]" --output text
}
export TRAFFICFLOW_PACKAGE_BUCKET="$(stack_output trafficflow-packages Bucket)"
echo "$TRAFFICFLOW_PACKAGE_BUCKET"
```

**Checkpoint:** Both stacks show `CREATE_COMPLETE` (or `UPDATE_COMPLETE`) in CloudFormation. **Billing → Budgets** shows the budget. S3 has a private, encrypted, versioned package bucket. The inference stack separately creates a model/data archive.

### 5. Prepare, review and execute the inference stack

```sh
aws lambda get-account-settings --query 'AccountLimit.{Regional:ConcurrentExecutions,Unreserved:UnreservedConcurrentExecutions}'
bash deploy.sh
```

The script runs the tests, builds a Lambda ZIP, uploads it, and prepares a CloudFormation **change set** for `trafficflow-ai`. It stops before execution. The prediction function shares the regional unreserved Lambda capacity with other functions. The API Gateway throttle controls incoming requests, and the Lambda throttling alarm monitors exhausted capacity. [Lambda concurrency](https://docs.aws.amazon.com/lambda/latest/dg/lambda-concurrency.html)

1. Open **CloudFormation → Stacks → trafficflow-ai → Change sets**. A new stack may show `REVIEW_IN_PROGRESS`.
2. Open the change set produced by this run. Check the resource list for the Lambda function and execution role, HTTP API, archive bucket, logs, alarms and SNS topic.
3. Choose **Execute change set**. Wait for the stack to finish creating. If it fails, open **Events**, locate the first failing resource and read its status reason.
4. Check the alert inbox. Confirm the **SNS subscription** for operational alarms.

**Checkpoint:** CloudFormation shows `CREATE_COMPLETE`. The **Outputs** tab contains `Endpoint`, `InvokeResource` and `ArchiveBucket`. The endpoint ends in `/predict`.

### 6. Verify cloud inference and archive the evidence

```sh
export TRAFFICFLOW_ENDPOINT="$(stack_output "$TRAFFICFLOW_STACK" Endpoint)"
export INVOKE_RESOURCE="$(stack_output "$TRAFFICFLOW_STACK" InvokeResource)"
export ALERTS_TOPIC="$(aws cloudformation describe-stack-resource \
  --stack-name "$TRAFFICFLOW_STACK" --logical-resource-id Alerts \
  --query StackResourceDetail.PhysicalResourceId --output text)"
python client.py sample.json
python check_endpoint.py --rate 1 --seconds 10
```

**Expected:** a signed POST returns 6,131 and the release ID from step 3. The checker also tries an invalid signed hour (HTTP 400) and an unsigned request (401/403). Pasting the API address into a browser sends a GET. Use the signed client to demonstrate prediction. If your signed request gets a 403, grant your presenter permission set `execute-api:Invoke` on the exact value of `INVOKE_RESOURCE`, refresh the role session and retry.

Copy the original CSV and approved artifacts to the archive bucket. Use the source file that trained this release. This is the path found on the team's Mac:

```sh
bash archive.sh "$HOME/Downloads/archive-2/Metro_Interstate_Traffic_Volume.csv"
```

**Checkpoint:** The archive bucket contains `releases/seasonal_residual_fine-96c8640a02be/` with the source CSV, compressed model, metrics and replay file. The API reads its model from the Lambda package. Archiving a new model by itself does not promote a new release.

### 7. Use the laptop dashboard with the AWS API

From the terminal that contains the AWS profile and `TRAFFICFLOW_ENDPOINT` variables:

```sh
python -m streamlit run dashboard.py --server.address 127.0.0.1 --server.port 8502
```

Open **http://127.0.0.1:8502** on the same Mac. Port 8502 lets an earlier local-only dashboard continue on 8501. Select **Try a recorded hour**, open **About this estimate** and verify the model version. In **CloudWatch → Logs → /aws/lambda/trafficflow-ai-predict**, confirm a request with the matching version. The dashboard's date/weather changes can produce different counts from `sample.json`.

**Stage A is complete here.** To keep using this terminal for Stage B, press Control+C to stop this local dashboard. The cloud API keeps running. If you use a new terminal, restore the working directory, environment, AWS profile/region, step 4 function, and step 6 outputs.

## Stage B · Publish the shared, signed-in dashboard

### 8. Prepare a hostname and an HTTPS certificate

Choose a lowercase hostname under a domain your team or school controls, for example `traffic.your-school-domain.edu`. Ask the DNS owner for help if they control the zone. You only need this for the shared dashboard.

1. In **AWS Certificate Manager**, confirm the region is **N. Virginia**. Choose **Request a public certificate**, enter the exact hostname, and choose **DNS validation**.
2. Create the ACM validation CNAME in the authoritative DNS zone, using the name and value displayed by ACM. Route 53 offers a creation shortcut for a zone in your account. External DNS also works. Keep the validation record for renewals.
3. Wait for status **Issued** and copy the certificate ARN. Use a standard non-exportable public certificate for the load balancer. The application hostname record you add in step 11 is separate from this validation record. [ACM DNS validation](https://docs.aws.amazon.com/acm/latest/userguide/dns-validation.html)

```sh
export UI_HOST='replace-with-your-actual-hostname'
export CERT_ARN='replace-with-your-issued-acm-certificate-arn'
aws acm describe-certificate --certificate-arn "$CERT_ARN" \
  --query 'Certificate.{Status:Status,Names:SubjectAlternativeNames}'
```

### 9. Build the dashboard image and push it to ECR

Install and start Docker Desktop on the build machine, or use a team Linux machine with Docker Buildx and the same project files and AWS access. This step needs a running Docker engine. Apple Silicon users should keep the explicit `linux/amd64` platform for the template's x86 Fargate task.

```sh
docker info
docker buildx version
export ACCOUNT_ID="$(aws sts get-caller-identity --query Account --output text)"
export REGISTRY="$ACCOUNT_ID.dkr.ecr.$AWS_REGION.amazonaws.com"
export REPO=trafficflow-dashboard
aws ecr create-repository --repository-name "$REPO" \
  --image-tag-mutability IMMUTABLE --image-scanning-configuration scanOnPush=true
```

If that repository already exists in the intended account, use it. Push a release with a unique tag, then resolve the digest. Keep the digest for verification and rollback.

```sh
aws ecr get-login-password --region "$AWS_REGION" | docker login \
  --username AWS --password-stdin "$REGISTRY"
export IMAGE_TAG="demo-$(date -u +%Y%m%d%H%M%S)"
docker buildx build --platform linux/amd64 --target dashboard \
  --tag "$REGISTRY/$REPO:$IMAGE_TAG" --push .
export IMAGE_DIGEST="$(aws ecr describe-images --repository-name "$REPO" \
  --image-ids imageTag="$IMAGE_TAG" --query 'imageDetails[0].imageDigest' --output text)"
export IMAGE_URI="$REGISTRY/$REPO@$IMAGE_DIGEST"
echo "$IMAGE_URI"
```

**Checkpoint:** The ECR repository contains the image. The URI ends in `@sha256:` followed by 64 hexadecimal digits. [ECR push instructions](https://docs.aws.amazon.com/AmazonECR/latest/userguide/docker-push-ecr-image.html)

### 10. Review and create the dashboard stack

**Executing this change set starts the continuously billed frontend.** The template creates a dedicated VPC with two public subnets in distinct availability zones, an internet gateway, an HTTPS Application Load Balancer, an invite-only Cognito user pool, and one Fargate task. It configures the execution role for image pulls and logs, and a task role restricted to the backend prediction route. The task accepts port 8501 only from the load balancer. Public egress lets the dashboard call AWS and optional weather services. This demo uses a single task, so a replacement can briefly interrupt sessions.

```sh
aws cloudformation deploy --stack-name trafficflow-web \
  --template-file infra/dashboard.yaml --capabilities CAPABILITY_IAM \
  --no-execute-changeset --parameter-overrides \
  "Hostname=$UI_HOST" "CertificateArn=$CERT_ARN" "ImageUri=$IMAGE_URI" \
  "PredictionEndpoint=$TRAFFICFLOW_ENDPOINT" "InvokeResource=$INVOKE_RESOURCE" \
  "AlertsTopicArn=$ALERTS_TOPIC"
```

In **CloudFormation → trafficflow-web → Change sets**, review and execute the change set. Watch **Events**. When the stack completes, check **ECS → Clusters → the stack's cluster → Services** for **1 running task**. In **EC2 → Target Groups**, confirm the IP target is **Healthy** on `/_stcore/health`. A WebSocket connection carries Streamlit interactions through the ALB. [Fargate networking](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/fargate-task-networking.html) · [Load balancer sign-in](https://docs.aws.amazon.com/elasticloadbalancing/latest/application/listener-authenticate-users.html)

### 11. Point DNS at the dashboard and invite users

```sh
stack_output trafficflow-web LoadBalancerDns
stack_output trafficflow-web LoadBalancerZone
export POOL_ID="$(stack_output trafficflow-web UserPoolId)"
stack_output trafficflow-web DashboardUrl
```

1. In **Route 53 → Hosted zones → your public zone**, create an **A alias** for the chosen hostname. Choose **Alias to Application and Classic Load Balancer**, region **us-east-1**, and select the stack's load balancer. For external DNS, create a CNAME for the **subdomain** pointing at `LoadBalancerDns`. Point the record at the ALB DNS name, without a scheme or URL path.
2. In **Cognito → User pools**, select the pool matching `POOL_ID`. Go to **Users → Create user**. Enter the intended user's email as their sign-in address, choose the email invitation option and a temporary password that meets the pool policy. Repeat for each approved tester. The app client has OAuth authorization code flow, a client secret, and the exact callback `https://<your-host>/oauth2/idpresponse`.
3. Open the **DashboardUrl** in a private browser window. Confirm it redirects to Cognito. Sign in with an invited user, set a new password when prompted, and load the dashboard. Use the custom hostname to match the certificate and callback.
4. Submit a scenario. Verify the model version. Try the hourly forecast option and confirm its weather-source label. With another private browser session verify that sign-in is required before reaching the UI.

**Checkpoint:** A teammate can open the shared HTTPS URL and get a prediction while your laptop dashboard is stopped. Their Cognito account grants browser access. The server's task role signs the request to the model.

### 12. Capture project evidence and operate the service

From a terminal with the presenter profile, project environment and endpoint configured, run these successively. These commands send real requests to AWS. Start with low rates and inspect the output before increasing the load.

```sh
mkdir -p .build/evidence
set -o pipefail
python check_endpoint.py --rate 1 --seconds 30 | tee .build/evidence/load-1.json
python check_endpoint.py --rate 5 --seconds 30 | tee .build/evidence/load-5.json
python check_endpoint.py --rate 5 --seconds 226 --replay | tee .build/evidence/replay.json
```

The last command covers all **1,127** replay rows. For this release expect MAE about **169.57** and RMSE **248.07** if every row succeeds. Record success fraction, status counts, and client p95. Your targets are **at least 99% successful valid requests** and **p95 at or below 2 seconds** at the agreed load. For the planned five-minute levels, use `--seconds 300`. A separate `--rate 20 --seconds 30` stress check probes throttling near the configured 20 requests/second and burst of 10. Keep a failed run's evidence. For cold starts, check Lambda's initial REPORT line for Init Duration and time a first signed request separately, since the checker warms the function with a smoke call.

**Collect for your presentation:** the two stack statuses, HTTPS sign-in and dashboard screenshot, fixed sample result and model ID, labelled replay JSON, one CloudWatch traffic/latency chart, and budget/alert configuration. For API issues, match request IDs and timestamps in API Gateway access logs and Lambda logs. For UI issues check ECS service events, target health, and the dashboard log group.

## Troubleshooting

| Symptom | First check and corrective action |
| --- | --- |
| Wrong account or expired session | Recheck `aws sts get-caller-identity` and `AWS_PROFILE`. Renew SSO or your lab session, then repeat the failed step. |
| AccessDenied or an IAM capability error | Read the failed action and resource in CloudFormation Events. Ask the account administrator to grant the scoped permission, including appropriate PassRole/service-linked role permissions where applicable. Use CAPABILITY_IAM for the inference and web stacks. |
| Lambda throttles during inference | Check concurrent executions and throttles in the deployment region. Reduce simultaneous requests or request a higher regional concurrency quota if sustained traffic requires it. |
| Stack reached ROLLBACK_COMPLETE on first create | Read the first resource failure. Correct the cause, inspect retained resources and delete only the failed project stack before recreating it. An UPDATE_ROLLBACK_COMPLETE stack can normally be updated in place. |
| Signed client gets 403 | Confirm caller, region, complete HTTPS endpoint including /predict, and the exact execute-api:Invoke ARN in the permission set or task role. |
| ECS cannot pull image or task never starts | Check ECS stopped-task reason, ECR digest/region, task execution role, public route and the linux/amd64 build. Check Fargate account vCPU capacity. |
| Load balancer returns 503 | Look at target group health, dashboard container logs, port 8501, health path and security groups. |
| Sign-in redirects incorrectly or certificate fails | Verify public DNS, the issued ACM certificate's region and name, and the exact lowercase HTTPS Cognito callback. Use the custom hostname. |
| New UI still uses a local model | Start a fresh Streamlit process with TRAFFICFLOW_ENDPOINT exported, then check the model version and the API access logs. |

## Updates, rollback and teardown

**Update:** rebuild and push a new immutable dashboard image, save its digest and rerun step 10 with the new URI. For a model change, generate and test the new release, repeat steps 5 and 6, and keep the previous packaged template, feature code, model version and S3 package key. **Rollback:** deploy the previous packaged backend template and matching model artifact, or update the UI to its earlier digest. Run that release's signed smoke check again.

**When the class demo ends:** remove the application DNS alias/CNAME, then delete **trafficflow-web** in CloudFormation and wait for DELETE_COMPLETE. This removes the continuously billed ALB and Fargate service as well as this stack's user pool and invited users. Reducing task count alone leaves the load balancer charging. Then delete **trafficflow-ai** if the backend is no longer needed. Decide with the team how long to keep its archive, packaging bucket, ECR images, budget and DNS zone. The archive and packaging buckets have retention policies. For permanent removal of versioned S3 data, explicitly review all object versions and delete markers before emptying a bucket. Remove demo-only certificates, repository and package stack when appropriate. A separately registered domain can renew independently. Check Billing after usage data arrives. Keep spend alerts until cleanup is confirmed.
