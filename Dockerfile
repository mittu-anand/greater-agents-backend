FROM python:3.11-slim

WORKDIR /app

# Install system deps for paramiko + cryptography
RUN apt-get update -qq && apt-get install -y --no-install-recommends \
    gcc libffi-dev libssl-dev openssh-client git curl \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Run migrations then start server
CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 3001"]
