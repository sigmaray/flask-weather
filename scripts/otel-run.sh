#!/bin/sh
set -eu

if [ "${OTEL_ENABLED:-false}" = "true" ]; then
    export OTEL_SERVICE_NAME="${OTEL_SERVICE_NAME:-flask-weather}"
    export OTEL_TRACES_EXPORTER=otlp
    export OTEL_EXPORTER_OTLP_ENDPOINT="${OTEL_EXPORTER_OTLP_ENDPOINT:-http://localhost:4318}"
    export OTEL_EXPORTER_OTLP_PROTOCOL="${OTEL_EXPORTER_OTLP_PROTOCOL:-http/protobuf}"
    if [ "${OTEL_METRICS_ENABLED:-false}" = "true" ]; then
        export OTEL_METRICS_EXPORTER=otlp
        export OTEL_EXPORTER_OTLP_METRICS_ENDPOINT="${OTEL_EXPORTER_OTLP_METRICS_ENDPOINT:?Set OTEL_EXPORTER_OTLP_METRICS_ENDPOINT to an OTLP metrics collector}"
    else
        export OTEL_METRICS_EXPORTER=none
    fi
    exec opentelemetry-instrument "$@"
fi

exec "$@"
