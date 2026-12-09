FROM python:3.11-slim

WORKDIR /app

# Install Node.js 20 to build the React + TypeScript frontend
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates \
    && curl -fsSL https://deb.nodesource.com/setup_20.x | bash - \
    && apt-get install -y --no-install-recommends nodejs \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./
# Install CPU-only PyTorch first to avoid downloading multi-GB CUDA wheels on Render
RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu \
    && pip install --no-cache-dir -r requirements.txt

COPY frontend/package*.json ./frontend/
RUN cd frontend && npm ci

COPY . .
RUN cd frontend && npm run build \
    && mkdir -p /app/data /app/downloads

ENV PORT=8000
ENV ALLOW_PRIVATE_URLS=true
ENV SUMMARIZE_LONG_PDFS=true
ENV ENABLE_LOCAL_BART_FALLBACK=true

EXPOSE 8000

CMD ["sh", "-c", "uvicorn backend.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
