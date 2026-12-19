#!/usr/bin/env bash
# Install Docker Engine + Compose v2 inside the current WSL Ubuntu distribution.
# Run from Windows PowerShell as root inside WSL:
#   wsl -u root -- bash /mnt/d/Paper2Exp/scripts/install_wsl_docker.sh
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
export LANG=C

if [ "$(id -u)" -ne 0 ]; then
  echo "This script must run as root (use: wsl -u root -- bash ...)." >&2
  exit 1
fi

echo "==> Installing prerequisites"
apt-get update
apt-get install -y ca-certificates curl gnupg

echo "==> Adding Docker's official apt repository"
install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg | gpg --dearmor --yes -o /etc/apt/keyrings/docker.gpg
chmod a+r /etc/apt/keyrings/docker.gpg
. /etc/os-release
ARCH="$(dpkg --print-architecture)"
echo "deb [arch=${ARCH} signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/ubuntu ${VERSION_CODENAME} stable" \
  > /etc/apt/sources.list.d/docker.list

echo "==> Installing Docker Engine and Compose plugin"
apt-get update
apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin

if id djy >/dev/null 2>&1; then
  echo "==> Adding user djy to the docker group"
  usermod -aG docker djy
fi

echo "==> Enabling systemd for this WSL distribution"
if ! grep -q '^\[boot\]' /etc/wsl.conf 2>/dev/null; then
  cat >> /etc/wsl.conf <<'EOF'

[boot]
systemd=true
EOF
fi
if grep -q '^\[boot\]' /etc/wsl.conf; then
  # Ensure systemd is enabled even if a [boot] section already existed.
  if grep -A5 '^\[boot\]' /etc/wsl.conf | grep -q '^systemd='; then
    sed -i '/^\[boot\]/,/^\[/{s/^systemd=.*/systemd=true/}' /etc/wsl.conf
  else
    sed -i '/^\[boot\]/a systemd=true' /etc/wsl.conf
  fi
fi
systemctl enable docker.service containerd.service 2>/dev/null || true

echo "==> Versions inside WSL"
docker --version
docker compose version
echo "Docker installation complete. Run 'wsl --shutdown' from Windows PowerShell, then reopen Ubuntu."
