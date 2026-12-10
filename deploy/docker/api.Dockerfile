FROM python:3.11-slim

WORKDIR /app
COPY pyproject.toml ./
COPY src/ ./src/
COPY config/places.yaml config/activity_profiles.yaml ./config/
RUN pip install --no-cache-dir . && useradd --system --no-create-home naturematch

USER naturematch
CMD ["nm-api"]
