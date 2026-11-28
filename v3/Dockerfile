FROM python:3.12-slim

WORKDIR /app
COPY requirements.txt .
# CPU-only torch keeps the image at ~1 GB instead of ~6 GB with CUDA.
RUN pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu torch \
 && pip install --no-cache-dir -r requirements.txt
COPY . .
# The embedding model is downloaded on first use into HF_HOME (a volume in compose),
# so it is fetched once, not on every container start.
ENV HF_HOME=/data/hf-cache
# Celery puts the app folder on the import path only while it loads tasks.py;
# modules imported lazily inside a task (e.g. relevance) failed with
# "No module named ..." in worker processes. Make /app importable always.
ENV PYTHONPATH=/app
