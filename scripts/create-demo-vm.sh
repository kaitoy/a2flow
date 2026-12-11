#!/usr/bin/env bash
# Creates the Google Cloud VM that compose.demo.yml runs on: a static IP, a
# firewall rule for ports 80 and 443 (443/udp for HTTP/3), firewall rules that
# admit SSH only through IAP, a service account Caddy writes Cloud DNS records
# as, and a Debian VM
# with a 30 GB standard disk -- inside the Always Free allowance in us-west1,
# us-central1 and us-east1 -- on the Standard network tier, whose startup script
# installs Docker, adds 2 GB of swap, caps container logs, and wipes the demo's
# database every day at 18:00 UTC (03:00 JST). For a Spot VM it also adds a
# Cloud Scheduler job, with a service account of its own, that starts the VM
# again after Google stops it. Safe to run again: anything that already exists
# is left alone.
#
# Usage (Git Bash or Cloud Shell, after `gcloud auth login`):
#
#   PROJECT=my-project bash scripts/create-demo-vm.sh
#
# Optional variables:
#
#   ZONE             us-central1-a
#   NAME             a2flow-demo    (VM, IP, firewall tag and budget name)
#   MACHINE          e2-small       (2 GB, what compose.demo.yml is sized
#                                    for; the Always Free e2-micro's 1 GB is
#                                    too little for the stack)
#   SPOT             true           (a Spot VM may be stopped at any time;
#                                    the Cloud Scheduler job $NAME-start
#                                    starts it again within 5 minutes, and
#                                    the containers restart on their own)
#   BILLING_ACCOUNT  unset          (set it to add a budget alert)
#   BUDGET           15             (USD per month, for that alert)
#
# The budget alert only sends mail: it never stops the VM or caps the bill. If
# it fires, look at egress first, and stop the VM until you know why. On a Spot
# VM, pause the job that starts it first, or it is back within 5 minutes:
#
#   gcloud scheduler jobs pause $NAME-start --location $REGION
#   gcloud compute instances stop $NAME --zone $ZONE
#
# (`gcloud scheduler jobs resume` lets it start the VM again.)
#
# The VM gets no service account. Registered MCP servers are third-party code
# that shares the VM's network (backend/infrastructure/mcp_sandbox.py), so the
# metadata server must have no token to hand them. For the same reason the
# startup script below holds no secret: anything in it is readable from there.
# And give the demo a project of its own: the default network's
# default-allow-internal rule would let that code reach every other VM in it.
set -euo pipefail

: "${PROJECT:?set PROJECT to the Google Cloud project id}"
ZONE=${ZONE:-us-central1-a}
REGION=${ZONE%-*}
NAME=${NAME:-a2flow-demo}
MACHINE=${MACHINE:-e2-small}
SPOT=${SPOT:-true}
BUDGET=${BUDGET:-15}

g() { gcloud --project "$PROJECT" --quiet "$@"; }
exists() { g "$@" >/dev/null 2>&1; }

startup=$(mktemp)
trap 'rm -f "$startup"' EXIT
cat >"$startup" <<'STARTUP'
#!/bin/sh
# Runs on every boot; each step is skipped once done.
set -eu
if ! command -v docker >/dev/null; then
  curl -fsSL https://get.docker.com | sh
  apt-get install -y --no-install-recommends git cron
fi
if [ ! -f /swapfile ]; then
  fallocate -l 2G /swapfile
  chmod 600 /swapfile
  mkswap /swapfile
  echo '/swapfile none swap sw 0 0' >>/etc/fstab
fi
swapon /swapfile 2>/dev/null || true # already on when fstab did it at boot
if [ ! -f /etc/docker/daemon.json ]; then
  echo '{"log-driver":"json-file","log-opts":{"max-size":"10m","max-file":"3"}}' >/etc/docker/daemon.json
  systemctl restart docker
fi
# The daily reset. Keeps caddy-data (the certificate) and secret-key; drops
# everything a visitor can have written, and picks up newly pushed images. The
# pull goes first and may fail (a Docker Hub hiccup) without stopping the rest;
# the prune then drops the images it replaced, so the disk does not fill up.
cat >/etc/cron.d/a2flow-reset <<'CRON'
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
0 18 * * * root cd /opt/a2flow && { docker compose pull -q; docker compose down && docker volume rm -f a2flow_pgdata a2flow_skills a2flow_mcp-home a2flow_mcp-tls && docker compose up -d && docker image prune -f; } >/var/log/a2flow-reset.log 2>&1
CRON
STARTUP

# gcloud on Windows is a native program and cannot open an MSYS /tmp path.
startup_arg=$startup
if command -v cygpath >/dev/null; then startup_arg=$(cygpath -w "$startup"); fi

if ! exists compute addresses describe "$NAME" --region "$REGION"; then
  g compute addresses create "$NAME" --region "$REGION" --network-tier=STANDARD
fi

if ! exists compute firewall-rules describe "$NAME-web"; then
  g compute firewall-rules create "$NAME-web" \
    --allow tcp:80,tcp:443,udp:443 --target-tags "$NAME"
fi

