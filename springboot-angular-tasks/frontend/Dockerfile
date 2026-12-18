# Task board SPA image: Angular production build served by unprivileged nginx.
# Base images come from ECR Public to avoid Docker Hub pull limits.
ARG NODE_IMAGE=public.ecr.aws/docker/library/node:22-alpine
ARG NGINX_IMAGE=public.ecr.aws/nginx/nginx-unprivileged:1.27-alpine

# ---- build ----
FROM ${NODE_IMAGE} AS build
WORKDIR /src
COPY package.json package-lock.json .npmrc ./
RUN npm ci --no-audit --no-fund
COPY . .
RUN npx ng build

# ---- runtime ----
FROM ${NGINX_IMAGE}
# Where /api/ requests go; the compose service name by default.
ENV API_UPSTREAM=http://api:8080 \
    NGINX_ENVSUBST_FILTER=^API_UPSTREAM$
COPY nginx/default.conf.template /etc/nginx/templates/default.conf.template
COPY --from=build /src/dist/frontend/browser /usr/share/nginx/html

EXPOSE 8080
HEALTHCHECK --interval=15s --timeout=3s --start-period=5s --retries=3 \
    CMD wget -qO /dev/null http://127.0.0.1:8080/healthz || exit 1
