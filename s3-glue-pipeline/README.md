# s3-glue-pipeline

A batch data pipeline for order data on AWS: raw CSV files land in S3, an AWS Glue
Python shell job validates them, quarantines bad rows with reasons, keeps the latest
version of each order and upserts it into daily Parquet partitions that Athena can
query straight away through a Glue Data Catalog table with partition projection.

```mermaid
flowchart LR
    P[Producers] -->|CSV / CSV.gz| R[(S3 raw<br/>orders/ingest_date=YYYY-MM-DD/)]
    T[Glue trigger<br/>daily] --> J[Glue Python shell job<br/>pipeline.job]
    R --> J
    J -->|Parquet, upsert| C[(S3 curated<br/>curated/orders/dt=YYYY-MM-DD/)]
    J -->|JSON Lines + reasons| Q[(quarantine/orders/run_id=…/)]
    J -->|run manifest + quality| M[(_manifests/orders/…json)]
    J <-->|order_id → dt| I[(_index/orders/shard=XX.json)]
    C --> G[Glue Data Catalog<br/>partition projection] --> A[Athena]
    M -.row counts.-> K[pipeline.athena_check] --> A
    J -.FAILED / TIMEOUT.-> E[EventBridge] --> S[SNS email]
```

## What a run does

1. Lists every `.csv` / `.csv.gz` object under the raw prefix (paginated, key order);
   other files such as `_SUCCESS` markers are ignored.
2. Parses each file (UTF-8 with or without a BOM, CRLF, columns in any order, extra
   columns ignored) and validates each row:
   - `order_id`, `customer_id`: required, letters/digits/`-`/`_`
   - `order_ts`, `updated_at`: ISO 8601 **with** a time zone, stored in UTC — naive
     timestamps are rejected because guessing a zone would put orders in the wrong day
   - `status`: one of `placed paid shipped delivered cancelled returned` (case-insensitive)
   - `currency`: 3-letter code, `country`: optional 2-letter code (upper-cased)
   - `amount`: non-negative, at most 2 decimal places, fits `decimal(12,2)`
   - `updated_at` may not be before `order_ts`

   A row gets **every** reason that applies, not just the first. A file without the
   required header is rejected as a whole.
3. Writes rejects to `quarantine/orders/run_id=<id>/rejects.jsonl`
   (`source_key`, `line`, `reasons`, `raw`).
4. **Stops before touching curated data** when the share of rejected rows is above
   `max_reject_ratio` (default 10%) — a wrong file shouldn't half-load. The run fails, so
   the EventBridge rule emails the failure topic.
