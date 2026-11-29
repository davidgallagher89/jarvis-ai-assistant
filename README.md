# J.A.R.V.I.S. 2.0 — Assistente Personale Locale & Documentazione Completa di Progetto

Documento architetturale e operativo esaustivo del progetto **J.A.R.V.I.S. 2.0 (Jarvis-Mac-Transfer)**, formattato e ottimizzato per essere fornito a Google Gemini (o altri LLM) come contesto sistemico completo, oltre che come guida operativa locale.

---

## 1. Panoramica del Progetto

**J.A.R.V.I.S. 2.0** è un assistente personale intelligente, autonomo e focalizzato sulla massima privacy, dotato di:
- **Interfaccia Web 3D Futuristica**: visualizzatore olografico procedurale a sfera di plasma ambrato (Three.js), controlli vocali (STT e TTS con ranking per voci neurali italiane), HUD animato e gestione delle memorie.
- **Backend Locale Robusto**: server HTTP Python multithread nativo (zero dipendenze esterne di terze parti) che ascolta esclusivamente su interfaccia di loopback `127.0.0.1:8767`.
- **Database Locale SQLite**: persistenza sicura in modalità WAL (`jarvis.sqlite3`), con modello gerarchico NoSQL per memorie, profili, sessioni e bacheca. L'applicazione è completamente migrata da Firebase ad archiviazione locale.
- **Intelligenza Artificiale Generativa**: integrazione con le API ufficiali di **Google Gemini** (`gemini-3.5-flash-lite`), con iniezione dinamica di contesto, memorie personali, stato emotivo/WPM e guida operativa.
- **Backup & Sincronizzazione Cross-Platform Cifrata**: sincronizzazione bidirezionale Windows ↔ macOS tramite cartella `Jarvis Backups` su Google Drive, utilizzando archivi `.jarvisbackup` protetti con cifratura autenticata **AES-256-GCM** e rotazione automatica degli ultimi 30 snapshot.

---

## 2. Struttura dei File del Progetto

