FROM python:3.12-slim

WORKDIR /app

COPY server/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY server/ .

RUN mkdir -p /data

ENV ZENDO_DB_PATH=/data/zendo.db

EXPOSE 8765

CMD ["python", "main.py"]
