#!/usr/bin/env bash
# Instala o radar numa máquina Linux (Debian/Ubuntu) para rodar de 5 em 5 minutos.
# Uso (dentro da pasta clonada):  sudo bash setup_vm.sh
# - Pergunta o token do bot e os canais de referência (só na primeira vez) e guarda em /etc/radar.env.
# - Antes de cada rodada faz "git pull": toda atualização do repositório entra sozinha.
set -euo pipefail

SRC="$(cd "$(dirname "$0")" && pwd)"
DIR=/opt/radar
INTERVALO="${INTERVALO:-5}"   # minutos

echo ">> Instalando python3 e git"
apt-get update -qq && apt-get install -y -qq python3 git >/dev/null

echo ">> Copiando o radar para $DIR"
if [ ! -d "$DIR/.git" ]; then
  git clone -q "$(git -C "$SRC" remote get-url origin)" "$DIR"
fi
id radar >/dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin radar
chown -R radar:radar "$DIR"
chmod 700 "$DIR"

if [ ! -f /etc/radar.env ]; then
  echo ">> Configuração (fica só nesta máquina, em /etc/radar.env)"
  read -rsp "Token do bot do Telegram: " TOKEN; echo
  read -rp  "Canais de referência (separados por vírgula): " SOURCES
  umask 077
  read -rp  "Seu ID do Telegram para alertas (ou Enter para pular): " CHAT
  read -rp  "Alertas em JSON (ou Enter para pular): " ALERTS
  printf 'TELEGRAM_BOT_TOKEN=%s\nSOURCES=%s\nALERT_CHAT_ID=%s\nALERTS=%s\n' "$TOKEN" "$SOURCES" "$CHAT" "$ALERTS" > /etc/radar.env
  chmod 600 /etc/radar.env
fi

echo ">> Criando o serviço e o timer (a cada $INTERVALO min)"
cat > /etc/systemd/system/radar.service <<EOF
[Unit]
Description=Radar de ofertas DEV & TECH
Wants=network-online.target
After=network-online.target

[Service]
Type=oneshot
User=radar
WorkingDirectory=$DIR
EnvironmentFile=/etc/radar.env
ExecStartPre=-/usr/bin/git -C $DIR pull -q --ff-only
ExecStart=/usr/bin/python3 $DIR/radar.py
TimeoutStartSec=240
EOF

cat > /etc/systemd/system/radar.timer <<EOF
[Unit]
Description=Roda o radar de ofertas a cada $INTERVALO minutos

[Timer]
OnCalendar=*:0/$INTERVALO
AccuracySec=15s
Persistent=false

[Install]
WantedBy=timers.target
EOF

systemctl daemon-reload
systemctl enable --now radar.timer >/dev/null
systemctl start radar.service || true

echo
echo "Pronto. Últimas linhas do radar:"
journalctl -u radar.service -n 8 --no-pager -o cat || true
echo
echo "Comandos úteis:"
echo "  ver o log:        sudo journalctl -u radar -n 30 --no-pager -o cat"
echo "  próxima rodada:   systemctl list-timers radar.timer"
echo "  pausar / voltar:  sudo systemctl stop radar.timer  /  sudo systemctl start radar.timer"