# SSH only through IAP, which checks the caller's Google identity and IAM role:
# its forwarder range is let in at 900, and everyone else is turned away at
# 1000, ahead of the default network's default-allow-ssh and default-allow-rdp
# (65534), which open both ports to the internet and are left for the operator.
g services enable iap.googleapis.com
if ! exists compute firewall-rules describe "$NAME-ssh-iap"; then
  g compute firewall-rules create "$NAME-ssh-iap" --priority 900 \
    --allow tcp:22 --source-ranges 35.235.240.0/20 --target-tags "$NAME"
fi
if ! exists compute firewall-rules describe "$NAME-deny-remote"; then
  g compute firewall-rules create "$NAME-deny-remote" --priority 1000 \
    --action deny --rules tcp:22,tcp:3389 --source-ranges 0.0.0.0/0 \
    --target-tags "$NAME"
fi

spot=()
if [ "$SPOT" = true ]; then
  spot=(--provisioning-model=SPOT --instance-termination-action=STOP)
fi

if ! exists compute instances describe "$NAME" --zone "$ZONE"; then
  g compute instances create "$NAME" \
    --zone "$ZONE" --machine-type "$MACHINE" \
    --image-family debian-13 --image-project debian-cloud \
    --boot-disk-size 30GB --boot-disk-type pd-standard \
    --address "$NAME" --network-tier=STANDARD --tags "$NAME" \
    --no-service-account --no-scopes \
    --metadata-from-file startup-script="$startup_arg" \
    "${spot[@]}"
fi

# Compute Engine never starts a stopped Spot VM again, so Cloud Scheduler asks
# it to every 5 minutes. Starting a running VM does nothing, and a start that
# fails for want of Spot capacity is simply tried again at the next run. The
# job's account may manage this one VM and nothing else, and it is not attached
# to the VM, which still has no service account.
if [ "$SPOT" = true ]; then
  starter="$NAME-starter@$PROJECT.iam.gserviceaccount.com"
  g services enable cloudscheduler.googleapis.com
  if ! exists iam service-accounts describe "$starter"; then
    g iam service-accounts create "$NAME-starter" --display-name "$NAME Spot restarter"
  fi
  g compute instances add-iam-policy-binding "$NAME" --zone "$ZONE" \
    --member "serviceAccount:$starter" --role roles/compute.instanceAdmin.v1 >/dev/null
  if ! exists scheduler jobs describe "$NAME-start" --location "$REGION"; then
    g scheduler jobs create http "$NAME-start" --location "$REGION" \
      --schedule '*/5 * * * *' --http-method POST \
      --uri "https://compute.googleapis.com/compute/v1/projects/$PROJECT/zones/$ZONE/instances/$NAME/start" \
      --oauth-service-account-email "$starter"
  fi
fi

if [ -n "${BILLING_ACCOUNT:-}" ] &&
  [ -z "$(g billing budgets list --billing-account "$BILLING_ACCOUNT" \
    --filter "displayName=$NAME" --format 'value(name)')" ]; then
  g billing budgets create --billing-account "$BILLING_ACCOUNT" \
    --display-name "$NAME" --budget-amount "${BUDGET}USD" \
    --filter-projects "projects/$PROJECT" \
    --threshold-rule percent=0.5 \
    --threshold-rule percent=0.9 \
    --threshold-rule percent=1.0
fi

# Caddy's DNS-01 challenge writes its TXT record as this account, with a key
# that is mounted into the caddy container alone (compose.demo.yml). The role is
# on the project because the DNS plugin finds the zone by listing the project's
# zones. The key is a secret and is left to the operator, below.
sa="$NAME-dns@$PROJECT.iam.gserviceaccount.com"
g services enable dns.googleapis.com iam.googleapis.com
if ! exists iam service-accounts describe "$sa"; then
  g iam service-accounts create "$NAME-dns" --display-name "$NAME Caddy DNS-01"
fi
g projects add-iam-policy-binding "$PROJECT" --member "serviceAccount:$sa"   --role roles/dns.admin --condition None >/dev/null

ip=$(g compute addresses describe "$NAME" --region "$REGION" --format 'value(address)')
cat <<EOF

Created. External IP: $ip

1. In Cloud DNS, in this project, make a public zone for your host
   (a2flow-demo.example), delegate it from the parent domain, and add two A
   records at $ip: the host and its wildcard (*.a2flow-demo.example), for the
   tenant addresses. See the top of compose.demo.yml for why the project and
   the zone should hold nothing else.
2. Make the DNS account's key and copy it to the VM, then delete your copy:

     gcloud iam service-accounts keys create gcp-dns-key.json --iam-account $sa --project $PROJECT
     gcloud compute scp gcp-dns-key.json $NAME: --project $PROJECT --zone $ZONE --tunnel-through-iap
     rm gcp-dns-key.json

3. Wait a few minutes for the startup script to install Docker, then:

     gcloud compute ssh $NAME --project $PROJECT --zone $ZONE --tunnel-through-iap
     sudo git clone --depth 1 https://github.com/kaitoy/a2flow.git /opt/a2flow
     cd /opt/a2flow
     sudo mv ~/gcp-dns-key.json .
     sudo nano .env      # the keys are listed at the top of compose.demo.yml
     sudo chmod 600 .env gcp-dns-key.json
     sudo docker compose up -d
EOF
