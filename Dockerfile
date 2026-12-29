FROM python:3.13-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY hackastreak ./hackastreak

# Save the commit being built, used in the startup DM to admins. Left empty if there's no git data
RUN --mount=type=bind,target=/src \
    { cd /src/.git && ref=$(sed -n 's/^ref: //p' HEAD) && \
      if [ -z "$ref" ]; then cat HEAD; \
      elif [ -f "$ref" ]; then cat "$ref"; \
      else sed -n "s|^\([0-9a-f]*\) $ref\$|\1|p" packed-refs; fi; } > /app/COMMIT || true

# Or pass it in yourself with --build-arg GIT_SHA=...
ARG GIT_SHA=unknown
ENV DB_PATH=/data/hackastreak.db \
    PYTHONUNBUFFERED=1 \
    GIT_SHA=$GIT_SHA
VOLUME /data

CMD ["python", "-m", "hackastreak"]
