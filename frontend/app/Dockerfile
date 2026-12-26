# syntax=docker/dockerfile:1

FROM node:24-alpine AS build

WORKDIR /app

COPY package.json package-lock.json ./
RUN npm ci

COPY angular.json tsconfig.json tsconfig.app.json ./
COPY src ./src
COPY public ./public

ARG PUBLIC_API_URL="https://api.kronflow.localhost:8443"
ARG LANDING_PUBLIC_URL="https://kronflow.localhost:8443"
ARG SALES_WHATSAPP_NUMBER=""
ENV PUBLIC_API_URL=${PUBLIC_API_URL}
ENV LANDING_PUBLIC_URL=${LANDING_PUBLIC_URL}
ENV SALES_WHATSAPP_NUMBER=${SALES_WHATSAPP_NUMBER}
RUN node -e "const fs = require('fs'); const path = 'src/environments/environment.ts'; let content = fs.readFileSync(path, 'utf8'); for (const [name, variable] of [['publicApiUrl', 'PUBLIC_API_URL'], ['landingUrl', 'LANDING_PUBLIC_URL'], ['salesWhatsAppNumber', 'SALES_WHATSAPP_NUMBER']]) content = content.replace(new RegExp(name + ': \'.*?\''), () => name + ': ' + JSON.stringify(process.env[variable] || '')); fs.writeFileSync(path, content);"

RUN npm run build

FROM nginx:1.27-alpine AS runtime

ENV PORT=80
COPY nginx.conf /etc/nginx/templates/default.conf.template
COPY --from=build /app/dist/app/browser /usr/share/nginx/html

EXPOSE 80

HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 \
  CMD wget -qO- "http://127.0.0.1:${PORT}/" >/dev/null || exit 1
