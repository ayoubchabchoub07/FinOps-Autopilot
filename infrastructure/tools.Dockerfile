# Policy toolbox: cfn-lint, CloudFormation Guard and Open Policy Agent in one image, so the
# checks behave the same on Windows, Linux and CI. It never receives AWS credentials.
# Every tool is pinned to a version; the two downloaded binaries are also pinned to a SHA-256
# and the build fails if a download does not match. To upgrade: change version AND checksum.
FROM python:3.13-slim@sha256:e48f59cdba69a3cbd9ed2cf0f348d90d45a8d350d98134cf1070bc106ee9ed90
ARG CFN_LINT_VERSION=1.62.0
ARG PYYAML_VERSION=6.0.4
ARG CFN_GUARD_VERSION=3.4.0
ARG CFN_GUARD_SHA256=2abb404dfc4cd2d58fedbcc85231daaf85f33ab7d255ce329776e8a3080cf1c9
ARG OPA_VERSION=1.23.0
ARG OPA_SHA256=5a3fe2aee94c370a5cdf59acca2101e2a48ae17d2cf911d45f0af6cdd3fe4e6a
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir "cfn-lint==${CFN_LINT_VERSION}" "pyyaml==${PYYAML_VERSION}" \
    && curl -fsSL -o /tmp/guard.tar.gz \
       "https://github.com/aws-cloudformation/cloudformation-guard/releases/download/${CFN_GUARD_VERSION}/cfn-guard-v3-x86_64-ubuntu-latest.tar.gz" \
    && echo "${CFN_GUARD_SHA256}  /tmp/guard.tar.gz" | sha256sum -c - \
    && tar -xzf /tmp/guard.tar.gz -C /tmp \
    && install -m 0755 "$(find /tmp -type f -name cfn-guard | head -n 1)" /usr/local/bin/cfn-guard \
    && curl -fsSL -o /usr/local/bin/opa \
       "https://github.com/open-policy-agent/opa/releases/download/v${OPA_VERSION}/opa_linux_amd64_static" \
    && echo "${OPA_SHA256}  /usr/local/bin/opa" | sha256sum -c - \
    && chmod 0755 /usr/local/bin/opa \
    && rm -rf /tmp/* \
    && useradd --uid 10001 --create-home tools
USER 10001
WORKDIR /workspace
