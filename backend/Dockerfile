FROM python:3.13-slim@sha256:e48f59cdba69a3cbd9ed2cf0f348d90d45a8d350d98134cf1070bc106ee9ed90
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.lock ./
RUN pip install --no-cache-dir --require-hashes -r requirements.lock \
    && useradd --uid 10001 --create-home app
COPY backend/__init__.py ./backend/__init__.py
COPY backend/app ./backend/app
# Shared business layer: KPI formulas, snapshot verification and data contracts.
COPY data/analytics ./data/analytics
COPY data/contracts ./data/contracts
COPY data/adapters ./data/adapters
COPY data/generators ./data/generators
USER 10001
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "backend.app.main:app", "--host", "0.0.0.0", "--port", "8000"]
