# Grafana with the JAOPS Yamcs plugin (datasource + commanding/alarms/links panels).
# Only the plugin is baked in. grafana.ini, custom.css, provisioning/ and dashboards/ are
# mounted at run time (see docker-compose.yml), so editing them needs no rebuild.
ARG GRAFANA_VERSION=13.3.3
FROM grafana/grafana:${GRAFANA_VERSION}

# https://grafana.com/grafana/plugins/jaops-yamcs-app/
ARG YAMCS_PLUGIN_VERSION=1.1.11

# Not the default /var/lib/grafana/plugins: that is inside the grafana-data volume,
# which would keep serving the old plugin after a version bump here.
ENV GF_PATHS_PLUGINS=/usr/share/grafana/yamcs-plugins

USER root
RUN install -d -o grafana -g root "$GF_PATHS_PLUGINS"
# Grafana has no custom CSS setting, so link custom.css (mounted at run time) from its
# page template. The grep fails the build if a new Grafana version changes the template.
RUN sed -i 's|</head>|<link rel="stylesheet" href="public/custom.css" /></head>|' public/views/index.html \
 && grep -q 'public/custom.css' public/views/index.html
USER grafana
RUN grafana cli --pluginsDir "$GF_PATHS_PLUGINS" plugins install jaops-yamcs-app "$YAMCS_PLUGIN_VERSION"
RUN grafana cli --pluginsDir "$GF_PATHS_PLUGINS" plugins install lucasbremond-satellitevisualizer-panel 1.12.0
COPY plugins/yamcs-commandpicker-panel "$GF_PATHS_PLUGINS/yamcs-commandpicker-panel"
