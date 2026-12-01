FROM python:3.12-slim

# Fontes usadas na imagem da agenda e no relatório.
RUN apt-get update \
    && apt-get install -y --no-install-recommends fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY scripts ./scripts

# Não roda como root.
RUN useradd --create-home acolher && mkdir -p outbox dados && chown -R acolher /app
USER acolher

EXPOSE 8000
# Um processo só: o agendador e os limites de tentativa vivem em memória.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", \
     "--proxy-headers", "--forwarded-allow-ips", "*"]
