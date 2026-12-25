FROM node:26-slim AS build
WORKDIR /app
COPY apps/textileflow/frontend/package*.json ./
RUN npm ci
COPY apps/textileflow/frontend ./
RUN npx vite build

FROM nginx:1.29-alpine
COPY infrastructure/docker/textileflow-web.nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 3010
