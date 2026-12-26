#!/usr/bin/env bash
# Installs Gig Radar as a systemd service that starts on boot and
# auto-restarts on crash. gig-radar.service is a template: this script fills
# in the service user and this checkout's path, so nothing is hardcoded.
#
#   sudo bash install-service.sh            # install + enable + start
#   bash install-service.sh --print         # preview the rendered unit only
#   GIG_RADAR_USER=alice GIG_RADAR_DIR=/srv/gig-radar sudo -E bash install-service.sh
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
APP_DIR="${GIG_RADAR_DIR:-$SCRIPT_DIR}"
SERVICE_USER="${GIG_RADAR_USER:-${SUDO_USER:-$(id -un)}}"
TEMPLATE="$SCRIPT_DIR/gig-radar.service"

if [ "$SERVICE_USER" = "root" ]; then
    echo "Refusing to run the service as root; set GIG_RADAR_USER to your normal user." >&2
    exit 1
fi
if [ ! -f "$TEMPLATE" ]; then
    echo "Template not found: $TEMPLATE" >&2
    exit 1
fi

# Escape sed replacement metacharacters (\, &, and the | delimiter).
escape() { printf '%s' "$1" | sed -e 's/[\\&|]/\\&/g'; }
render() {
    sed -e "s|__GIG_RADAR_USER__|$(escape "$SERVICE_USER")|g" \
        -e "s|__GIG_RADAR_DIR__|$(escape "$APP_DIR")|g" \
        "$TEMPLATE"
}

if [ "${1:-}" = "--print" ]; then
    render
    exit 0
fi

if [ "$(id -u)" -ne 0 ]; then
    echo "Installing a system service needs sudo: sudo bash install-service.sh" >&2
    echo "(or preview with: bash install-service.sh --print)" >&2
    exit 1
fi
if [ ! -x "$APP_DIR/venv/bin/python" ]; then
    echo "No venv at $APP_DIR/venv — run ./run.sh once first to create it." >&2
    exit 1
fi

render > /etc/systemd/system/gig-radar.service
if grep -q '__GIG_RADAR_' /etc/systemd/system/gig-radar.service; then
    echo "Rendered unit still contains template placeholders; not enabling." >&2
    exit 1
fi
systemctl daemon-reload
systemctl enable --now gig-radar
echo "Installed for user '$SERVICE_USER' from $APP_DIR. Status:"
systemctl --no-pager --full status gig-radar | head -12
