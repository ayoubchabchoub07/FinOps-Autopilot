# SageMaker training image for ml.run. Build from the repository root:
#   docker build -f ml/training/Dockerfile -t finops-ml-training .
# Local check on a mounted snapshot (no AWS): see docs/operations/aws-deployment.md.
FROM python:3.13-slim@sha256:e48f59cdba69a3cbd9ed2cf0f348d90d45a8d350d98134cf1070bc106ee9ed90
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 MPLCONFIGDIR=/tmp/matplotlib
WORKDIR /opt/program
COPY ml/training/requirements.lock ./
RUN pip install --no-cache-dir --require-hashes -r requirements.lock
COPY ml ./ml
COPY data/analytics ./data/analytics
COPY data/contracts ./data/contracts
COPY data/adapters ./data/adapters
COPY data/generators ./data/generators
# SageMaker runs the image as `docker run <image> train`.
ENTRYPOINT ["python", "-m", "ml.training.train"]
