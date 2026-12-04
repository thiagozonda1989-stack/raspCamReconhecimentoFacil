#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
if [[ $EUID != 0 ]]; then
  echo "Execute sudo bash install.sh"
  exit 1
fi
case "$(dpkg --print-architecture)" in
  arm64|amd64) ;;
  *) echo "Use Linux de 64 bits (arm64 ou amd64)."; exit 1 ;;
esac
apt-get update
apt-get install -y python3-venv curl ffmpeg openssl
if ! id raspcam >/dev/null 2>&1; then
  useradd --system --no-create-home --user-group --shell /usr/sbin/nologin raspcam
fi
target=/opt/raspcam
install -d "$target/static" "$target/templates"
install -m 0644 app.py engine.py requirements.txt "$target/"
install -m 0644 static/* "$target/static/"
install -m 0644 templates/* "$target/templates/"
python3 -m venv "$target/.venv"
"$target/.venv/bin/pip" install -r "$target/requirements.txt"
bash download-models.sh "$target/models"
"$target/.venv/bin/python" -c 'import sys; sys.path.insert(0,"/opt/raspcam"); from engine import Vision; Vision("/opt/raspcam/models")'
if [[ ! -f /etc/raspcam.env ]]; then
  umask 077
  {
    printf 'RASPCAM_PASSWORD=%s\n' "$(openssl rand -hex 16)"
    printf 'RASPCAM_BIND=127.0.0.1\nTZ=America/Belem\n'
  } > /etc/raspcam.env
fi
install -m 0644 raspcam.service /etc/systemd/system/raspcam.service
systemctl daemon-reload
systemctl enable --now raspcam
systemctl restart raspcam
printf '\nRaspCam instalado. Usuário: admin. Consulte a senha em sudo cat /etc/raspcam.env\n'
printf 'Abra um túnel SSH pelo computador conforme o README e acesse http://localhost:8080.\n'