```
Jarvis-Mac-Transfer/
│
├── local_server.py                 # Backend HTTP multithread Python nativo, logica API, proxy Gemini, DB SQLite
├── index.html                      # Interfaccia utente principale (HUD fantascientifico, visualizzatore 3D, chat)
├── styles.css                      # Stili grafici avanzati HUD olografico ambra/scuro e layout responsive
├── bootstrap.js                    # Inizializzazione client, gestione stato login/setup e wrapper API REST
├── app.js                          # Core applicativo: Three.js WebGL 3D, sintesi e riconoscimento vocale, chat, WPM
├── three.min.js                    # Libreria grafica 3D WebGL (Three.js r128)
├── database.html                   # Dashboard protetta per ispezione schema, tabelle e dati SQLite
├── database.css                    # Foglio di stile dedicato per il visualizzatore database
├── database.js                     # Logica client per caricamento e rendering dinamico dei dati del database
│
├── Installa-Magia.command          # Setup guidato "1-click" all-in-one per macOS (copia, Drive, chiave, autostart)
├── Configura-Backup-Google-Drive.bat # Wizard rapido di configurazione backup Drive su Windows
├── Installa-Avvio-Automatico.bat    # Script rapido per attivazione avvio automatico al login su Windows
├── ISTRUZIONI.md                   # Guida operativa dettagliata per il trasferimento e configurazione su Mac
├── JARVIS-MAC-TRANSFER.md          # Sintesi delle procedure di trasferimento e requisiti tra sistemi
├── SECURITY-SETUP.md               # Specifiche di sicurezza, isolamento, DPAPI, Keychain e buone pratiche
├── CRONOLOGIA-MODIFICHE.md         # Registro storico delle modifiche e release notes di Jarvis 2.0
├── README.md                       # Questa documentazione (usata anche dal server per self-help)
│
├── scripts/                        # Script operativi per automazione, backup e credenziali
│   ├── Start-Jarvis.ps1            # Avvio manuale su Windows (decifra chiave via DPAPI e avvia server)
│   ├── set-gemini-key.ps1          # Richiede e salva la chiave API Gemini cifrata con DPAPI (Windows)
│   ├── install-windows-startup.ps1 # Configura l'avvio automatico di Jarvis all'accesso utente Windows
│   ├── uninstall-windows-startup.ps1 # Rimuove l'avvio automatico su Windows
│   ├── Invoke-Jarvis-DriveBackup.ps1 # Backup manuale istantaneo su Windows verso Google Drive
│   ├── install-drive-backup.ps1    # Pianifica il backup Windows giornaliero alle 17:30
│   │
│   ├── Start-Jarvis-macos.sh       # Avvio su macOS (sincronizza Drive, estrae chiave dal Keychain e avvia)
│   ├── set-gemini-key-macos.sh     # Salva la chiave API Gemini nel Portachiavi macOS (Keychain)
│   ├── configure-macos-drive-backup.py # Associa la cartella Google Drive e password nel Keychain Mac
│   ├── macos-drive-ops.py          # Wrapper Python per eseguire sync all'avvio o backup su richiesta su macOS
│   ├── install-macos-autostart.py  # Genera e carica il LaunchAgent per avvio automatico al login macOS
│   ├── uninstall-macos-autostart.py # Rimuove il LaunchAgent di avvio automatico su macOS
│   ├── install-macos-drive-backup.py # Pianifica LaunchAgent per backup macOS giornaliero alle 17:30
│   ├── uninstall-macos-drive-backup.py # Rimuove il LaunchAgent di backup pianificato su macOS
│   │
│   ├── backup-db.js                # Core crittografico Node.js: snapshot atomico SQLite + cifratura AES-256-GCM
│   ├── sync-drive-backup.js        # Logica di ripristino condizionale intelligente (Drive vs locale)
│   └── import-firebase-export.py   # Strumento per migrare esportazioni JSON di Firebase Realtime DB a SQLite
│
└── tests/                          # Suite completa di test automatizzati
    ├── test_local_server.py        # Test funzionali endpoint API, sessioni, rate limiting e sicurezza HTTP
    ├── test_project_guide.py       # Verifica del rilevamento domande self-help e iniezione guida
    ├── test_import_firebase_export.py # Test validazione e merge dei dati JSON esportati da Firebase
    ├── test_backup_crypto.js       # Test crittografici Node.js: cifratura/decifratura AES-GCM e manomissione
    └── test_drive_backup_sync.js   # Test selezione backup più recente e protezione sovrascrittura
```

---

## 3. Architettura del Backend (`local_server.py`)

Il backend è scritto in puro **Python 3** senza framework pesanti (Flask, FastAPI, Django) né dipendenze esterne su `pip`, massimizzando portabilità e affidabilità nel tempo.

### Specifiche di Rete e Sicurezza
- **Binding Esclusivo**: Ascolta unicamente su `HOST = "127.0.0.1"`, porta predefinita `8767` (`JARVIS_PORT`). Nessun traffico accettato da LAN o WAN.
- **Validazione Origin & Host**: Rigido controllo degli header `Host` e `Origin`. Richieste provenienti da domini non loopback vengono respinte con errore `403 Forbidden` per neutralizzare attacchi di DNS rebinding e Cross-Site Request Forgery (CSRF).
- **Header di Sicurezza HTTP**:
  - `Content-Security-Policy`: `default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self' https://generativelanguage.googleapis.com; object-src 'none'; base-uri 'self'; frame-ancestors 'none'; form-action 'self'`
  - `X-Frame-Options`: `DENY` (anti-clickjacking)
  - `X-Content-Type-Options`: `nosniff`
  - `Referrer-Policy`: `no-referrer`
  - `Permissions-Policy`: `microphone=(self), camera=(), geolocation=()`

