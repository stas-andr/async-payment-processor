FROM python:3.15.2-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /service
COPY pyproject.toml ./
COPY app ./app
RUN python -m pip install --no-cache-dir .
COPY alembic.ini ./
COPY migrations ./migrations
USER 10001:10001
CMD ["uvicorn", "app.external.api:create_app", "--factory", "--host", "0.0.0.0"]
