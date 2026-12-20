# metrics_client — producer for the dashboard API

A small Python client that sends metric events to `POST /events`, signed with
**SigV4** (the route uses the HTTP API's `AWS_IAM` authorizer).

- Buffers events and sends batches of up to 500 (the API limit), on `flush()` and on `with` exit
- Retries 429, 5xx and connection errors with capped exponential backoff and full jitter,
  honouring `Retry-After`; never retries a 4xx. Batches are stored all-or-nothing, so a
  retry can't leave half a batch duplicated
- Signs every attempt again (signatures expire after 5 minutes; refreshable credentials rotate)
- Credentials from the standard chain: env vars, profile/SSO, ECS task role, EC2 instance role
- Only dependency: `botocore`

## Use

```python
from metrics_client import MetricsClient

with MetricsClient("https://abc123.execute-api.eu-west-1.amazonaws.com/prod") as metrics:
    metrics.record("orders", 1, dimensions={"region": "eu-west-1"})
    metrics.record("checkout_latency_ms", 182.5)
```

The region is read from `execute-api` URLs; pass `region=` for a custom domain.
On failure the unsent events stay buffered (`client.pending`) and
`MetricsClientError` carries `status` and the API's field `errors`.

From the shell (handy as a post-deploy smoke test):

```bash
python -m metrics_client --endpoint "$API_URL" orders 1 --dim region=eu-west-1
python -m metrics_client --endpoint http://127.0.0.1:3001 --no-sign orders 3   # local dev server
```

## Producer IAM policy

Grant producers exactly the ingest route, nothing else:

```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Action": "execute-api:Invoke",
    "Resource": "arn:aws:execute-api:<region>:<account-id>:<api-id>/<stage>/POST/events"
  }]
}
```

## Develop

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e '.[dev]'
python -m pytest -q       # 37 tests, no network
```

Tests drive the client through a fake transport, so retries, backoff and signing
are checked without AWS. Verified by hand against `python -m devserver` (unsigned and signed).