5. Keeps one row per `order_id` (latest `updated_at`; on a tie, the later file/line),
   groups by `order_ts` UTC date and, for each affected `dt=` partition, merges into
   what is already there:
   - a newer version replaces the stored row; an older one never does
   - an unchanged re-send keeps the stored row and its lineage (`source_key`,
     `source_line`, `run_id`)
   - a partition that only received unchanged re-sends is not rewritten at all
   - an order whose corrected `order_ts` falls on another day **moves**: the newer
     version goes into the new day and the stored copy is taken out of the old one (a
     partition left empty is deleted); an older version for another day is ignored.
     See [Order index](#order-index).
6. Writes each changed partition as one snappy Parquet file `part-<run_id>.parquet`, then
   deletes the files it replaced (the new file goes in first, so a partition is never
   empty).
7. Saves the changed shards of the order index (after the partitions).
8. Writes a manifest to `_manifests/orders/<run_id>.json`: status (`succeeded`,
   `no_input`, `failed_reject_threshold`), input keys, valid/rejected counts, reject ratio,
   duplicates dropped, orders moved, stale versions ignored, rows per rewritten partition,
   unchanged partitions, written and replaced keys, index shards written, and a
   **quality** summary of the versions it accepted:

   ```json
   "quality": {
     "orders": 6,
     "by_status": {"cancelled": 1, "paid": 3, "placed": 1, "shipped": 1},
     "by_currency": {"EUR": 2, "USD": 4},
     "amount_by_currency": {"EUR": "88.00", "USD": "75.48"},
     "rejects_by_column": {}
   }
   ```

   Totals are per currency and exact decimal strings; each reject counts once per column
   it failed on, so `{"order_ts": 2, "amount": 1}` says what went wrong at a glance. A
   failed run's manifest has the reject counts too.

Rerunning a run on the same input changes nothing, so a failed or doubtful run can
simply be rerun.

## Order index

To find the stored copy of an order that moves to another day without scanning every
partition, the job keeps an `order_id → dt` index in the curated bucket:
`_index/orders/shard=00.json` … `shard=ff.json`, the shard being the first two hex digits
of the SHA-1 of the id. A run reads only the shards of its orders and rewrites only those
that changed.

The index is a hint, not the source of truth: before taking an order out of its old
partition the job reads that partition and compares versions with the same rules as the
upsert. Partitions are written first and the index last, so if a run stops in between, the
index still points at the old day, nothing is found there, and a rerun finishes the job
(covered by a test that stops a run at that point).

For data written before the index existed, or if it is lost, rebuild it from the
partitions. An order found in more than one partition is indexed where its newest version
is; `--remove-duplicates` also takes the older copies out:

```bash
python -m pipeline.order_index --curated-bucket CURATED [--remove-duplicates]
# {"orders": 15, "shards": 15, "duplicates": 0, "partitions_rewritten": 0}
```

## Check a run in Athena

`pipeline.athena_check` reads a run's manifest, runs

```sql
SELECT dt, count(*) AS row_count FROM "orders_pipeline"."orders"
WHERE dt IN ('2026-12-24', '2026-12-25') GROUP BY dt
```

and compares the counts with the manifest's rows per partition (a partition the run
emptied should have 0). A mismatch means the catalog table, the projection or the files
disagree with what the job wrote — or a later run has changed those partitions, so check
the newest run.

```bash
python -m pipeline.athena_check --curated-bucket CURATED --run-id RUN_ID \
  --database orders_pipeline --workgroup orders-pipeline-checks
```

Exit codes: 0 counts match, 1 mismatch (the JSON report lists expected/actual per `dt`),
2 nothing to check (a failed run, no partitions rewritten), missing manifest, or the query
failed / timed out (it is stopped after `--timeout` seconds). Database, table and `dt`
values are validated before they go into the SQL. The stack's `…-checks` workgroup keeps
results encrypted in the artifacts bucket for 7 days and cuts queries off at 1 GiB
scanned; the check runs with your credentials, the job role has no Athena access.

## The Spark job (large days)

`pipeline/spark_job.py` is the same job on Spark, for Glue 5.0 (Spark 3.5), created when the
stack's `EnableSparkJob` is `true` (`glue/orders_spark_job.py` takes the same arguments).

- Files are parsed **on the executors with `transform.parse_csv`**, so validation and reject
  reasons are exactly the shell job's.
- The latest version per order is a window over `updated_at`, then file and line; the
  upsert tie rules (newer wins; on a tie, the incoming row only if it differs) are a join
  against the stored rows.
- Instead of the order index it joins with the whole curated table (Parquet reads only the
  needed columns), so moves between days are handled too.
