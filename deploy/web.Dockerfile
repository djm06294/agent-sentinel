# 관리자 콘솔(admin-frontend)을 빌드해 Caddy로 서빙하는 웹 이미지. 빌드 컨텍스트는 저장소 루트.
FROM node:22.17.0-alpine AS build
WORKDIR /app
COPY admin-frontend/package.json admin-frontend/package-lock.json ./
RUN npm ci
COPY admin-frontend/ ./
RUN npm run build

FROM caddy:2.10.0-alpine
COPY deploy/Caddyfile /etc/caddy/Caddyfile
COPY --from=build /app/dist /srv
