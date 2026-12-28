FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app
COPY pyproject.toml ./
COPY app ./app
COPY run.py ./run.py
COPY celery_worker.py ./celery_worker.py
COPY migrations ./migrations
COPY catalog_service.py ./catalog_service.py
COPY payment_service.py ./payment_service.py
COPY booking_consumer.py ./booking_consumer.py
COPY booking_service.py ./booking_service.py
COPY alembic.ini ./
RUN pip install --no-cache-dir .

EXPOSE 5000 5002
CMD ["python", "run.py"]
