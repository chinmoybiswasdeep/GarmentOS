FROM node:26-slim AS build
WORKDIR /app
COPY apps/textileflow/frontend/package*.json ./
RUN npm ci
COPY apps/textileflow/frontend ./
# Rewrites are fixed when the app is built, so the API address is a build argument.
ARG TEXTILEFLOW_API_URL=http://textileflow-api:8010
ENV TEXTILEFLOW_API_URL=$TEXTILEFLOW_API_URL NEXT_STANDALONE=1
RUN npx next build

FROM node:26-slim
WORKDIR /app
COPY --from=build /app/.next/standalone ./
COPY --from=build /app/.next/static ./.next/static
USER node
ENV PORT=3010 HOSTNAME=0.0.0.0
EXPOSE 3010
CMD ["node", "server.js"]
