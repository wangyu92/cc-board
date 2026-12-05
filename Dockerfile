FROM python:3.11-slim
# tzdata: lets TZ take zone names such as Europe/Berlin. tmux: optional reply box (CCB_SEND).
# anthropic: optional summaries (off without a key).
RUN apt-get update && apt-get install -y --no-install-recommends tzdata tmux && rm -rf /var/lib/apt/lists/* \
 && pip install --no-cache-dir anthropic==2.14.0
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
