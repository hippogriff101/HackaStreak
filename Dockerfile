FROM python:3.13-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY hackastreak ./hackastreak

# Orchard passes the commit being built, used in the startup DM to admins
ARG GIT_SHA=unknown
ENV DB_PATH=/data/hackastreak.db \
    PYTHONUNBUFFERED=1 \
    GIT_SHA=$GIT_SHA
VOLUME /data

CMD ["python", "-m", "hackastreak"]
