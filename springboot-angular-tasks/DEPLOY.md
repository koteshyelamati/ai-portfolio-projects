# Deploying the task manager to AWS

One CloudFormation stack ([`deploy/cloudformation.yml`](deploy/cloudformation.yml)) creates
everything except the container registry:

```
                       ┌──────────────── CloudFront (https://dxxxx.cloudfront.net) ───────────────┐
 browser ── HTTPS ──▶  │  /api/*  → no cache, all methods, adds X-Origin-Verify ──┐               │
                       │  /*      → deep-link rewrite function → S3 (origin access control)       │
                       └──────────────────────────────────────────────────────────┼───────────────┘
                                                                                  ▼
                        ALB :80 ── 403 unless X-Origin-Verify matches ──▶ ECS Fargate (tasks-api)
                                                                                  │ 5432
                                                                                  ▼
                                                              RDS PostgreSQL 16 (private, encrypted)
                                                              password in Secrets Manager (RDS-managed)
```

- **Same origin.** The SPA and the API share the CloudFront domain, so the browser never
  makes a cross-origin call. `CORS_ALLOWED_ORIGINS` is still set to the CloudFront URL.
- **Deep links** (`/board/42`) are rewritten to `/index.html` by a CloudFront Function on
  the S3 behaviour only ([`deploy/spa-rewrite.js`](deploy/spa-rewrite.js)). A
  distribution-wide 404 → `index.html` error page would also swallow the API's JSON 404s.
- **Locked-down layers.** Security groups chain ALB → API tasks (8080) → database (5432);
  the ALB only forwards requests carrying CloudFront's secret header; the S3 bucket blocks
  all public access and only this distribution may read it.
- **Secrets.** RDS generates and stores the master password (`ManageMasterUserPassword`);
  ECS injects `DATABASE_USERNAME`/`DATABASE_PASSWORD` from that secret at task start, and
  the execution role can read only that one secret.
- **Safe rollouts.** The target group health check uses Spring's readiness probe, the
  service keeps 100 % healthy capacity during deploys and the circuit breaker rolls back
  a version that never becomes healthy. Flyway migrates on startup and takes a PostgreSQL
  lock, so several tasks starting at once is fine.

