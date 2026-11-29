# J.A.R.V.I.S. 2.0 — Firmware M5Stack ATOM Echo

Questo progetto trasforma un **M5Stack ATOM Echo** (ESP32-PICO-D4) in un satellite vocale portatile collegato al server J.A.R.V.I.S. sul **Mac mini** (a casa) oppure sul **MacBook Pro** (fuori casa, ad esempio tramite hotspot del telefono).

## Come funziona

1. **Multi-WiFi automatico:** all'accensione scansiona le reti **2,4 GHz** e si aggancia automaticamente a qualsiasi rete memorizzata (Casa, Hotspot del telefono, o nuove reti aggiunte dal portale web).
2. **Cambio rete Wi-Fi senza cavo né PC (`JARVIS-ATOM-SETUP`):**
   - **Da acceso (pronto):** fai **3 clic rapidi** sul pulsante frontale.
   - **All'accensione (o mentre cerca il Wi-Fi):** tieni premuto il pulsante per **~3 secondi** finché il LED non diventa **viola**.
   - **Automatico:** se nessuna rete salvata è disponibile, il cubetto apre da solo il portale.
   - Collegati dal telefono alla rete Wi-Fi **`JARVIS-ATOM-SETUP`**, si apre la pagina `http://192.168.4.1`: scegli la rete 2,4 GHz, inserisci la password e premi **Salva e Connetti**.
3. **Parla con J.A.R.V.I.S. (Push-to-Talk):**
   - **Tieni premuto il pulsante centrale** per parlare (minimo 0,3 secondi, massimo 12 secondi).
   - Al rilascio il server (Mac mini a casa o MacBook Pro fuori casa, porta `8768` con `X-Atom-Token`) risponde in streaming vocale a 24 kHz.

> **Nota hardware:** l'ESP32 dell'ATOM Echo supporta **solo Wi-Fi a 2,4 GHz**. Se usi l'hotspot del telefono, assicurati che la banda sia impostata su **2,4 GHz** (o *2,4 e 5 GHz / Estendi compatibilità*).

---

## Compilazione e caricamento via USB (dal MacBook Pro)

```bash
"/Users/david_vella/Desktop/jarvis copia/scripts/flash-atom-echo.sh"
```

---

## Significato dei colori del LED

| Stato | Colore LED |
| :--- | :--- |
| Connessione al Wi-Fi in corso | **Blu lampeggiante** |
| Portale cambio rete (`JARVIS-ATOM-SETUP`) attivo | **Viola/magenta pulsante** |
| Pronto in attesa | **Ambra tenue fisso** (stile J.A.R.V.I.S.) |
| Registrazione vocale (pulsante premuto) | **Rosso fisso** |
| Elaborazione risposta in corso | **Ambra pulsante morbido** |
| J.A.R.V.I.S. sta parlando | **Ambra dinamico** sincronizzato col volume della voce |
| Errore (Wi-Fi, server o token non valido) | **Doppio lampeggio rosso + doppio bip acustico** |
