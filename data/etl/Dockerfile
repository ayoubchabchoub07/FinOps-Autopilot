FROM eclipse-temurin:17-jre-jammy@sha256:57587209f7b7f291c66fe80c9779efa9dde4ec199160cbb5c38ec2fe27a78bc4 AS java
FROM python:3.13-slim-bookworm@sha256:a5a7017efc5969e00ae2b91c8eb0631049a569652aa4ffc4501769049ae45c72
COPY --from=java /opt/java/openjdk /opt/java/openjdk
ENV JAVA_HOME=/opt/java/openjdk
ENV PATH="/opt/java/openjdk/bin:${PATH}" PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 SPARK_LOCAL_IP=127.0.0.1
WORKDIR /workspace
COPY data/etl/requirements.lock /tmp/requirements.lock
RUN python -m pip install --no-cache-dir --require-hashes -r /tmp/requirements.lock
COPY pyproject.toml ./
COPY data ./data
RUN useradd --uid 10001 --create-home spark && mkdir /output && chown spark:spark /output
USER spark
CMD ["python", "-m", "pytest", "data/tests/b04", "-q", "-p", "no:cacheprovider"]
