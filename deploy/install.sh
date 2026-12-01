#!/usr/bin/env bash
# Instala el bot como servicio en Debian/Ubuntu (pensado para un LXC). Correr como root.
# Volver a correrlo sirve para actualizar: hace git pull y reinicia.
set -euo pipefail

REPO=https://github.com/Lorenz29/bot-ofertas.git
DIR=/opt/bot-ofertas
ENV_FILE=/etc/stock-bot.env

apt-get update -qq
apt-get install -y -qq git python3 ca-certificates tzdata >/dev/null

id stockbot &>/dev/null || useradd --system --home /var/lib/stock-bot --shell /usr/sbin/nologin stockbot
install -d -o stockbot -g stockbot -m 700 /var/lib/stock-bot

if [ -d "$DIR/.git" ]; then
  git -C "$DIR" pull --ff-only
else
  git clone "$REPO" "$DIR"
fi

if [ ! -f "$ENV_FILE" ]; then
  read -rsp "TELEGRAM_TOKEN (no se ve al pegar): " token </dev/tty; echo
  read -rp  "TELEGRAM_CHAT_ID: " chat </dev/tty
  umask 077
  printf 'TELEGRAM_TOKEN=%s\nTELEGRAM_CHAT_ID=%s\nCHECK_EVERY=900\n' "$token" "$chat" > "$ENV_FILE"
fi
chown root:stockbot "$ENV_FILE"; chmod 640 "$ENV_FILE"

cp "$DIR/deploy/stock-bot.service" /etc/systemd/system/stock-bot.service
systemctl daemon-reload
systemctl enable stock-bot >/dev/null 2>&1
systemctl restart stock-bot
sleep 2
systemctl --no-pager --lines=5 status stock-bot
