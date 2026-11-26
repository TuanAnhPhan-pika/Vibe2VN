# Multi-stage build: produces separated User (/srv/user, VITE_ENABLE_ADMIN=false)
# and Admin (/srv/admin, VITE_ENABLE_ADMIN=true) static bundles served by Caddy.
FROM node:22-alpine AS builder

WORKDIR /src
COPY package.json package-lock.json ./
RUN npm ci

COPY . .

ARG VITE_GOONG_MAPTILES_KEY=""
ARG VITE_OSM_TILE_URL=""
ENV VITE_GOONG_MAPTILES_KEY=${VITE_GOONG_MAPTILES_KEY}
ENV VITE_OSM_TILE_URL=${VITE_OSM_TILE_URL}

RUN VITE_ENABLE_ADMIN=false npx vite build --outDir /dist-user
RUN VITE_ENABLE_ADMIN=true npx vite build --outDir /dist-admin

FROM caddy:2-alpine

COPY --from=builder /dist-user /srv/user
COPY --from=builder /dist-admin /srv/admin
