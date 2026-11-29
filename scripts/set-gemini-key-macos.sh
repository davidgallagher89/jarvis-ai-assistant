#!/bin/bash
set -euo pipefail

service="com.jarvis.local.gemini"
echo "Inserisci la chiave Gemini nel prompt protetto di Portachiavi macOS."
echo "Il comando non include il valore della chiave negli argomenti."
security add-generic-password -U -a "$USER" -s "$service" -w
echo "Chiave salvata nel Portachiavi per questo utente macOS."
