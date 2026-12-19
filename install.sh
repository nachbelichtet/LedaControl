#!/usr/bin/env bash
# Installiert LedaControl auf einem Raspberry Pi OS (Debian). Aufruf: sudo ./install.sh
set -euo pipefail
cd "$(dirname "$0")"
[ "$(id -u)" = 0 ] || { echo "Bitte mit sudo ausführen" >&2; exit 1; }
apt-get install -y python3-can python3-paho-mqtt iproute2
install -d -m 755 /opt/ledatronic /etc/ledatronic
install -m 755 src/ledatronic_mqtt.py tools/ledatronic_logger.py tools/ledatronic_seed_params.py /opt/ledatronic/
if [ ! -f /etc/ledatronic/ledatronic.env ]; then
  install -m 600 config/ledatronic.env.example /etc/ledatronic/ledatronic.env
  echo ">> /etc/ledatronic/ledatronic.env anpassen (MQTT-Zugang)!"
fi
install -m 644 systemd/ledatronic-*.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now ledatronic-can0.service ledatronic-logger.service ledatronic-mqtt.service
