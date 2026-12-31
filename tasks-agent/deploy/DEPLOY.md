# Deploying tasks-agent to AWS

```
browser ──▶ CloudFront ──┬── /chat*, /healthz ──▶ Lambda function URL (RESPONSE_STREAM)
                         │      + X-Origin-Verify      │  Lambda Web Adapter → uvicorn → FastAPI
                         │                             ├──▶ DynamoDB: paused threads (TTL)
                         │                             └──▶ springboot-angular-tasks /api/tasks
                         └── everything else ──▶ S3 (web/dist, through OAC)
```

| File | What it is |
|---|---|
| `template.yaml` | The stack: function, function URL, DynamoDB table, S3 bucket, CloudFront |
| `github-oidc-role.yaml` | One-time setup: zip bucket, the workflow's OIDC role, the CloudFormation execution role |
| `build.sh`, `run.sh` | Builds the Lambda zip (arm64, Python 3.12); `run.sh` is the handler that starts uvicorn |
| `tests/` | Checks that the templates match the app (routes, settings, secret, table, permissions) |
| `../scripts/smoke_test.py` | Health, chat, stream, reject then approve a delete, origin check |
| `../../.github/workflows/tasks-agent-deploy.yml` | Checks on PRs; build, deploy and smoke test on `main` |

## Why it is built this way

- **Streaming.** API Gateway REST APIs buffer the response, so `/chat/stream` would arrive in one
  piece. A function URL in `RESPONSE_STREAM` mode with the
  [Lambda Web Adapter](https://github.com/awslabs/aws-lambda-web-adapter)
  (`AWS_LWA_INVOKE_MODE=response_stream`) passes each server-sent event through as uvicorn
  writes it. The app is the same FastAPI app as locally; no Mangum handler, no second code path.
  CloudFront does not cache or compress `/chat*` (compression would buffer the stream).
- **Paused threads.** Each Lambda instance has its own memory, so a delete paused on one instance
  could not be confirmed on another. `TASKS_AGENT_CHECKPOINT_TABLE` switches the agent to
  `DynamoDBSaver` (`tasks_agent/dynamo_checkpoint.py`): one item per checkpoint and pending
  write, each with an `expires_at` TTL of `PauseTtlSeconds` (15 minutes). DynamoDB removes
  expired items up to a few days late, so the saver ignores them on read and the agent refuses
  to resume a pause older than the TTL (the API answers 404).
- **One origin.** The panel calls relative `/chat/...` paths, so serving it from the same
  distribution means no CORS and no build-time API URL.
- **Function URL access.** The function URL is public (`AuthType: NONE`: CloudFront origin
  access control for Lambda signs requests, but POST bodies would then need a payload hash from
  the browser). Instead CloudFront adds `X-Origin-Verify` with a 32+ character secret and the
  app answers 403 to any request without it, except `/healthz` (the adapter's readiness check).
  It is the same pattern the springboot-angular-tasks stack uses for its ALB.
- **Cost cap.** `ReservedConcurrency` (default 5) bounds how many requests run at once, so a
  burst of traffic, or of LLM calls, can't scale without limit.
- **Model.** `LlmProvider=offline` (default) runs the rule-based model: no key, no per-request
  cost, and the same answers as the eval. `openai` needs a Secrets Manager secret with the key
  (`OpenAiApiKeySecretArn`); the function reads it at start-up, so the key is never in the
  function's environment or the template.

## One-time setup

1. Deploy springboot-angular-tasks first (see [`../../springboot-angular-tasks/DEPLOY.md`](../../springboot-angular-tasks/DEPLOY.md)).
   The workflow reads its `SiteUrl` output and the agent calls `<SiteUrl>/api/tasks`.
2. Create the roles and the zip bucket:

   ```bash
   aws cloudformation deploy --stack-name tasks-agent-github \
     --template-file tasks-agent/deploy/github-oidc-role.yaml --capabilities CAPABILITY_IAM \
     --parameter-overrides ExistingOidcProviderArn=<arn, if another project's role stack made it>
   aws cloudformation describe-stacks --stack-name tasks-agent-github --query 'Stacks[0].Outputs'
   ```

3. In the repository settings, create the `tasks-agent-production` environment and set:

   | Kind | Name | Value |
   |---|---|---|
   | Variable | `TASKS_AGENT_DEPLOY_ROLE_ARN` | `DeployRoleArn` output |
   | Variable | `TASKS_AGENT_EXECUTION_ROLE_ARN` | `ExecutionRoleArn` output |
   | Variable | `TASKS_AGENT_ARTIFACT_BUCKET` | `ArtifactBucket` output |
   | Variable (optional) | `TASKS_AGENT_AWS_REGION` | default `eu-west-1` |
   | Variable (optional) | `TASKS_AGENT_LLM`, `TASKS_AGENT_OPENAI_SECRET_ARN` | `openai` and the secret's ARN |
   | Secret | `TASKS_AGENT_ORIGIN_SECRET` | `openssl rand -hex 32` |

4. Push to `main` (or run the workflow by hand). It builds the zip, uploads it as
   `tasks-agent/<sha>.zip`, deploys the stack, uploads `web/dist`, invalidates `index.html` and
   runs the smoke test: the function URL must answer 403 without the header, and the site must
   pass health, chat, streaming and the confirm flow. The confirm checks create one task
   ("Smoke test <tag>"), reject its delete, then approve it, so the board ends as it started.

Until `TASKS_AGENT_DEPLOY_ROLE_ARN` is set, the deploy job is skipped with a notice and only
the checks run.

## By hand

```bash
cd tasks-agent
deploy/build.sh dist/agent.zip
aws s3 cp dist/agent.zip s3://<bucket>/tasks-agent/manual-1.zip
aws cloudformation deploy --stack-name tasks-agent --template-file deploy/template.yaml \
  --capabilities CAPABILITY_IAM --parameter-overrides \
  TasksApiUrl=https://<tasks-site>.cloudfront.net CodeBucket=<bucket> \
  CodeKey=tasks-agent/manual-1.zip OriginVerifySecret=$(openssl rand -hex 32)
(cd web && npm ci && npm run build && aws s3 sync dist s3://<WebBucketName> --delete)
python scripts/smoke_test.py https://<SiteUrl>
```

## Checks

```bash
cd tasks-agent/deploy
pip install -r requirements-dev.txt
cfn-lint template.yaml github-oidc-role.yaml
python -m pytest           # 16 checks
```

The tests read the app's code, so they fail when the two drift: every API route must have a
CloudFront behaviour to the function (or it would be served from S3), every path the panel calls
must be routed, every `TASKS_*` variable on the function must be one the app reads, the secret
CloudFront sends must be the one the app checks, the table's keys and TTL attribute must be the
saver's, the function role must allow exactly the DynamoDB calls the saver makes, and the
execution role must be able to create every resource type in the template.

The `tasks-agent` workflow also builds the zip for x86_64, starts it with `run.sh` and runs the
smoke test against it, so a missing dependency or a broken handler fails in CI.

## Limits

- A function URL invocation streams for up to the function timeout (60 s), which is also
  CloudFront's origin read timeout here. A turn of the offline model takes milliseconds; an LLM
  turn with several tool calls fits easily.
- Two confirms of one thread that land on different instances at the same moment could both run
  the delete; within an instance they are serialized. The DynamoDB saver could close that with a
  conditional write on the resume, which is not needed at this traffic.
- Not run against a real AWS account from here: no credentials in this environment. The
  templates pass cfn-lint and the checks above, and the zip was started locally with `run.sh`.
