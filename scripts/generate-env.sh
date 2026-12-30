#!/bin/sh
# Creates .env with random secrets. Usage: scripts/generate-env.sh owner@example.com
set -eu
cd "$(dirname "$0")/.."
email="${1:?Usage: scripts/generate-env.sh owner@example.com}"
if [ -e .env ]; then
  echo ".env already exists; not changing it." >&2
  exit 1
fi
password=$(openssl rand -hex 10)
umask 077
sed -e "s|^OWNER_EMAIL=.*|OWNER_EMAIL=$email|" \
    -e "s|^OWNER_PASSWORD=.*|OWNER_PASSWORD=$password|" \
    -e "s|^POSTGRES_PASSWORD=.*|POSTGRES_PASSWORD=$(openssl rand -hex 24)|" \
    -e "s|^SECRET_KEY=.*|SECRET_KEY=$(openssl rand -hex 32)|" \
    -e "s|^ENCRYPTION_KEY=.*|ENCRYPTION_KEY=$(openssl rand -base64 32 | tr '+/' '-_')|" .env.example >.env
echo "Created .env"
echo "Sign in with: $email / $password"
echo "Change this password after the first sign-in (Settings > Logins)."
