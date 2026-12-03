# Caddy with the Cloudflare DNS provider, for compose.demo.yml: it answers the
# ACME DNS-01 challenge through Cloudflare's API, which is the only way to get
# the wildcard certificate that tenant subdomains (<tenant>.<host>) need.
#
#   docker build -t $DOCKERHUB_USER/a2flow-caddy caddy
#
# Keep the version in step with the caddy image in compose.https.yml.
FROM caddy:2.11.9-builder AS builder
RUN xcaddy build --with github.com/caddy-dns/cloudflare

FROM caddy:2.11.9
COPY --from=builder /usr/bin/caddy /usr/bin/caddy
