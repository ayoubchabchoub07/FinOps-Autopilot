# Policy toolbox: cfn-lint, CloudFormation Guard and Open Policy Agent in one image, so the
# checks behave the same on Windows, Linux and CI. It never receives AWS credentials.
FROM python:3.13-slim@sha256:e48f59cdba69a3cbd9ed2cf0f348d90d45a8d350d98134cf1070bc106ee9ed90
ARG CFN_LINT_VERSION=1.62.0
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir "cfn-lint==${CFN_LINT_VERSION}" pyyaml \
    && curl -fsSL -o /tmp/guard.tar.gz \
       https://github.com/aws-cloudformation/cloudformation-guard/releases/latest/download/cfn-guard-v3-x86_64-ubuntu-latest.tar.gz \
    && tar -xzf /tmp/guard.tar.gz -C /tmp \
    && install -m 0755 "$(find /tmp -type f -name cfn-guard | head -n 1)" /usr/local/bin/cfn-guard \
    && curl -fsSL -o /usr/local/bin/opa https://openpolicyagent.org/downloads/latest/opa_linux_amd64_static \
    && chmod 0755 /usr/local/bin/opa \
    && rm -rf /tmp/* \
    && useradd --uid 10001 --create-home tools
USER 10001
WORKDIR /workspace
