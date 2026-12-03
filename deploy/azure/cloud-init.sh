#!/bin/bash
set -euxo pipefail
export DEBIAN_FRONTEND=noninteractive

apt-get update
apt-get install -y ca-certificates curl git
install -m 0755 -d /etc/apt/keyrings
curl --fail --retry 5 --retry-delay 3 https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
chmod a+r /etc/apt/keyrings/docker.asc
. /etc/os-release
cat > /etc/apt/sources.list.d/docker.sources <<EOF
Types: deb
URIs: https://download.docker.com/linux/ubuntu
Suites: ${UBUNTU_CODENAME:-$VERSION_CODENAME}
Components: stable
Architectures: $(dpkg --print-architecture)
Signed-By: /etc/apt/keyrings/docker.asc
EOF
apt-get update
apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
systemctl enable --now docker

install -d -m 0755 /opt/finanzen
git clone https://github.com/1ASI0657-2620-9199/back.git /opt/finanzen/back
git -C /opt/finanzen/back checkout --detach __BACK_REF__
git clone https://github.com/1ASI0657-2620-9199/front.git /opt/finanzen/front
git -C /opt/finanzen/front checkout --detach __FRONT_REF__
printf 'FINANZEN_DOMAIN=%s\n' '__DOMAIN__' > /opt/finanzen/back/.env.azure
chmod 0644 /opt/finanzen/back/.env.azure

# A small swap file protects the VM during image builds. Service data use named volumes.
if ! swapon --show | grep -q /swapfile; then
    if [ ! -f /swapfile ]; then
        fallocate -l 2G /swapfile
        chmod 600 /swapfile
        mkswap /swapfile
    fi
    swapon /swapfile
    grep -q '^/swapfile ' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

cat > /etc/systemd/system/finanzen.service <<'EOF'
[Unit]
Description=FinanZen APIs, frontend, Kafka and HTTPS
Requires=docker.service
After=docker.service network-online.target
Wants=network-online.target

[Service]
Type=oneshot
RemainAfterExit=yes
WorkingDirectory=/opt/finanzen/back
ExecStart=/usr/bin/docker compose --env-file .env.azure -f compose.yaml -f compose.azure.yaml up -d --build --wait --wait-timeout 300
ExecStop=/usr/bin/docker compose --env-file .env.azure -f compose.yaml -f compose.azure.yaml stop
TimeoutStartSec=1800
TimeoutStopSec=120

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable --now finanzen
