#!/bin/bash
set -e

echo "Starting Mock OpenAS2 Partner..."

replace_url_placeholder() {
    local placeholder="$1"
    local raw_url="$2"
    local resolved_url escaped_url
    resolved_url=$(printf '%s\n' "$raw_url" | sed -E \
        -e 's#^([a-zA-Z][a-zA-Z0-9+.-]*://([^@/]+@)?)(localhost|127\.0\.0\.1)([:/?#]|$)#\1host.docker.internal\4#')
    escaped_url=$(printf '%s\n' "$resolved_url" | sed -e 's/\\/\\\\/g; s/|/\\|/g; s/&/\\&/g')
    sed -i "s|${placeholder}|${escaped_url}|g" /opt/openas2/config/partnerships.xml
    echo "Configured OpenAS2 ${placeholder} -> ${resolved_url}"
}

GREATLAKES_RESOLVED_URL="${FLOWWOLF_AS2_URL:-http://greatlakes.as2.localhost:8001/inbox}"
GREATLAKES_TEST_RESOLVED_URL="${FLOWWOLF_TEST_AS2_URL:-http://greatlakes.test.as2.localhost:8001/inbox}"
replace_url_placeholder "__GREATLAKES_AS2_URL_PLACEHOLDER__" "$GREATLAKES_RESOLVED_URL"
replace_url_placeholder "__GREATLAKES_TEST_AS2_URL_PLACEHOLDER__" "$GREATLAKES_TEST_RESOLVED_URL"

if [ -n "$FLOWWOLF_AS2_URL" ]; then
    replace_url_placeholder "__FLOWWOLF_AS2_URL_PLACEHOLDER__" "$FLOWWOLF_AS2_URL"
fi

# Ensure outbox directories exist even when /opt/openas2/data/outbox is an empty ECS volume
mkdir -p \
    /opt/openas2/data/outbox/GREATLAKES_AS2 \
    /opt/openas2/data/outbox/GREATLAKES_AS2_TEST \
    /opt/openas2/data/outbox/FLOWWOLF_LOCAL_AS2 \
    /opt/openas2/data/outbox/FLOWWOLF_STAGING_AS2 \
    /opt/openas2/data/outbox/FLOWWOLF_AWS_AS2 \
    /opt/openas2/data/outbox/error

if [ "$#" -gt 0 ]; then
    exec "$@"
fi

# The default openas2 image runs /opt/openas2/bin/start-openas2.sh
exec /opt/openas2/bin/start-openas2.sh
