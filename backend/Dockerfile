FROM python:3.12-slim

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends nodejs npm \
    && rm -rf /var/lib/apt/lists/*

COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY backend/rag_backend ./rag_backend
COPY backend/extract_pdf.mjs ./extract_pdf.mjs
COPY package.json package-lock.json ./
RUN npm ci --omit=dev

ENV PYTHONPATH=/app
ENV PDF_PARSE_ROOT=/app
EXPOSE 8000

CMD ["uvicorn", "rag_backend.main:app", "--host", "0.0.0.0", "--port", "8000"]