- Only changed `dt=` partitions are rewritten (dynamic partition overwrite, one file per
  partition, `TIMESTAMP_MICROS` so the files have the shell job's Arrow schema); a
  partition whose last order moved away is deleted. The reject guard runs before any
  curated write; rejects go to `quarantine/orders/run_id=<id>/` as JSON Lines; the manifest,
  including the quality summary, is the shell job's.

`tests/test_spark_job.py` runs both jobs on the same input — the sample days, reruns, tie
breaks, duplicates, stale and real moves, emptied partitions, the reject threshold with a
gzip file, no input — and asserts that the curated rows and the manifests' counts are
identical, and that the shell job can read what the Spark job wrote. Run one job per table
at a time; the Spark job doesn't update the order index, so rebuild it before switching back.

## Curated schema

| Column | Parquet | Glue / Athena |
|---|---|---|
| order_id, customer_id, status, currency | string | string |
| order_ts, updated_at | timestamp(us, UTC) | timestamp |
| amount | decimal128(12, 2) | decimal(12,2) |
| country | string (nullable) | string |
| source_key, source_line, run_id | string, int32, string | lineage |
| `dt` | partition in the key (`dt=YYYY-MM-DD`) | partition column |

```sql
SELECT dt, status, count(*) AS orders, sum(amount) AS revenue
FROM orders_pipeline.orders
WHERE dt BETWEEN '2026-12-01' AND '2026-12-31' AND currency = 'USD'
GROUP BY dt, status ORDER BY dt;
```

## Run it locally

```bash
cd s3-glue-pipeline
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt

python -m pytest -q        # 87 tests, S3 mocked with moto (the 7 Spark ones skip without pyspark)
pip install -r requirements-spark.txt   # optional: PySpark 3.5 (needs Java 17+) for the Spark job tests
python scripts/demo.py     # end-to-end run over sample-data/ on an in-process S3
```

`scripts/demo.py` loads two days of sample files. Day 1 has a duplicate update and three
bad rows (naive timestamp, unknown status, negative amount); day 2 ships one order,
cancels another, adds new ones, re-sends one unchanged row and corrects A-1015's
`order_ts` from 23:59:59 on the 24th to just after midnight, so it moves to the 25th:

```text
== ingest 2026-12-24   rows_valid 14, rows_rejected 3, duplicates_dropped 1
   rejected batch-001.csv:7: order_ts: timestamp has no time zone: '2026-12-24T12:00:00'
   rejected batch-001.csv:8: status: unknown 'refunded'
   rejected batch-002.csv:5: amount: amount is negative
== ingest 2026-12-25   orders_moved 1, partitions {"2026-12-24": 11, "2026-12-25": 4}
curated/orders/dt=2026-12-24/part-demo-2026-12-25.parquet
   A-1001  shipped      42.50 USD  demo-2026-12-25
   A-1002  paid         18.00 EUR  demo-2026-12-24   ← unchanged re-send kept its lineage
   ...
curated/orders/dt=2026-12-25/part-demo-2026-12-25.parquet
   A-1015  paid          5.00 USD  demo-2026-12-25   ← moved from the 24th
   ...
```

The job CLI takes the same arguments as the Glue job and works against any S3 endpoint:

```bash
python -m pipeline.job --raw-bucket RAW --raw-prefix 'orders/ingest_date={yesterday}/' \
  --curated-bucket CURATED [--max-reject-ratio 0.1] [--run-id ID] [--endpoint-url http://localhost:4566]
```

`{today}` / `{yesterday}` are filled with UTC dates, so the scheduled trigger can pass a
fixed argument. Exit codes: 0 succeeded (or nothing to read), 1 reject threshold, 2 bad
arguments.

## Deploy to AWS

The `s3-glue-pipeline-deploy` workflow deploys `main` through a GitHub OIDC role once
`PIPELINE_DEPLOY_ROLE_ARN` is set — see [deploy/DEPLOY.md](deploy/DEPLOY.md) for the roles,
variables and what a deploy does. By hand:

`deploy/template.yaml` creates:

- **raw**, **curated** and **artifacts** buckets: SSE-S3 with bucket keys, all public
  access blocked, bucket-owner-enforced, TLS-only bucket policies; raw objects expire
  after 90 days, quarantine after 30; the curated bucket is versioned so replaced
  partition files stay recoverable for 7 days
- the Glue **Python shell** job (Python 3.9, `analytics` library set for pyarrow/boto3)
  with `MaxConcurrentRuns: 1` — partition upserts are read-modify-write, so two runs at
  once could lose each other's rows — and a daily scheduled trigger
- an IAM role limited to `orders/*` on raw, `curated/orders/*` (the only place it may
  delete), `_index/orders/*` (read/write), `quarantine/orders/*` and `_manifests/orders/*`
  on curated, its own log group
  and Glue metrics
- a Glue database and `orders` table with partition projection on `dt`, so new days are
  queryable in Athena without a crawler or `MSCK REPAIR TABLE`
- optionally (`EnableSparkJob=true`) the Glue 5.0 Spark job with its own role, not
  scheduled — start it for days too big for the shell job
- an Athena workgroup for `pipeline.athena_check` (encrypted results that expire after 7
  days, 1 GiB scan cutoff)
- an EventBridge rule that sends FAILED / TIMEOUT / ERROR runs to an encrypted SNS topic,
  with an optional email subscription

```bash
STACK=orders-pipeline
aws cloudformation deploy --stack-name $STACK --template-file deploy/template.yaml \
  --capabilities CAPABILITY_IAM --parameter-overrides AlarmEmail=you@example.com

ARTIFACTS=$(aws cloudformation describe-stacks --stack-name $STACK \
  --query "Stacks[0].Outputs[?OutputKey=='ArtifactsBucketName'].OutputValue" --output text)
pip wheel . --no-deps -w dist
aws s3 cp dist/orders_pipeline-0.1.0-py3-none-any.whl s3://$ARTIFACTS/artifacts/
aws s3 cp glue/orders_job.py s3://$ARTIFACTS/glue/orders_job.py
aws s3 cp glue/orders_spark_job.py s3://$ARTIFACTS/glue/orders_spark_job.py

# Load a day and run once by hand (the trigger runs daily at 02:17 UTC for {yesterday})
aws s3 cp sample-data/orders/ s3://<raw-bucket>/orders/ --recursive
aws glue start-job-run --job-name $STACK-curate-orders \
  --arguments '{"--raw_prefix":"orders/ingest_date=2026-12-24/"}'
```

Template checks (`tests/test_template.py`) assert the security settings above, that the
role only deletes under `curated/orders/`, that the job's default arguments are the ones
`glue/orders_job.py` reads, and that the catalog columns and the projection's
`storage.location.template` match what the writer produces. CI also runs `cfn-lint`.

## Layout

```text
pipeline/
  transform.py  parsing, validation, de-duplication, upsert, partitioning, quality summary (no I/O)
  storage.py    S3 listing/reading (gzip, size limit), Parquet schema, partition writes, quarantine
  job.py        the run (manifest, reject guard, moves, upsert per partition) and its CLI
  order_index.py  sharded order_id → dt index, rebuild CLI
  athena_check.py Athena row counts vs a run manifest
  spark_job.py  the same job on Spark (Glue 5.0), reusing transform.parse_csv
glue/orders_job.py   Glue Python shell entry: maps --raw_bucket style arguments onto pipeline.job
glue/orders_spark_job.py  Glue Spark entry: the same arguments onto pipeline.spark_job
deploy/template.yaml CloudFormation stack
deploy/github-oidc-role.yaml  OIDC deploy role + CloudFormation execution role (see DEPLOY.md)
scripts/demo.py      end-to-end demo on moto
sample-data/         two days of raw files
```

## Tests

87 tests on Python 3.9 (Glue's runtime) and 3.12–3.13, plus the Spark tests on Python 3.11
/ Java 17 / PySpark 3.5 (Glue 5.0's versions): validation rules and their messages,
CSV edge cases (BOM, CRLF, extra cells, bad headers, non-UTF-8), de-duplication and upsert
tie-breaking, S3 pagination, gzip and size limits, Parquet round trips with decimals and
UTC timestamps, partition replacement order and failed deletes, full runs on moto
(idempotent reruns, later upserts, stale versions, reject threshold leaving curated data
untouched, no input), orders moving between days (moves, moving back, stale versions for
another day, emptied partitions, a run stopped before the index was saved, index rebuild
and duplicate removal), quality summaries with exact totals, the Athena check against a
stubbed client (polling, paging, timeouts, SQL validation, mismatches), the Spark job
against the shell job, the Glue argument mapping of both entry scripts, and the
CloudFormation and deploy-role checks.

## Limits and next steps

- A Glue Python shell job holds the input in memory (objects over 512 MiB are refused);
  larger days go to the Spark job, which is started by hand (no automatic switch).
- Readers listing a partition during a rewrite can briefly see two files; Apache Iceberg
  tables would make the swap atomic.
- The order index lives in 256 JSON shards; at tens of millions of orders each shard read
  gets large and a key-value store (DynamoDB) would be the better home.
