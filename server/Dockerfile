FROM python:3.12-alpine@sha256:3ed2b2d6f92e4b4fce1ae0ea0e6759f05799626387ec288962e947565ab7d3dc
RUN apk add --no-cache 'busybox>=1.38.0-r12' 'busybox-binsh>=1.38.0-r12' 'ssl_client>=1.38.0-r12' 'sqlite-libs>=3.54.1-r1'
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv
COPY requirements.lock .
RUN pip install --no-cache-dir --require-hashes --only-binary=:all: -r requirements.lock
COPY app ./app
RUN addgroup -S -g 10001 appuser && adduser -S -D -H -u 10001 -G appuser appuser
USER 10001:10001
EXPOSE 8000
CMD ["uvicorn", "app.asgi:app", "--host", "0.0.0.0", "--port", "8000"]
