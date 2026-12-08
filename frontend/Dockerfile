FROM node:22-alpine@sha256:1314fb30ec37592d5845e5a160d522c0e680972aa534549940b8d73bde88481a AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --ignore-scripts --no-audit --no-fund
COPY . .
RUN npm run build

FROM nginxinc/nginx-unprivileged:stable-alpine@sha256:f5116ed4606f3eb015dd4a8e28cb9b351476dc0ad4bc6e9f93b19cec130cdf03
# The image entrypoint renders this template with envsubst (defined variables only, so
# nginx's own $variables are untouched). Compose uses the service names below; one ECS
# task shares localhost, so app.yaml sets 127.0.0.1:8000 and 127.0.0.1:3000.
ENV API_UPSTREAM=api:8000 GRAFANA_UPSTREAM=grafana:3000
COPY nginx.conf /etc/nginx/templates/default.conf.template
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 8080
