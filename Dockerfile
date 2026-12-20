FROM python:3.12-slim
WORKDIR /srv
ENV PYTHONDONTWRITEBYTECODE=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && mkdir data private backups && chown 10001 data private backups
COPY insights.py insights.js app.py initialize.py backup.py billing.py security.py monitor.py reconcile.py index.html admin.html member.js render.js admin.js ./
USER 10001
CMD ["python","-m","uvicorn","app:app","--host","0.0.0.0","--port","8000","--workers","1","--no-access-log"]
