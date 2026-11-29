#!/bin/bash
set -euo pipefail

echo "==========================================="
echo "✨  J.A.R.V.I.S. - Installazione Magica ✨"
echo "==========================================="
echo ""
echo "Questo script installerà Jarvis sul tuo Mac copiando i file,"
echo "configurando i backup e impostando la chiave API."
echo ""

# Ottieni la directory dove si trova questo script
SOURCE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TARGET_DIR="$HOME/Jarvis"

echo "[1/5] Copia dei file in $TARGET_DIR..."
mkdir -p "$TARGET_DIR"
cp -R "$SOURCE_DIR"/* "$TARGET_DIR"/
# Rimuovi eventuali script magici copiati
rm -f "$TARGET_DIR/Installa-Magia.command"
echo "Copia completata."
echo ""

cd "$TARGET_DIR"

echo "[2/5] Configurazione Backup su Google Drive"
echo "Assicurati che Google Drive sia avviato e di avere il percorso della cartella 'Jarvis Backups'."
python3 ./scripts/configure-macos-drive-backup.py
echo ""

echo "[3/5] Configurazione Chiave Gemini"
bash ./scripts/set-gemini-key-macos.sh
echo ""

echo "[4/5] Installazione Automatismi (Avvio e Backup)"
python3 ./scripts/install-macos-autostart.py
python3 ./scripts/install-macos-drive-backup.py
echo "Automatismi installati con successo."
echo ""

echo "[5/5] Avvio di J.A.R.V.I.S. 🚀"
echo "L'interfaccia si aprirà nel browser tra pochi secondi."
echo "Premi Ctrl+C in questa finestra se desideri arrestare il server."
echo "==========================================="
bash ./scripts/Start-Jarvis-macos.sh
