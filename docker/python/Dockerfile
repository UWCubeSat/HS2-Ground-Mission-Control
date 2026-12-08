# Python image for the simulators and the pytest suite.
# The repository is mounted at /app at run time (see docker-compose.yml),
# so code edits take effect without rebuilding.
FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH=/app/src

WORKDIR /app

COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt
