#pragma once

// ============================================================================
// Configurazione locale M5Stack ATOM Echo per J.A.R.V.I.S. 2.0
// Copia questo file in "include/config.h" (ignorato da git) e compila i campi.
// NON salvare mai password o token reali in config.example.h.
// ============================================================================

// Rete Wi-Fi 1: Casa (2.4 GHz - ESP32 supporta solo 2.4 GHz)
#define WIFI_SSID        "INSERISCI_NOME_WIFI"
#define WIFI_PASSWORD    "INSERISCI_PASSWORD_WIFI"

// Rete Wi-Fi 2 opzionale (es. Hotspot telefono 2.4 GHz; lasciare vuoto se non usata)
#define WIFI_SSID_2      ""
#define WIFI_PASSWORD_2  ""

// Indirizzo IP locale del Mac mini dove gira J.A.R.V.I.S. (usato come riserva)
#define JARVIS_HOST      "192.168.1.19"
#define JARVIS_PORT      8768

// Nome Bonjour/mDNS del Mac primario (senza ".local"), es. "Mac-mini-di-gianna-dori".
#define JARVIS_MDNS_NAME ""

// Server secondario opzionale (es. MacBook Pro fuori casa su hotspot)
#define JARVIS_FALLBACK_MDNS_NAME ""
#define JARVIS_FALLBACK_HOST      ""

// Token segreto generato dal server in:
// ~/Library/Application Support/Jarvis/atom.token
// Leggilo dal MacBook Pro con:
//   ssh mini 'cat "$HOME/Library/Application Support/Jarvis/atom.token"'
#define ATOM_TOKEN       "INSERISCI_TOKEN_ATOM"

// Guadagno microfono PDM (1 = neutro, 2..3 consigliato per voce a distanza normale)
#define MIC_GAIN         2
