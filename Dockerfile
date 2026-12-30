FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr && rm -rf /var/lib/apt/lists/*
WORKDIR /srv
COPY requirements.txt .
# The CPU build of PyTorch is several GB smaller than the default one
RUN --mount=type=cache,target=/root/.cache/pip pip install --retries 10 --timeout 120 \
    --extra-index-url https://download.pytorch.org/whl/cpu -r requirements.txt
COPY app ./app
RUN useradd --create-home rag && mkdir data && chown rag data
USER rag
# The embedding models are downloaded on first use and kept in the data volume
ENV HF_HOME=/srv/data/models
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
