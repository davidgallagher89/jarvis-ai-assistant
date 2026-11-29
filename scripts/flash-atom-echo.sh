#!/bin/bash
set -euo pipefail

project_root="$(cd "$(dirname "$0")/.." && pwd)"
firmware_dir="$project_root/firmware/atom-echo"
config_file="$firmware_dir/include/config.h"

echo "=== Caricamento Firmware M5Stack ATOM Echo per J.A.R.V.I.S. ==="

if [[ ! -f "$config_file" ]]; then
  echo "[ERRORE] Il file $config_file non esiste."
  exit 1
fi

if grep -q "INSERISCI_NOME_WIFI" "$config_file"; then
  echo "[ATTENZIONE] Devi prima inserire il nome (SSID) e la password del tuo Wi-Fi in:"
  echo "  $config_file"
  exit 1
fi

# Cerca la porta seriale dell'Atom
serial_port=$(ls /dev/cu.usbserial* 2>/dev/null | head -n 1 || true)
if [[ -z "$serial_port" ]]; then
  echo "[ERRORE] Nessun M5Stack ATOM rilevato via USB (/dev/cu.usbserial*)."
  echo "Assicurati che il cavo USB-C sia collegato bene al Mac e che supporti il trasferimento dati."
  exit 1
fi
echo "[OK] Dispositivo rilevato sulla porta: $serial_port"

# Trova o prepara PlatformIO
export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.atom-pio/bin:$PATH"

if ! command -v pio >/dev/null 2>&1; then
  echo "[INFO] PlatformIO non trovato. Installazione rapida in ambiente virtuale dedicato..."
  python3 -m venv "$HOME/.atom-pio"
  "$HOME/.atom-pio/bin/pip" install --upgrade pip platformio
  export PATH="$HOME/.atom-pio/bin:$PATH"
fi

echo "[OK] PlatformIO pronto: $(pio --version)"

echo "[INFO] Compilazione e caricamento firmware in corso sull'ATOM Echo..."
pio run -d "$firmware_dir" -t upload --upload-port "$serial_port"

echo ""
echo "================================================================="
echo "  FIRMWARE CARICATO CON SUCCESSO SULL'ATOM ECHO!"
echo "================================================================="
echo "Premi CTRL+C per uscire dal monitor seriale quando vuoi."
echo "-----------------------------------------------------------------"
pio device monitor -d "$firmware_dir" -b 115200 --port "$serial_port"
