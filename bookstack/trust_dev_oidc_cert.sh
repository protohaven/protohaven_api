#!/bin/bash
# Trust the self-signed TLS certificate that the local dev oidc service serves
# HTTPS with, so BookStack can complete OIDC token and userinfo requests against
# it. Mounted into /custom-cont-init.d by docker-compose.yaml, so it runs on
# every container start.

CERT=/config/dev_secrets/tls_cert.pem

echo "[trust-dev-oidc-cert] Checking for $CERT"

# The oidc service generates the certificate on first start, which may not have
# happened yet if you're starting this service on its own. Wait a little.
for _ in $(seq 1 15); do
    [[ -s "$CERT" ]] && break
    sleep 2
done

if [[ ! -s "$CERT" ]]; then
    echo "[trust-dev-oidc-cert] $CERT not found; skipping. Start the oidc service"
    echo "[trust-dev-oidc-cert] (docker compose up -d oidc) and restart bookstack."
    exit 0
fi

cp "$CERT" /usr/local/share/ca-certificates/dev-oidc.crt
update-ca-certificates > /dev/null

echo "[trust-dev-oidc-cert] Trusted dev OIDC service certificate"
