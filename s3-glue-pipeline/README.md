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
    J -->|run manifest| M[(_manifests/orders/…json)]
    C --> G[Glue Data Catalog<br/>partition projection] --> A[Athena]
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
6. Writes each changed partition as one snappy Parquet file `part-<run_id>.parquet`, then
   deletes the files it replaced (the new file goes in first, so a partition is never
   empty).
7. Writes a manifest to `_manifests/orders/<run_id>.json`: status (`succeeded`,
   `no_input`, `failed_reject_threshold`), input keys, valid/rejected counts, reject ratio,
   duplicates dropped, rows per rewritten partition, unchanged partitions, written and
   replaced keys.

Rerunning a run on the same input changes nothing, so a failed or doubtful run can
simply be rerun.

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

python -m pytest -q        # 49 tests, S3 mocked with moto
python scripts/demo.py     # end-to-end run over sample-data/ on an in-process S3
```

`scripts/demo.py` loads two days of sample files. Day 1 has a duplicate update and three
bad rows (naive timestamp, unknown status, negative amount); day 2 ships one order,
cancels another, adds new ones and re-sends one unchanged row:

```text
== ingest 2026-12-24   rows_valid 14, rows_rejected 3, duplicates_dropped 1
   rejected batch-001.csv:7: order_ts: timestamp has no time zone: '2026-12-24T12:00:00'
   rejected batch-001.csv:8: status: unknown 'refunded'
   rejected batch-002.csv:5: amount: amount is negative
== ingest 2026-12-25   partitions {"2026-12-24": 12, "2026-12-25": 3}
curated/orders/dt=2026-12-24/part-demo-2026-12-25.parquet
   A-1001  shipped      42.50 USD  demo-2026-12-25
   A-1002  paid         18.00 EUR  demo-2026-12-24   ← unchanged re-send kept its lineage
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

`deploy/template.yaml` creates:

- **raw**, **curated** and **artifacts** buckets: SSE-S3 with bucket keys, all public
  access blocked, bucket-owner-enforced, TLS-only bucket policies; raw objects expire
  after 90 days, quarantine after 30; the curated bucket is versioned so replaced
  partition files stay recoverable for 7 days
- the Glue **Python shell** job (Python 3.9, `analytics` library set for pyarrow/boto3)
  with `MaxConcurrentRuns: 1` — partition upserts are read-modify-write, so two runs at
  once could lose each other's rows — and a daily scheduled trigger
- an IAM role limited to `orders/*` on raw, `curated/orders/*` (the only place it may
  delete), `quarantine/orders/*` and `_manifests/orders/*` on curated, its own log group
  and Glue metrics
- a Glue database and `orders` table with partition projection on `dt`, so new days are
  queryable in Athena without a crawler or `MSCK REPAIR TABLE`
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
  transform.py  parsing, validation, de-duplication, upsert, partitioning (no I/O)
  storage.py    S3 listing/reading (gzip, size limit), Parquet schema, partition writes, quarantine
  job.py        the run (manifest, reject guard, upsert per partition) and its CLI
glue/orders_job.py   Glue entry: maps --raw_bucket style arguments onto pipeline.job
deploy/template.yaml CloudFormation stack
scripts/demo.py      end-to-end demo on moto
sample-data/         two days of raw files
```

## Tests

49 tests on Python 3.9 (Glue's runtime) and 3.12–3.13: validation rules and their messages,
CSV edge cases (BOM, CRLF, extra cells, bad headers, non-UTF-8), de-duplication and upsert
tie-breaking, S3 pagination, gzip and size limits, Parquet round trips with decimals and
UTC timestamps, partition replacement order and failed deletes, full runs on moto
(idempotent reruns, later upserts, stale versions, reject threshold leaving curated data
untouched, no input), the Glue argument mapping, and the CloudFormation checks.

## Limits and next steps

- An order whose `order_ts` is corrected to another day ends up in both partitions; the
  old copy needs a cross-partition delete (track `order_id → dt` in a small index).
- A Glue Python shell job holds the input in memory (objects over 512 MiB are refused);
  for larger days the same `transform` rules could run in a Glue Spark job.
- Readers listing a partition during a rewrite can briefly see two files; Apache Iceberg
  tables would make the swap atomic.