The template is checked by `cfn-lint` and 23 pytest checks in CI (`tasks-deploy`
workflow); see [Tests](#tests).

## Prerequisites

- AWS CLI v2 with credentials for the target account, Docker, Node 22
- A VPC with two subnets in different AZs. The default VPC works (public subnets, use
  `AssignPublicIp=ENABLED`). For private subnets the tasks need a NAT gateway or VPC
  endpoints for ECR, CloudWatch Logs and Secrets Manager.

```bash
export AWS_REGION=us-east-1
export STACK=tasks
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
REGISTRY=$ACCOUNT.dkr.ecr.$AWS_REGION.amazonaws.com
```

## 1. Push the API image to ECR

```bash
aws ecr create-repository --repository-name tasks-api \
    --image-scanning-configuration scanOnPush=true          # first time only
aws ecr get-login-password | docker login --username AWS --password-stdin $REGISTRY

TAG=$(git rev-parse --short HEAD)
# The task definition runs on X86_64; --platform matters when building on Apple Silicon.
docker build --platform linux/amd64 -t $REGISTRY/tasks-api:$TAG backend
docker push $REGISTRY/tasks-api:$TAG
```

## 2. Create the stack

```bash
VPC=$(aws ec2 describe-vpcs --filters Name=isDefault,Values=true \
      --query 'Vpcs[0].VpcId' --output text)
SUBNETS=$(aws ec2 describe-subnets --filters Name=vpc-id,Values=$VPC \
      --query 'Subnets[0:2].SubnetId' --output text | tr '\t' ',')

aws cloudformation deploy \
  --stack-name $STACK \
  --template-file deploy/cloudformation.yml \
  --capabilities CAPABILITY_IAM \
  --parameter-overrides \
      VpcId=$VPC PublicSubnetIds=$SUBNETS AppSubnetIds=$SUBNETS AssignPublicIp=ENABLED \
      ApiImage=$REGISTRY/tasks-api:$TAG \
      OriginVerifySecret=$(openssl rand -hex 24)
```

The first run takes roughly 15–20 minutes, mostly RDS and CloudFront. Read the outputs:

```bash
out() { aws cloudformation describe-stacks --stack-name $STACK \
        --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text; }
SITE=$(out SiteUrl); BUCKET=$(out SpaBucketName); DIST=$(out DistributionId)
```

## 3. Upload the SPA

```bash
cd frontend && npm ci && npx ng build && cd ..
# Hashed bundles: cache for a year. index.html and unhashed files: always revalidate.
aws s3 sync frontend/dist/frontend/browser s3://$BUCKET --delete \
    --exclude index.html --exclude favicon.ico \
    --cache-control "public, max-age=31536000, immutable"
aws s3 cp frontend/dist/frontend/browser/index.html  s3://$BUCKET/ --cache-control no-cache
aws s3 cp frontend/dist/frontend/browser/favicon.ico s3://$BUCKET/ --cache-control no-cache
aws cloudfront create-invalidation --distribution-id $DIST --paths /index.html
```

These are the same cache rules the nginx image uses locally.

## 4. Check it

```bash
./scripts/smoke-test.sh "$SITE"      # same end-to-end test as docker compose
curl -s -o /dev/null -w '%{http_code}\n' "http://$(out LoadBalancerDns)/api/tasks"   # 403
```

Then open `$SITE` in a browser.

## Day-2 operations

**New API version** — push a new tag and update only that parameter (the others, including
the NoEcho secret, keep their previous values):

```bash
docker build --platform linux/amd64 -t $REGISTRY/tasks-api:$TAG backend && docker push $REGISTRY/tasks-api:$TAG
aws cloudformation deploy --stack-name $STACK --template-file deploy/cloudformation.yml \
  --capabilities CAPABILITY_IAM --parameter-overrides ApiImage=$REGISTRY/tasks-api:$TAG
```

ECS starts the new task, waits for the ALB readiness check, then drains the old one; a
version that never gets healthy is rolled back automatically. Schema changes ship as a new
Flyway `V<n>__*.sql` in the same image.

**New SPA version** — repeat step 3.

**Logs** — `aws logs tail /ecs/$STACK/api --follow`

**Database password** — RDS can rotate the managed secret; running tasks keep their pool,
and new tasks pick up the new value. Force a refresh with
`aws ecs update-service --cluster $(out ClusterName) --service $(out ApiServiceName) --force-new-deployment`.

## Cost and teardown

With the defaults (one 0.5 vCPU / 1 GB Fargate task, one ALB, `db.t4g.micro` with 20 GB
gp3, PriceClass_100 CloudFront) the always-on parts are Fargate, the ALB and RDS; S3 and
CloudFront are close to free at demo traffic. Private subnets add a NAT gateway, often the
largest single item. Check current prices for your region in the AWS Pricing Calculator.
Set `ApiDesiredCount=0` to stop the API while keeping the data.

```bash
aws s3 rm s3://$BUCKET --recursive
aws cloudformation delete-stack --stack-name $STACK
aws cloudformation wait stack-delete-complete --stack-name $STACK
```

`DeletionPolicy: Snapshot` keeps a final RDS snapshot; delete it from the RDS console (or
`aws rds delete-db-snapshot`) when you no longer need it. Delete the ECR repository
separately.

## Known limitations

- CloudFront → ALB is plain HTTP, gated by the secret header; viewer traffic is HTTPS.
  For end-to-end TLS add a custom domain with an ACM certificate, an HTTPS listener on the
  ALB and `OriginProtocolPolicy: https-only`.
- The ALB sets `X-Forwarded-Proto: http`, so absolute `Location` headers from the API use
  `http://` (the SPA does not use them).
- Single-AZ RDS. Set `MultiAZ: true` on `Database` for a standby in a second AZ.

## Tests

```bash
cd deploy
pip install -r requirements-dev.txt
cfn-lint cloudformation.yml
pytest -q tests        # needs node for the CloudFront Function cases
```

`tests/test_cloudformation.py` pins the decisions above so a later edit can't quietly undo
them: the database and bucket stay private, security groups chain ALB → API → DB, the
ALB refuses requests without the CloudFront header, `/api/*` is uncached and accepts
writes, there are no distribution-wide error pages, credentials come from Secrets Manager
rather than plain environment variables, the inline function matches `spa-rewrite.js`, and
the function rewrites routes but leaves files alone.
