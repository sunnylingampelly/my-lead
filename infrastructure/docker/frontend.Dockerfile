FROM node:22-alpine AS deps
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci

# Development: Vite dev server with hot reload (source is bind-mounted by compose).
FROM deps AS dev
COPY . .
EXPOSE 5173
CMD ["npm", "run", "dev", "--", "--host", "0.0.0.0"]

FROM deps AS build
# Sentry for the web app is baked in at build time (Vite reads VITE_* while building). Empty: no Sentry.
ARG VITE_SENTRY_DSN=""
ARG VITE_SENTRY_ENVIRONMENT="production"
ARG VITE_SENTRY_RELEASE=""
ARG VITE_SENTRY_TRACES_SAMPLE_RATE=""
# Sentry auth token for the source map upload (empty: no source maps). It exists only in this build stage; the
# prod image below is nginx plus dist, so the token is not part of what ships.
ARG SENTRY_AUTH_TOKEN=""
COPY . .
RUN npm run build

# Production: static files served by nginx, which also proxies /api to the backend.
FROM nginx:1.27-alpine AS prod
COPY --from=build /app/dist /usr/share/nginx/html
COPY nginx.conf /etc/nginx/conf.d/default.conf
EXPOSE 80
