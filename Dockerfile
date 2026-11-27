FROM python:3.12-slim-bookworm

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    STATE_DIRECTORY=/var/lib/discord-photo-mailer

WORKDIR /opt/discord-photo-mailer

COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt

RUN groupadd --gid 10001 mailer \
    && useradd --uid 10001 --gid mailer --no-create-home mailer \
    && install -d -m 0700 -o mailer -g mailer "$STATE_DIRECTORY"

COPY app/ app/

USER mailer
CMD ["python", "-m", "app.bot"]