### Autenticazione e Sessioni
- **Account Amministratore Singolo**: Salvato nella tabella `users` (id=1).
- **Derivazione Password**: Funzione `scrypt` (N=16384, r=8, p=1, dklen=32) con salt crittografico casuale a 16 byte.
- **Sessioni**: Cookie HttpOnly `jarvis_session`, token url-safe a 32 caratteri casuali, memorizzato su DB con hash SHA-256 (`sessions.token_hash`), scadenza a 12 ore (`SESSION_SECONDS = 43200`). Attributi: `HttpOnly; SameSite=Strict; Path=/`.
- **Protezione Brute Force**: Tracciamento dei tentativi falliti per IP (`LOGIN_ATTEMPTS`). Dopo 8 tentativi errati, blocco per 300 secondi (5 minuti).
- **Rate Limiting AI**: Limite di sicurezza di 30 richieste ogni 10 minuti per utente per prevenire esaurimento quota o abusi.

### Endpoint API REST (porta principale `8767`, solo loopback `127.0.0.1`)

| Metodo | Endpoint | Autenticazione | Descrizione |
|---|---|---|---|
| `GET` | `/api/status` | Nessuna | Verifica se l'admin è inizializzato e restituisce il profilo attivo se autenticato. |
| `POST` | `/api/setup` | Nessuna | Crea l'account amministratore iniziale (`email`, `profile`, `password` ≥ 14 car.). |
| `POST` | `/api/login` | Nessuna | Verifica email/password e rilascia il cookie `jarvis_session`. |
| `POST` | `/api/logout` | Sessione | Invalida il token di sessione nel DB ed elimina il cookie dal browser. |
| `GET` | `/api/database-overview` | Sessione | Restituisce statistiche DB, schema tabelle, conteggi e dati applicativi (senza hash né token). |
| `POST` | `/api/data` | Sessione | Operazioni NoSQL su `state` (`GET`, `POST`, `PUT`, `DELETE` sui rami consentiti). |
| `POST` | `/api/inject-memory` | Sessione | Inserisce un nuovo ricordo in un profilo specificato con tracciamento `injectedBy`. |
| `POST` | `/api/ask` | Sessione | Invia prompt, cronologia, memorie e strumenti a Gemini e restituisce la risposta. |
| `POST` | `/api/ask-stream` | Sessione | Come `/api/ask`, ma trasmette la risposta in tempo reale via Server-Sent Events (`delta` / `done` / `error`). |
| `POST` | `/api/tts` | Sessione | Sintesi vocale neurale server-side (`audio/wav` PCM 24 kHz mono) tramite Gemini TTS. |
| `POST` | `/api/transcribe` | Sessione | Trascrizione vocale server-side di un file `audio/wav` (fallback per browser mobile). |

### Listener Satellite M5Stack ATOM Echo (porta `8768`, solo LAN + Token)

| Metodo | Endpoint | Autenticazione | Descrizione |
|---|---|---|---|
| `GET` | `/api/atom/ping` | Header `X-Atom-Token` + IP LAN privato | Verifica connettività e validità del token segreto (`atom.token`). |
| `POST` | `/api/atom/voice` | Header `X-Atom-Token` + IP LAN privato | Riceve audio PCM s16le 16 kHz (`Transfer-Encoding: chunked`), trascrive, interroga Gemini con memorie/strumenti e restituisce `audio/wav` a 24 kHz + header `X-Jarvis-Text`. |

---

## 4. Database Locale SQLite (`jarvis.sqlite3`)

