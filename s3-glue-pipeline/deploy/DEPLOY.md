# Deploying the orders pipeline

One CloudFormation stack ([`template.yaml`](template.yaml)), deployed by the
`s3-glue-pipeline-deploy` GitHub Actions workflow through an OIDC role, so no AWS keys are
stored in GitHub.

```
GitHub Actions ──OIDC──▶ DeployRole ──change set (--role-arn)──▶ CloudFormation ──ExecutionRole──▶ buckets, Glue jobs, catalog, SNS, …
                    └─▶ python -m build ──▶ s3 cp wheel + glue/*.py ──▶ artifacts bucket
```

## One-time setup

1. **Deploy the roles** (needs admin once):

   ```bash
   aws cloudformation deploy --stack-name orders-pipeline-github-oidc \
     --template-file deploy/github-oidc-role.yaml --capabilities CAPABILITY_IAM
   # Account already has the GitHub OIDC provider (e.g. from the dashboard's role stack)?
   #   --parameter-overrides ExistingOidcProviderArn=arn:aws:iam::<account>:oidc-provider/token.actions.githubusercontent.com
   ```

2. **Create the GitHub environment** `pipeline-production` (Settings → Environments). Add
   required reviewers or restrict it to `main` for a manual gate. The role trusts only
   tokens whose subject is `repo:<owner>/<repo>:environment:pipeline-production`, so jobs
   from other branches, pull requests and forks can't assume it.

3. **Set repository variables** (Settings → Secrets and variables → Actions → Variables) —
   none of these are secrets:

   | Variable | Value |
   |---|---|
   | `PIPELINE_DEPLOY_ROLE_ARN` | `DeployRoleArn` output |
   | `PIPELINE_EXECUTION_ROLE_ARN` | `ExecutionRoleArn` output |
   | `PIPELINE_AWS_REGION` | optional, default `eu-west-1` |
   | `PIPELINE_PROJECT_NAME` | optional, default `orders-pipeline` (also the stack name) |
   | `PIPELINE_ENABLE_SPARK_JOB` | optional, `true` to create the Glue Spark job |
   | `PIPELINE_ALARM_EMAIL` | optional, address for failure emails (confirm the SNS mail) |

Until `PIPELINE_DEPLOY_ROLE_ARN` is set the deploy job is skipped with a notice; `cfn-lint`
and the template tests still run on every pull request that touches `deploy/`.

## What a deploy does

1. `aws cloudformation deploy` with `--role-arn` = the execution role: CloudFormation
   creates or updates the resources with that role's permissions, not the workflow's
2. `python -m build --wheel`, then uploads the wheel to `artifacts/` and both Glue entry
   scripts to `glue/` in the stack's artifacts bucket (the jobs pick them up on their next
   run; nothing is restarted)
3. Smoke test: reads the curate job's `ScriptLocation` back and checks it is byte-for-byte
   the script just uploaded

The workflow's `concurrency` never cancels a running deploy, so a CloudFormation update
can't be interrupted halfway. The first deploy of a new account uploads the code after
the stack exists; the scheduled trigger first fires at 02:17 UTC, so there is time.

## Role permissions

- **DeployRole** (assumed by the workflow): change-set actions on the `orders-pipeline`
  stack only, `iam:PassRole` of the execution role to `cloudformation.amazonaws.com` only,
  `s3:PutObject`/`GetObject` under `artifacts/` and `glue/` of the artifacts bucket, and
  `glue:GetJob` for the smoke test. It can't create anything by itself.
- **ExecutionRole** (assumed by CloudFormation): create/update/delete for the resources the
  template declares, each scoped to the project name — buckets `orders-pipeline-*`, Glue
  jobs and triggers `orders-pipeline-*`, the `orders_pipeline` database and its tables,
  IAM roles `orders-pipeline-*` (passed to Glue only), the job log group, the failure topic
  and rule, and the checks workgroup. No wildcard actions.

`tests/test_deploy_role.py` pins these decisions and the workflow's conditions.

## Running a day by hand

```bash
aws s3 cp sample-data/orders/ s3://<raw-bucket>/orders/ --recursive
aws glue start-job-run --job-name orders-pipeline-curate-orders \
  --arguments '{"--raw_prefix":"orders/ingest_date=2026-12-24/"}'
# A big day on the Spark job instead (EnableSparkJob=true):
aws glue start-job-run --job-name orders-pipeline-curate-orders-spark \
  --arguments '{"--raw_prefix":"orders/ingest_date=2026-12-24/"}'
python -m pipeline.athena_check --curated-bucket <curated-bucket> --run-id <run id from the manifest> \
  --database orders_pipeline --workgroup orders-pipeline-checks
```

Run one job per table at a time: both read-modify-write partitions. The Spark job doesn't
maintain the order index, so after Spark runs and before the shell job takes over again,
rebuild it: `python -m pipeline.order_index --curated-bucket <curated-bucket>`.

## Costs and teardown

The Python shell job uses 1 DPU for a few minutes a day; the Spark job (off by default)
bills G.1X workers per second while it runs. S3, the catalog and Athena are pay-per-use;
the checks workgroup cuts queries off at 1 GiB scanned.

Empty the three buckets (all versions; the curated and artifacts buckets are versioned)
before deleting the stack, then delete the role stack:

```bash
aws cloudformation delete-stack --stack-name orders-pipeline
aws cloudformation delete-stack --stack-name orders-pipeline-github-oidc
```
