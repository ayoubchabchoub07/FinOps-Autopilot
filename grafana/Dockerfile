FROM grafana/grafana@sha256:0615ec4fbd4072004b7d86b46ded63013a74b7d6eb1119273dd89e8fa25c13cf
# Local: Infinity reads the FastAPI service (no silent dependency on Athena).
# AWS image (B12, after G04/G06): build with
#   --build-arg GRAFANA_PLUGINS="yesoreyeram-infinity-datasource grafana-athena-datasource"
ARG GRAFANA_PLUGINS="yesoreyeram-infinity-datasource"
RUN for plugin in $GRAFANA_PLUGINS; do grafana cli plugins install "$plugin" || exit 1; done
COPY provisioning /etc/grafana/provisioning
COPY dashboards /var/lib/grafana-dashboards
