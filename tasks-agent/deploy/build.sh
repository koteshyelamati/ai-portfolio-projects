#!/usr/bin/env bash
# Builds the Lambda zip: tasks_agent + its dependencies for Linux on arm64 (Python 3.12),
# plus run.sh as the handler. Usage: deploy/build.sh [output.zip]
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
project="$(dirname "$here")"
out="${1:-$project/dist/tasks-agent-lambda.zip}"
python_version="${LAMBDA_PYTHON:-3.12}"
platform="${LAMBDA_PLATFORM:-manylinux2014_aarch64}"

build="$(mktemp -d)"
trap 'rm -rf "$build"' EXIT

# boto3 is part of the Lambda runtime; langchain-openai is needed for TASKS_AGENT_LLM=openai.
{ grep -vE '^\s*(#|$)|^boto3' "$project/requirements.txt"; echo "langchain-openai>=0.2"; } > "$build/requirements.txt"
python3 -m pip install --quiet --no-compile --target "$build/package" \
  --platform "$platform" --implementation cp --python-version "$python_version" \
  --only-binary=:all: -r "$build/requirements.txt"

cp -R "$project/tasks_agent" "$build/package/"
mkdir -p "$build/package/evals" && cp "$project/evals/board.json" "$build/package/evals/"  # TASKS_AGENT_FAKE=1
cp "$here/run.sh" "$build/package/run.sh" && chmod 755 "$build/package/run.sh"
find "$build/package" -name '__pycache__' -type d -prune -exec rm -rf {} +
rm -rf "$build/package/bin"  # console scripts point at this machine's interpreter

mkdir -p "$(dirname "$out")"
rm -f "$out"
(cd "$build/package" && zip -q -r -X "$out" .)
size=$(du -k "$out" | cut -f1)
echo "Built $out (${size} KiB)"
