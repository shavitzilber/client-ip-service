# Build stage: install dependencies into a virtualenv
FROM python:3.13-alpine AS builder

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

COPY requirements.txt .
# pip is only needed to install; remove it so it is not copied to the runtime image
RUN pip install --no-cache-dir -r requirements.txt \
    && pip uninstall -y pip

# Runtime stage: only the virtualenv and the app code
FROM python:3.13-alpine

# Apply OS security updates, drop the base image's pip (unused at runtime,
# and a source of scanner findings), and create a non-root user
RUN apk upgrade --no-cache \
    && pip uninstall -y pip \
    && adduser -D -u 10001 app

ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /srv
COPY --from=builder /opt/venv /opt/venv
COPY app/ ./app/

USER 10001
EXPOSE 8080

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080"]
