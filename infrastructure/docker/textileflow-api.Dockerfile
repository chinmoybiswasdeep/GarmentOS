FROM python:3.12-slim
WORKDIR /app
RUN useradd --create-home app && mkdir /data && chown app /data
COPY packages/contracts packages/contracts
COPY apps/textileflow/backend apps/textileflow/backend
RUN pip install --no-cache-dir ./packages/contracts "./apps/textileflow/backend"
USER app
WORKDIR /app/apps/textileflow/backend
EXPOSE 8010
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn --factory textileflow.api.app:create_app --host 0.0.0.0 --port 8010 --no-access-log"]
