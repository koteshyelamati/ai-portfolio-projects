# Deploying the metrics dashboard

Two CloudFormation stacks, deployed by GitHub Actions through an OIDC role:

| Stack | Template | Contents |
|---|---|---|
| `metrics-dashboard-web` | [`frontend-hosting.yaml`](frontend-hosting.yaml) | Private S3 bucket, CloudFront with Origin Access Control, SPA fallback, HSTS/CSP headers |
| `metrics-dashboard-api` | [`../backend/template.yaml`](../backend/template.yaml) | HTTP API, ingest/query Lambdas, DynamoDB table (SAM) |

```
GitHub Actions ──OIDC──▶ DeployRole ──▶ web stack ──(CloudFront URL)──▶ api stack (AllowedOrigin)
                                      └─▶ npm run build (VITE_API_URL=ApiUrl) ──▶ s3 sync ──▶ invalidate /index.html
```

## One-time setup

1. **Deploy the role** (needs admin once; everything after runs without stored keys):

   ```bash
   aws cloudformation deploy --stack-name metrics-dashboard-github-oidc \
     --template-file deploy/github-oidc-role.yaml --capabilities CAPABILITY_IAM
   # Account already has the GitHub OIDC provider?
   #   --parameter-overrides ExistingOidcProviderArn=arn:aws:iam::<account>:oidc-provider/token.actions.githubusercontent.com
   ```

2. **Create the GitHub environment** `dashboard-production` (Settings → Environments). Add
   required reviewers or restrict it to `main` if you want a manual gate; the role trusts
   only tokens whose subject is `repo:<owner>/<repo>:environment:dashboard-production`,
   so jobs from other branches, PRs and forks can't assume it.

3. **Set repository variables** (Settings → Secrets and variables → Actions → Variables) from
   the role stack's outputs — these are not secrets:

   | Variable | Value |
   |---|---|
   | `DASHBOARD_DEPLOY_ROLE_ARN` | `DeployRoleArn` output |
   | `DASHBOARD_ARTIFACT_BUCKET` | `ArtifactBucketName` output |
   | `DASHBOARD_AWS_REGION` | optional, default `eu-west-1` |

Until `DASHBOARD_DEPLOY_ROLE_ARN` is set the deploy job is skipped with a notice; template
checks still run on every PR.

## What a deploy does

1. `aws cloudformation deploy` the hosting stack → bucket, distribution id, `https://<id>.cloudfront.net`
2. `sam build && sam deploy` the API with `AllowedOrigin` set to that URL (CORS)
3. `npm ci && npm run build` with `VITE_API_URL` = the API's `ApiUrl` output
4. `s3 sync`: `assets/` with `max-age=31536000, immutable` (file names are content hashes),
   everything else with `no-cache`; invalidate `/index.html` only
5. Smoke test: unsigned `POST /events` must get **403** (IAM authorizer), a SigV4-signed
   `python -m metrics_client` send must succeed and show up in `GET /metrics`, the site
   and a deep link must return 200

The workflow's `concurrency` never cancels a running deploy, so a CloudFormation update
can't be interrupted halfway.

## Role permissions

The role can only touch resources named after the stack prefix (`metrics-dashboard-*`):
its stacks, Lambda functions, function roles (and `iam:PassRole` only to Lambda), the
DynamoDB table and the site bucket. API Gateway v2, CloudFront and CloudWatch Logs
delivery ARNs use generated ids, so those statements can't be narrowed by name. The only
data-plane permission is `execute-api:Invoke` on `POST /events`, for the smoke test.
`tests/test_deploy.py` pins these decisions.

## Producers

Grant producers `execute-api:Invoke` on `arn:aws:execute-api:<region>:<account>:<api-id>/<stage>/POST/events`
and send with [`metrics_client`](../producer/) — see its README for the full policy.

## Costs and teardown

Pay-per-request DynamoDB, Lambda and HTTP API; CloudFront `PriceClass_100`. With no traffic
the stacks cost close to nothing. The table and its data are retained on stack deletion
(`DeletionPolicy: Retain`); delete the table separately if you mean to. Empty the site
bucket (all versions) before deleting the web stack.

```bash
aws cloudformation delete-stack --stack-name metrics-dashboard-api
aws cloudformation delete-stack --stack-name metrics-dashboard-web
```

## Check locally

```bash
cd deploy && python -m venv .venv && . .venv/bin/activate && pip install -r requirements-dev.txt
cfn-lint *.yaml && python -m pytest -q
```
