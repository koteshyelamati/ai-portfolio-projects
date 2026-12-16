# Deploying the RAG chatbot

## Run locally with Docker

```bash
cd rag-chatbot
docker compose up --build            # http://localhost:8000/docs
WITH_OPENAI=1 OPENAI_API_KEY=sk-... docker compose up --build   # LLM mode
```

The index is written to `/data/store.json` inside the container, backed by the
`rag-data` named volume, so uploaded PDFs survive restarts.

Image facts:

| | |
|---|---|
| Base | `public.ecr.aws/docker/library/python:3.12-slim` (override with `--build-arg PYTHON_IMAGE=...`) |
| User | non-root `appuser` (uid 10001) |
| Port | `$PORT`, default `8000` |
| Health check | `GET /health` |
| Optional OpenAI | `--build-arg WITH_OPENAI=1` installs `langchain-openai` |

## AWS App Runner (via Amazon ECR)

App Runner runs the container with HTTPS, autoscaling and health checks and no
cluster to manage — a good fit for a small API like this one.

### 1. Push the image to ECR

```bash
export AWS_REGION=us-east-1
export ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
export REPO=rag-chatbot
export IMAGE=$ACCOUNT_ID.dkr.ecr.$AWS_REGION.amazonaws.com/$REPO:latest

aws ecr create-repository --repository-name $REPO --image-scanning-configuration scanOnPush=true
aws ecr get-login-password | docker login --username AWS --password-stdin ${IMAGE%%/*}
docker build --platform linux/amd64 --build-arg WITH_OPENAI=1 -t $IMAGE rag-chatbot
docker push $IMAGE
```

### 2. Store the OpenAI key in Secrets Manager (LLM mode only)

```bash
aws secretsmanager create-secret --name rag-chatbot/openai-api-key --secret-string "sk-..."
```

Give the App Runner **instance role** `secretsmanager:GetSecretValue` on that secret.

### 3. Create the service

App Runner also needs an **access role** that can pull from ECR
(managed policy `AWSAppRunnerServicePolicyForECRAccess`).

```bash
aws apprunner create-service --service-name rag-chatbot --source-configuration '{
  "AuthenticationConfiguration": {"AccessRoleArn": "arn:aws:iam::'$ACCOUNT_ID':role/AppRunnerECRAccessRole"},
  "AutoDeploymentsEnabled": true,
  "ImageRepository": {
    "ImageIdentifier": "'$IMAGE'",
    "ImageRepositoryType": "ECR",
    "ImageConfiguration": {
      "Port": "8000",
      "RuntimeEnvironmentVariables": {"RAG_TOP_K": "4", "RAG_MIN_SCORE": "0.05"},
      "RuntimeEnvironmentSecrets": {
        "OPENAI_API_KEY": "arn:aws:secretsmanager:'$AWS_REGION':'$ACCOUNT_ID':secret:rag-chatbot/openai-api-key"
      }
    }
  }
}' --health-check-configuration Protocol=HTTP,Path=/health \
   --instance-configuration Cpu=1024,Memory=2048,InstanceRoleArn=arn:aws:iam::$ACCOUNT_ID:role/RagChatbotInstanceRole
```

With `AutoDeploymentsEnabled`, every `docker push` of `:latest` redeploys the service.

### Persistence caveat

App Runner instances have ephemeral storage, so the JSON index is lost on
redeploy or scale-in, and each instance keeps its own copy. That is fine for a
demo (re-upload the PDFs). For durable, shared storage either:

- run the same image on **ECS Fargate** with an **EFS** volume mounted at `/data`, or
- swap the JSON store for a managed vector database (pgvector on RDS/Aurora,
  OpenSearch Serverless) behind the `DocumentStore` interface — see the roadmap.

### Streaming through proxies

`POST /chat/stream` sets `Cache-Control: no-cache` and `X-Accel-Buffering: no` so
reverse proxies forward Server-Sent Events as they are produced instead of
buffering the whole response.
