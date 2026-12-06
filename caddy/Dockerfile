# Caddy for compose.demo.yml, with two plugins:
#
# - caddy-dns/googleclouddns answers the ACME DNS-01 challenge through the
#   Cloud DNS API, the only way to get the wildcard certificate tenant
#   subdomains (<tenant>.<host>) need.
# - caddy-ratelimit limits sign-up requests per client address.
#
#   docker build -t $DOCKERHUB_USER/a2flow-caddy caddy
#
# Keep the version in step with the caddy image in compose.yml.
FROM caddy:2.11.9-builder AS builder
RUN xcaddy build \
    --with github.com/caddy-dns/googleclouddns \
    --with github.com/mholt/caddy-ratelimit

FROM caddy:2.11.9
COPY --from=builder /usr/bin/caddy /usr/bin/caddy