Il database è posizionato nella cartella dati dell'utente del sistema operativo:
- **Windows**: `%LOCALAPPDATA%\Jarvis\data\jarvis.sqlite3`
- **macOS**: `~/Library/Application Support/Jarvis/data/jarvis.sqlite3`
- **Linux**: `~/.local/share/jarvis/data/jarvis.sqlite3`
*(Personalizzabile tramite la variabile d'ambiente `JARVIS_DATA_DIR`).*

Configurato in modalità WAL ad alta concorrenza (`PRAGMA journal_mode=WAL; PRAGMA synchronous=FULL;`).

### Schema Relazionale

1. **`users`**:
   - `id INTEGER PRIMARY KEY CHECK (id = 1)`: garantisce utente singolo.
   - `email TEXT NOT NULL UNIQUE COLLATE NOCASE`
   - `profile TEXT NOT NULL`: nome del profilo iniziale (es. "David").
   - `salt BLOB NOT NULL`: salt casuale a 16 byte.
   - `password_hash BLOB NOT NULL`: hash scrypt a 32 byte.
2. **`sessions`**:
   - `token_hash TEXT PRIMARY KEY`: digest SHA-256 del cookie di sessione.
   - `expires_at INTEGER NOT NULL`: timestamp Unix di scadenza.
3. **`profiles`**:
   - `name TEXT PRIMARY KEY`: elenco dei profili registrati.
4. **`state`**:
   - `id INTEGER PRIMARY KEY CHECK (id = 1)`
   - `data TEXT NOT NULL`: documento JSON principale contenente l'albero NoSQL.

### Struttura JSON del Documento `state.data`

```json
{
  "memories": {
    "David": {
      "items": {
        "memKey1": {
          "text": "Ricordo o preferenza personale...",
          "timestamp": 1728662400000,
          "injectedBy": "David"
        }
      },
      "personality": {
        "sarcasmo": 50,
        "loquacita": 50,
        "formalita": 50,
        "ottimismo": 50
      }
    }
  },
  "sessions": {
    "David": {
      "session_1728662400_abc123": {
        "msgKey1": {
          "role": "user",
          "text": "Ciao Jarvis",
          "timestamp": 1728662410000
        },
        "msgKey2": {
          "role": "model",
          "text": "Buongiorno David. In cosa posso esserti utile?",
          "timestamp": 1728662412000
        }
      }
    }
  },
  "family_board": {
    "boardKey1": {
      "text": "Promemoria visibile per 48 ore...",
      "timestamp": 1728662400000,
      "createdBy": "David"
    }
  },
  "core_instructions": "Direttive di comportamento personalizzate per Jarvis..."
}
```

---

## 5. Pipeline Conversazionale & Integrazione con Gemini

Quando il client invia una richiesta su `/api/ask`, il server esegue la seguente pipeline:

1. **Verifica Autenticazione & Rate Limit**: controllo della sessione attiva e verifica che non siano state superate le 30 richieste nei 10 minuti precedenti.
2. **Estrazione Contesto**:
   - Fino a 100 ricordi personali del profilo attivo da `state.memories.<profilo>.items`.
   - Voci attive della bacheca familiare (`family_board`) con timestamp non più vecchio di 48 ore (`FAMILY_BOARD_TTL_MS`).
   - Direttive di sistema da `core_instructions` (fino a 6000 caratteri).
   - Valori di personalità correnti (Sarcasmo, Loquacità, Formalità, Ottimismo tra 0 e 100).
   - Valutazione dell'umore in base alla velocità di battitura (`wpm` inviato dal client):
     - `wpm > 170`: "Frettoloso/Agitato"
     - `wpm < 100`: "Calmo/Rilassato"
     - Altrimenti: "Neutro"
3. **Iniezione della Guida di Progetto (`add_project_guide`)**:
   - Se il testo dell'utente contiene termini operativi (`come`, `dove`, `backup`, `drive`, `database`, `ripristinare`, ecc.), il server inserisce integralmente il contenuto di questo file `README.md` tra i delimitatori `--- GUIDA LOCALE J.A.R.V.I.S. ---` e `--- FINE GUIDA LOCALE ---`. In questo modo Jarvis risponde accuratamente su sé stesso senza allucinazioni.
4. **Formattazione Prompt per Gemini**:
   - Modello: `gemini-3.5-flash-lite:generateContent`
   - Endpoint: `https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent`
   - Header: `x-goog-api-key: <CHIAVE_RECUPERATA_DA_OS>`
   - System Instruction: racchiude profilo, data/ora, umore stimato, parametri di personalità, memorie, bacheca, istruzioni core ed eventuale guida locale. Include la direttiva `[SET_MOOD: S,L,F,O]` per permettere all'AI di calibrare dinamicamente il proprio tono.
   - Cronologia: fino a un massimo di 14 messaggi alternati (`user`/`model`) per prevenire errori di contesto o costi eccessivi.
5. **Sanitizzazione Risposta**:
   - Filtraggio automatico dei nodi `thought` interni di Gemini per estrarre e mostrare solo la risposta testuale pura destinata all'utente.
   - Rilevamento e applicazione lato client del tag `[SET_MOOD: S,L,F,O]`.

---

## 6. Frontend: HUD Futuristico & Core Olografico 3D

L'interfaccia utente è interamente costruita in JavaScript vanilla, HTML5 semantico e WebGL con **Three.js** (`three.min.js`).

- **Globo di Plasma 3D Olografico**:
  - Simulazione particellare basata su `THREE.Points` con texture radiali procedurali su canvas.
  - Due gusci di particelle: polvere interna in moto convettivo e scintille esterne turbolente.
  - Nucleo interno sferico ad alta emissione (`THREE.MeshBasicMaterial` ambra e luce dorata con blend additivo).
  - Filamenti dinamici composti da centinaia di piccoli cubi luminosi in orbita attorno al nucleo.
  - **Reattività Vocale in Tempo Reale**: mentre Jarvis sintetizza la voce, il raggio della sfera si espande, le onde di plasma accelerano e l'intensità luminosa pulsa seguendo il parlato.
- **Sintesi Vocale Intelligente (TTS)**:
  - Ispezione delle voci fornite dal browser via Web Speech API.
  - Algoritmo di scoring dedicato che assegna priorità massima alle voci italiane contrassegnate come `Natural`, `Neural`, `Online`, `Premium` (es. voci Microsoft Natural o Google Italiano), con fallback elegante sulle voci locali di sistema.
- **Riconoscimento Vocale Continuo (STT)**:
  - Gestito tramite `webkitSpeechRecognition` con lingua `it-IT`, gestione del click-to-talk, modalità continua e indicatore visivo di ascolto.
- **Calcolo Dinamico WPM**:
  - Calcola la velocità di digitazione dell'utente per consentire a Jarvis di modulare concisione e urgenza nelle risposte.

---

## 7. Ispezione Protetta del Database (`database.html`)

Accessibile su `http://localhost:8767/database.html` solo per sessioni autenticate:
- Mostra il percorso fisico del file `.sqlite3`, la dimensione su disco (incluso file WAL) e la modalità journal (`WAL`).
- Visualizza l'account locale attivo, l'elenco dei profili e tutte le tabelle SQLite con colonne, tipi, vincoli e conteggi righe.
- Fornisce un visualizzatore JSON per esplorare in tempo reale sezioni di `state.data` (`memories`, `sessions`, `family_board`, `core_instructions`).
- **Privacy Totale**: Il backend censura esplicitamente hash delle password, salt crittografici, hash dei token di sessione e nodi sensibili.

---

## 8. Cifratura, Backup & Sincronizzazione con Google Drive

Per consentire l'utilizzo di Jarvis sia su Windows che su Mac mantenendo dati, cronologia e ricordi sincronizzati, il progetto implementa un'architettura a **snapshot cifrati offline**.

> [!CAUTION]
> Non sincronizzare MAI il file attivo `jarvis.sqlite3` o i file `-wal`/`-shm` direttamente tramite Google Drive. La sincronizzazione grezza di SQLite in uso porta a file corrotti e conflitti di versione. Si sincronizzano unicamente file `.jarvisbackup`.

### Specifiche Tecniche del Formato `.jarvisbackup`

I file di backup sono generati da `scripts/backup-db.js`:
1. **Snapshot Coerente**: Il file viene letto tramite l'API Python nativa `source.backup(snapshot)` per garantire una copia atomica consistente anche a server in esecuzione.
2. **Struttura del File Cifrato**:
   - `Magic Header` (11 byte): `JARVISDB01\n` in codifica ASCII.
   - `Salt` (16 byte): generato crittograficamente con `crypto.randomBytes(16)`.
   - `Nonce / IV` (12 byte): vettore di inizializzazione casuale a 96 bit.
   - `Auth Tag` (16 byte): tag di autenticazione GCM a 128 bit.
   - `Payload Cifrato`: database SQLite cifrato con algoritmo **AES-256-GCM**.
3. **Derivazione della Chiave**:
   - Funzione `scrypt` con parametri `N = 32768`, `r = 8`, `p = 1`, memoria max 64 MiB, lunghezza chiave 32 byte (256 bit).
   - Richiede una password robusta di almeno 14 caratteri.
4. **Verifica d'Integrità prima del Ripristino**:
   - All'estrazione, il database viene decifrato in memoria/file temporaneo e testato eseguendo `PRAGMA integrity_check`. Solo se l'esito è `ok` viene sostituito il database attivo.

### Logica di Sincronizzazione all'Avvio (`sync-drive-backup.js`)

All'avvio di Jarvis (su Mac o Windows):
1. Lo script scansiona la cartella configurata `Jarvis Backups` in Google Drive alla ricerca di file `jarvis-YYYYMMDD-HHMMSS.jarvisbackup`.
2. Estrae il timestamp dal nome del file del backup più recente.
3. Lo confronta con la data di ultima modifica (`mtimeMs`) del database locale (considerando `jarvis.sqlite3`, `jarvis.sqlite3-wal` e `jarvis.sqlite3-shm`).
4. **Regola di Salvaguardia**:
   - Se il backup Drive è **più recente** del file locale: crea una copia di sicurezza del DB locale precedente e ripristina il backup di Drive.
   - Se i dati locali sono **più recenti o uguali** al backup su Drive: **non tocca nulla** e preserva i dati locali, evitando regressioni.
5. **Rotazione Backup**: Mantiene automaticamente solo i 30 snapshot più recenti su Google Drive, eliminando i file obsoleti per risparmiare spazio.

### Archiviazione Sicura dei Segreti di Sistema
Le credenziali non risiedono mai nei file di codice o su Drive:
- **Su Windows**:
  - Chiave Gemini: cifrata con **Windows DPAPI** nel profilo utente tramite `scripts\set-gemini-key.ps1`.
  - Password Backup: cifrata con **Windows DPAPI** tramite `Configura-Backup-Google-Drive.bat`.
- **Su macOS**:
  - Chiave Gemini: salvata nel **Portachiavi macOS (Keychain)** sotto il servizio `com.jarvis.local.gemini` tramite `scripts/set-gemini-key-macos.sh`.
  - Password Backup: salvata nel **Portachiavi macOS (Keychain)** sotto il servizio `com.jarvis.local.backup` tramite `scripts/configure-macos-drive-backup.py`.

---

## 9. Procedure Operative: Avvio, Trasferimento & Automazioni

### Primo Setup Rapido su macOS

1. Copia la cartella `Jarvis-Mac-Transfer` dal Drive nella cartella Home locale del Mac (`~/Jarvis`).
2. Per un'installazione completamente guidata in 5 passaggi, fai doppio clic su `Installa-Magia.command` oppure esegui da Terminale:
   ```bash
   cd "$HOME/Jarvis"
   python3 ./scripts/configure-macos-drive-backup.py
   bash ./scripts/set-gemini-key-macos.sh
   bash ./scripts/Start-Jarvis-macos.sh
   ```
3. L'interfaccia si aprirà automaticamente su <http://localhost:8767/>.
4. Dopo aver verificato il login, attiva l'avvio automatico e i backup giornalieri:
   ```bash
   python3 ./scripts/install-macos-autostart.py
   python3 ./scripts/install-macos-drive-backup.py
   ```

### Primo Setup Rapido su Windows

1. Apri PowerShell nella cartella del progetto ed esegui:
   ```powershell
   powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\set-gemini-key.ps1
   powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\Start-Jarvis.ps1
   ```
2. Configura i backup automatici su Google Drive (richiede Drive per desktop, es. disco `G:`):
   - Fai doppio clic su `Configura-Backup-Google-Drive.bat` e imposta la password di backup (minimo 14 caratteri).
3. Attiva l'avvio al login facendo doppio clic su `Installa-Avvio-Automatico.bat`.

### Regola d'Oro per Alternarsi tra Mac e Windows
1. **Un solo Jarvis alla volta**: Non avviare mai Jarvis contemporaneamente su entrambi i computer.
2. **Prima di cambiare computer**:
   - Su Mac: `python3 ./scripts/macos-drive-ops.py backup`
   - Su Windows: `powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\Invoke-Jarvis-DriveBackup.ps1`
   - Attendi che l'icona di Google Drive confermi che il caricamento dello snapshot `.jarvisbackup` sia ultimato.
3. **Accendi l'altro computer**: Avvia Jarvis normalmente; all'avvio sincronizzerà e importerà in automatico lo snapshot appena caricato.

---

## 10. Migrazione Dati da Firebase (`import-firebase-export.py`)

Se possiedi un archivio esportato da Firebase Realtime Database:
1. Scarica l'export JSON dalla console Firebase.
2. Arresta il server locale Jarvis (`Ctrl+C`).
3. Esegui il comando di importazione:
   ```bash
   python3 ./scripts/import-firebase-export.py /percorso/del/tuo/export.json
   ```
4. Lo script:
   - Valida la dimensione (max 100 MiB).
   - Estrae unicamente `memories`, `sessions`, `family_board`, `core_instructions`.
   - Ignora metadati, vecchie credenziali o profili di sicurezza non pertinenti.
   - Unisce le sessioni storiche senza sovrascrivere o eliminare i messaggi già presenti in locale.

---

## 11. Test di Qualità e Integrità

Per eseguire l'intera suite di test del progetto:

```bash
# Test unitari Python
python3 -m unittest discover -s tests -v

# Verifica sintassi JavaScript
node --check app.js
node --check bootstrap.js

# Test crittografici e di sincronizzazione Node.js
node tests/test_backup_crypto.js
node tests/test_drive_backup_sync.js
```

---

## 12. Guida di Contesto per Prompting con Gemini

Quando utilizzi questo documento per istruire Google Gemini o un altro modello di linguaggio su questo progetto:
- **Ruolo del Modello**: Sei l'architetto software e programmatore senior di **J.A.R.V.I.S. 2.0**.
- **Vincoli Inviolabili**:
  1. *Zero dipendenze esterne Python*: non aggiungere librerie come Flask, FastAPI, Requests, SQLAlchemy; usa esclusivamente la libreria standard.
  2. *Sicurezza di Rete*: Il server deve rimanere rigorosamente su loopback (`127.0.0.1`), con controlli di Origin e CSP attivi.
  3. *Integrità Crittografica*: Ogni manipolazione del database per scopi di backup o migrazione deve avvenire nel rispetto del formato `.jarvisbackup` (AES-256-GCM + Scrypt).
  4. *Privacy*: Non inserire mai password in chiaro, token o chiavi API nel codice sorgente o nei commit.
