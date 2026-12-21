#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
INSTALL_DIR="/opt/ntfy-router"
ENV_DIR="/etc/ntfy-router"
SERVICE_NAME="ntfy-router"

if [[ "${EUID}" -ne 0 ]]; then
  echo "Please run with sudo: sudo ./install.sh" >&2
  exit 1
fi

if ! command -v python3 >/dev/null 2>&1; then
  echo "python3 is required. Install Python 3.9+ first." >&2
  exit 1
fi

if ! id "$SERVICE_NAME" >/dev/null 2>&1; then
  useradd --system --home "$INSTALL_DIR" --shell /usr/sbin/nologin "$SERVICE_NAME"
fi

install -d -o root -g "$SERVICE_NAME" -m 0750 "$INSTALL_DIR"
install -d -o root -g root -m 0700 "$ENV_DIR"
install -m 0644 "$PROJECT_DIR/router.py" "$INSTALL_DIR/router.py"
install -m 0644 "$PROJECT_DIR/requirements.txt" "$INSTALL_DIR/requirements.txt"

python3 -m venv "$INSTALL_DIR/.venv"
"$INSTALL_DIR/.venv/bin/pip" install --upgrade pip
"$INSTALL_DIR/.venv/bin/pip" install -r "$INSTALL_DIR/requirements.txt"

if [[ ! -f "$ENV_DIR/router.env" ]]; then
  install -m 0600 -o root -g root "$PROJECT_DIR/.env.example" "$ENV_DIR/router.env"
  echo "Created $ENV_DIR/router.env. Edit it and replace all example credentials."
else
  echo "Keeping existing $ENV_DIR/router.env"
fi

install -m 0644 "$PROJECT_DIR/ntfy-router.service" "/etc/systemd/system/${SERVICE_NAME}.service"
systemctl daemon-reload

echo
echo "Installation files are in place. Edit $ENV_DIR/router.env, then run:"
echo "  sudo systemctl enable --now $SERVICE_NAME"
echo "  sudo journalctl -u $SERVICE_NAME -f"
