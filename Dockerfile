FROM python:3.13-slim

WORKDIR /app
RUN mkdir /data && chown 10001:10001 /data
COPY requirements.txt ./
RUN python -m pip install --no-cache-dir -r requirements.txt
COPY headpond/ headpond/
COPY config/demo.json config/demo.json
COPY config/adaptive.json config/adaptive.json

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    HEADPOND_HOST=0.0.0.0 \
    HEADPOND_DB=/data/headpond.sqlite3
USER 10001:10001
EXPOSE 8080
VOLUME ["/data"]
HEALTHCHECK --interval=5s --timeout=2s --retries=10 CMD ["python", "-c", "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.getenv('HEADPOND_PORT', '8080') + '/healthz', timeout=1).close()"]
CMD ["python", "-m", "headpond"]
