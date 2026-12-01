# Reproducible multi-stage build directly from the pinned official OpenAS2 release tag.
# Works identically across macOS (arm64/amd64) and GitHub Actions (linux/amd64) with
# zero dependency on pre-loaded local Docker tags.
ARG OPENAS2_VERSION=4.8.3
ARG OPENAS2_SHA256=65eda9b93f29a37cc9009e6903d463738fa64eb9154122ae9cfc5351aa692507

FROM eclipse-temurin:11.0.22_7-jdk-jammy AS builder
ARG OPENAS2_VERSION
ARG OPENAS2_SHA256
WORKDIR /usr/src/openas2

RUN apt-get update \
    && apt-get install -y --no-install-recommends curl tar unzip ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && curl -fsSL "https://github.com/OpenAS2/OpenAs2App/archive/refs/tags/v${OPENAS2_VERSION}.tar.gz" \
        -o /tmp/openas2.tar.gz \
    && echo "${OPENAS2_SHA256}  /tmp/openas2.tar.gz" | sha256sum -c - \
    && tar -xzf /tmp/openas2.tar.gz --strip-components=1 \
    && rm -f /tmp/openas2.tar.gz \
    && rm -f Server/dist/* Remote/dist/* Bundle/dist/* \
    && ./mvnw -B -DskipTests clean package \
    && mkdir -p ./Runtime \
    && unzip -q Server/dist/OpenAS2Server-*.zip -d ./Runtime \
    && chmod 755 ./Runtime/bin/*.sh \
    && mv ./Runtime/config ./Runtime/config_template

FROM eclipse-temurin:11.0.22_7-jre-jammy
ENV OPENAS2_BASE=/opt/openas2
ENV OPENAS2_HOME=/opt/openas2
ENV OPENAS2_TMPDIR=/opt/openas2/temp

COPY --from=builder /usr/src/openas2/Runtime/bin ${OPENAS2_BASE}/bin
COPY --from=builder /usr/src/openas2/Runtime/lib ${OPENAS2_BASE}/lib
COPY --from=builder /usr/src/openas2/Runtime/resources ${OPENAS2_BASE}/resources
COPY --from=builder /usr/src/openas2/Runtime/config_template ${OPENAS2_HOME}/config_template

# Copy Soopa testing partner configuration (partnerships.xml, config.xml, as2_certs.p12)
COPY config/ /opt/openas2/config/

# Ensure required outbox, inbox, and temp directories exist before JVM startup
RUN mkdir -p /opt/openas2/data/outbox/GREATLAKES_AS2 \
    && mkdir -p /opt/openas2/data/outbox/GREATLAKES_AS2_TEST \
    && mkdir -p /opt/openas2/data/outbox/FLOWWOLF_LOCAL_AS2 \
    && mkdir -p /opt/openas2/data/outbox/FLOWWOLF_STAGING_AS2 \
    && mkdir -p /opt/openas2/data/outbox/FLOWWOLF_AWS_AS2 \
    && mkdir -p /opt/openas2/data/inbox \
    && mkdir -p /opt/openas2/data/resend \
    && mkdir -p /opt/openas2/data/msgheaders \
    && mkdir -p /opt/openas2/temp \
    && chown -R root:root /opt/openas2/data /opt/openas2/temp

COPY entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

WORKDIR ${OPENAS2_HOME}
ENTRYPOINT ["/entrypoint.sh"]
