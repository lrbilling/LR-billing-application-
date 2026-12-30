#!/usr/bin/env bash
set -euo pipefail

# Local-network HTTPS certificate generator using mkcert.
# Allows mobile phones on the hotel Wi-Fi to access the camera capture page safely over HTTPS.
# Usage: ./scripts/setup_https.sh 192.168.1.50

CERT_DIR="$(cd "$(dirname "$0")/.." && pwd)/certs"
LAN_IP="${1:-127.0.0.1}"

if ! command -v mkcert >/dev/null 2>&1; then
  echo "mkcert is not installed. Install it first:"
  echo "  macOS:   brew install mkcert"
  echo "  Linux:   see https://github.com/FiloSottile/mkcert"
  echo "  Windows: choco install mkcert"
  exit 1
fi

mkdir -p "$CERT_DIR"
mkcert -install
mkcert \
  -key-file "$CERT_DIR/local-key.pem" \
  -cert-file "$CERT_DIR/local-cert.pem" \
  localhost 127.0.0.1 "$LAN_IP"

echo ""
echo "Certificates created in: $CERT_DIR"
echo "Start FastAPI over HTTPS with:"
echo "  uvicorn app.main:app --host 0.0.0.0 --port 8000 \\"
echo "    --ssl-keyfile certs/local-key.pem --ssl-certfile certs/local-cert.pem"
echo ""
echo "Also set SESSION_COOKIE_SECURE=true in backend/.env when serving over HTTPS."
