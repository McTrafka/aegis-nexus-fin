# syntax=docker/dockerfile:1.7

# ---------- 1. deps ----------
FROM node:22-alpine AS deps
WORKDIR /app
COPY package.json package-lock.json* ./
# Resilient dependency install for slow or unstable server links: a persistent
# BuildKit cache keeps already downloaded tarballs between attempts, and npm
# retries timed-out fetches instead of failing the whole build.
RUN --mount=type=cache,target=/root/.npm,sharing=locked \
    npm config set fetch-retries 6 \
    && npm config set fetch-retry-mintimeout 20000 \
    && npm config set fetch-retry-maxtimeout 180000 \
    && npm config set fetch-timeout 600000 \
    && if [ -f package-lock.json ]; then npm ci --prefer-offline --no-audit --no-fund; else npm install --no-audit --no-fund; fi

# ---------- 2. test + build ----------
FROM node:22-alpine AS build
WORKDIR /app
COPY --from=deps /app/node_modules ./node_modules
COPY . .
ARG VITE_API_BASE=/api/v1
ENV VITE_API_BASE=${VITE_API_BASE}
RUN npm run test && npm run build

# ---------- 3. runtime ----------
# Статика раздаётся nginx; /api проксируется на backend, поэтому
# браузер видит один origin (cookie-сессия + CSRF работают без CORS).
FROM nginxinc/nginx-unprivileged:1.27-alpine AS runtime
# --chmod: the build context may be 0600 (installer umask); nginx-unprivileged is not root.
COPY --chmod=0644 nginx.conf /etc/nginx/templates/default.conf.template
COPY --from=build /app/dist /usr/share/nginx/html
ENV AEGIS_API_UPSTREAM=http://api:8000
EXPOSE 8080
CMD ["nginx", "-g", "daemon off;"]
