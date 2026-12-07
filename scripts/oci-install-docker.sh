#!/bin/bash
set -euo pipefail

export DEBIAN_FRONTEND=noninteractive

# Enable 2 GiB of swap before installing Docker.
swap_file=/swapfile
if [[ ! -e "$swap_file" ]]; then
    temporary_swap=$(mktemp "${swap_file}.XXXXXX")
    trap 'rm -f -- "$temporary_swap"' EXIT
    dd if=/dev/zero of="$temporary_swap" bs=1M count=2048 status=none
    mkswap "$temporary_swap"
    mv -- "$temporary_swap" "$swap_file"
    trap - EXIT
fi

chmod 0600 "$swap_file"
if ! swapon --show=NAME --noheadings --raw | grep -Fx -- "$swap_file" >/dev/null; then
    swapon "$swap_file"
fi

if ! grep -Eq "^${swap_file}[[:space:]]" /etc/fstab; then
    printf '\n%s none swap sw 0 0\n' "$swap_file" >> /etc/fstab
fi

. /etc/os-release
architecture=$(dpkg --print-architecture)

apt-get -o Acquire::Retries=3 update
apt-get -o Acquire::Retries=3 install -y ca-certificates curl

install -d -m 0755 /etc/apt/keyrings
curl --fail --silent --show-error --location --retry 3 \
    https://download.docker.com/linux/ubuntu/gpg \
    --output /etc/apt/keyrings/docker.asc
chmod 0644 /etc/apt/keyrings/docker.asc

cat > /etc/apt/sources.list.d/docker.sources <<EOF
Types: deb
URIs: https://download.docker.com/linux/ubuntu
Suites: ${UBUNTU_CODENAME:-$VERSION_CODENAME}
Components: stable
Architectures: ${architecture}
Signed-By: /etc/apt/keyrings/docker.asc
EOF
chmod 0644 /etc/apt/sources.list.d/docker.sources

apt-get -o Acquire::Retries=3 update
apt-get -o Acquire::Retries=3 install -y \
    docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin

systemctl enable --now docker.service
docker version
docker compose version
