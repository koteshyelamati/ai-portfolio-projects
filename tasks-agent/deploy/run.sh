#!/bin/sh
# Lambda handler for the zip package. The Lambda Web Adapter layer (/opt/bootstrap, set as
# AWS_LAMBDA_EXEC_WRAPPER) runs this script, waits for /healthz on $PORT, then forwards each
# function URL request to uvicorn and streams the response back (AWS_LWA_INVOKE_MODE=response_stream).
export PYTHONPATH="${LAMBDA_TASK_ROOT:-/var/task}${PYTHONPATH:+:$PYTHONPATH}"
exec python3 -m uvicorn tasks_agent.api:app --host 127.0.0.1 --port "${PORT:-8000}" --no-access-log
