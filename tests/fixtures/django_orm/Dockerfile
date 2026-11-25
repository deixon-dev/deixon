FROM python:3.12-slim AS build
RUN pip install --no-cache-dir django gunicorn celery

FROM python:3.12-slim
COPY --from=build /usr/local /usr/local
COPY . /app
WORKDIR /app
EXPOSE 8000
CMD ["gunicorn", "config.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "3"]
