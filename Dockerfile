FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr && rm -rf /var/lib/apt/lists/*
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
RUN useradd --create-home rag && mkdir data && chown rag data
USER rag
CMD ["uvicorn", "app.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
