# Caddy for compose.demo.yml, with three plugins:
#
# - caddy-dns/cloudflare answers the ACME DNS-01 challenge through Cloudflare's
#   API, the only way to get the wildcard certificate tenant subdomains
#   (<tenant>.<host>) need.
# - caddy-ratelimit limits sign-up requests per client address.
# - caddy-cloudflare-ip keeps Cloudflare's address ranges current, so that
#   behind a proxied record the client address is the visitor's, not Cloudflare's.
#
#   docker build -t $DOCKERHUB_USER/a2flow-caddy caddy
#
# Keep the version in step with the caddy image in compose.https.yml.
FROM caddy:2.11.9-builder AS builder
RUN xcaddy build \
    --with github.com/caddy-dns/cloudflare \
    --with github.com/mholt/caddy-ratelimit \
    --with github.com/WeidiDeng/caddy-cloudflare-ip

FROM caddy:2.11.9
COPY --from=builder /usr/bin/caddy /usr/bin/caddy
