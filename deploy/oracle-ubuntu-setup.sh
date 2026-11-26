#!/usr/bin/env bash
set -euo pipefail

# 1. Open HTTP (80) & HTTPS (443) in Oracle Ubuntu iptables
sudo iptables -I INPUT 6 -m state --state NEW -p tcp --dport 80 -j ACCEPT
sudo iptables -I INPUT 6 -m state --state NEW -p tcp --dport 443 -j ACCEPT
sudo netfilter-persistent save || true

# 2. Install Docker & Docker Compose plugin
if ! command -v docker >/dev/null 2>&1; then
  curl -fsSL https://get.docker.com | sudo sh
  sudo usermod -aG docker "$USER"
fi

echo "Oracle Ubuntu VPS is ready. Log out and back in (or run 'newgrp docker'), then run: docker compose up -d --build"
