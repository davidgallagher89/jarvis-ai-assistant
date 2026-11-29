#!/bin/bash
set -euo pipefail

project_root="$(cd "$(dirname "$0")/.." && pwd)"
service="com.jarvis.local.gemini"
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"

if ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3 non trovato. Installa Python 3 e riprova." >&2
  exit 1
fi

backup_config="$HOME/Library/Application Support/Jarvis/backup-config.json"
if [[ -f "$backup_config" ]]; then
  mkdir -p "$HOME/Library/Logs/Jarvis"
  if ! python3 "$project_root/scripts/macos-drive-ops.py" sync \
    >>"$HOME/Library/Logs/Jarvis/drive-sync.log" 2>&1; then
    echo "$(date '+%Y-%m-%d %H:%M:%S') Sincronizzazione Drive non riuscita; avvio con i dati locali." \
      >>"$HOME/Library/Logs/Jarvis/drive-sync.log"
  fi
fi

api_key="$(security find-generic-password -a "$USER" -s "$service" -w 2>/dev/null || true)"
if [[ -z "$api_key" ]]; then
  echo "Chiave Gemini non trovata nel Portachiavi. Avvia scripts/set-gemini-key-macos.sh." >&2
  exit 1
fi

export JARVIS_GEMINI_API_KEY="$api_key"
export JARVIS_OPEN_BROWSER=1
unset api_key
cd "$project_root"
exec python3 ./local_server.py
