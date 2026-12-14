# One image for both the API and the dashboard (docker-compose picks the command).
FROM python:3.12-slim

# Don't write .pyc files; print logs straight away.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Install dependencies first, so Docker can reuse this layer when only code changes.
# requirements.lock pins every package to the tested versions (D71).
COPY requirements.lock .
RUN pip install --no-cache-dir -r requirements.lock

COPY . .

EXPOSE 8000 8501
CMD ["uvicorn", "sahayak.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
