# J.A.R.V.I.S. locale

Dopo il login puoi consultare schema e contenuti locali dalla pagina
`http://localhost:8767/database.html`; anche la richiesta di questa pagina
richiede la sessione amministratore locale. La guida generale, usata anche da
Jarvis per rispondere a domande sul proprio funzionamento, è in `README.md`.

La modalità attuale non usa Firebase per l’app, l’autenticazione o il database:
il server ascolta solo su `127.0.0.1`. Windows salva SQLite in
`%LOCALAPPDATA%\Jarvis\data\jarvis.sqlite3`; macOS usa
`~/Library/Application Support/Jarvis/data/jarvis.sqlite3`. Il database
Firebase remoto e i suoi dati non vengono cancellati; le regole Firebase
distribuite continuano a negare le richieste anonime.

## Avvio iniziale

Apri PowerShell nella cartella del progetto. La chiave Gemini viene richiesta
senza mostrarla a video e conservata cifrata da Windows DPAPI per l’account
Windows corrente. Non inserirla nell’app, in un file web o in chat.

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\set-gemini-key.ps1
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\Start-Jarvis.ps1
```

La seconda istruzione avvia il server su `http://127.0.0.1:8767/` e apre la
pagina. Al primo avvio crea nell’interfaccia l’account amministratore locale:
usa un indirizzo email come nome di accesso, il profilo `David` e una password
unica di almeno 14 caratteri. Il server rimane attivo nella finestra PowerShell;
premi `Ctrl+C` per arrestarlo. Il database rimane salvato anche quando il
server è spento, ma l’app non può leggerlo o aggiornarlo finché il server non
viene riavviato.

Se appare un errore relativo alla chiave, riavviala con lo script
`set-gemini-key.ps1`. La chiave DPAPI è legata all’account Windows di questo
PC: per un altro computer, inserisci nuovamente la chiave lì; non copiarne il
file cifrato.

Per installare l’avvio automatico al prossimo accesso al tuo account Windows,
fai doppio clic su `Installa-Avvio-Automatico.bat` nella cartella principale
di Jarvis. In alternativa, esegui una volta:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\install-windows-startup.ps1
```

Per disattivare l’avvio automatico esegui
`.\scripts\uninstall-windows-startup.ps1`.
Windows avvia Jarvis dopo l’accesso al tuo account, non prima: questo consente
a DPAPI di decifrare la chiave Gemini solo nel tuo account. Il server resta
accessibile solo da questo computer.

## Importare i dati Firebase senza cancellare la copia online

1. Nel progetto Firebase Console apri Realtime Database e usa il comando
   **Esporta JSON** dal pannello dei dati. Scarica il file in una cartella
   privata, non condividerlo e non caricarlo in chat: contiene conversazioni e
   memorie.
2. Arresta il server J.A.R.V.I.S. con `Ctrl+C`.
3. Da PowerShell, importa il percorso effettivo del file scaricato:

   ```powershell
   python .\scripts\import-firebase-export.py "$env:USERPROFILE\Downloads\giarvis-99321-default-rtdb-export.json"
   ```

   Lo script importa solo `sessions`, `memories`, `family_board` e
   `core_instructions`. Non importa credenziali, profili di sicurezza o limiti
   interni. Le sessioni Firebase vengono aggiunte a quelle locali senza
   sovrascriverle; per le altre sezioni, se il database locale ne contiene già
   una, l’import si interrompe invece di sovrascriverla.
4. Quando l’import termina, elimina la copia JSON scaricata se non ti serve più,
   quindi riavvia `Start-Jarvis.ps1`. L’eliminazione normale non garantisce la
   cancellazione forense del file: conserva il computer protetto e usa
   BitLocker/Crittografia dispositivo.

L’import non modifica il database online. L’account amministratore creato al
primo avvio può leggere e gestire i profili importati; il login locale non è un
account Firebase.

## Backup cifrato e trasferimento su un altro PC

La cartella Google Drive può contenere un **backup cifrato**, non il database
SQLite attivo. Su Windows, fai doppio clic su
`Configura-Backup-Google-Drive.bat` e scegli una password di almeno 14
caratteri. La password viene memorizzata solo localmente, cifrata con DPAPI
per il tuo account Windows; conservala separatamente perché servirà per
ripristinare le copie su Mac e non può essere recuperata da Drive.

L’attività crea subito una copia e poi una copia al giorno alle 17:30,
mantenendo le 30 più recenti in `Il mio Drive/Jarvis Backups`. I file sono
cifrati con AES-256-GCM prima di essere trasferiti. Il backup usa lo snapshot
consistente di SQLite e può essere creato mentre Jarvis è attivo. Per avviare
un backup su richiesta:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\Invoke-Jarvis-DriveBackup.ps1
```

Se Drive non è disponibile, l’errore viene registrato in
`%LOCALAPPDATA%\Jarvis\backup.log`; il backup pianificato riprova il giorno
successivo. Il backup automatico viene aggiornato al nuovo orario giornaliero
se si riesegue `Configura-Backup-Google-Drive.bat`.

All’avvio di Windows, Jarvis confronta l’ultimo backup di Drive con il database
locale e ripristina il backup cifrato solo se è più recente. Conserva una copia
di sicurezza cifrata prima di sostituire dati locali. Non avviare
contemporaneamente due copie: prima di cambiare computer crea un backup su
richiesta, attendi la sincronizzazione di Drive e poi avvia l’altro Jarvis.

## Usare J.A.R.V.I.S. anche su macOS

Il formato del backup cifrato è portabile fra Windows e macOS; la password del
backup non è legata al sistema operativo. Installa Google Drive per desktop,
Python 3 e Node.js. Copia `Jarvis-Mac-Transfer` in una cartella locale del Mac,
non eseguirla direttamente da Drive. Non copiare il file DPAPI Windows né
credenziali Firebase. Crea la cartella `Jarvis Backups` dentro Drive e, dal
Terminale nella cartella locale dell'app, esegui:

```bash
python3 ./scripts/configure-macos-drive-backup.py
bash ./scripts/set-gemini-key-macos.sh
bash ./scripts/Start-Jarvis-macos.sh
```

Configura la stessa password di backup usata su Windows; macOS la salva nel
Portachiavi e ripristina automaticamente all’avvio il backup più recente se
manca un database o quello locale è più vecchio. La chiave Gemini è salvata
separatamente nel Portachiavi. Se macOS mostra una richiesta di accesso al
Portachiavi, consenti l’uso per il tuo account.

Dopo aver verificato login e conversazione, installa l’avvio automatico al
login e i backup giornalieri alle 17:30:

```bash
python3 ./scripts/install-macos-autostart.py
python3 ./scripts/install-macos-drive-backup.py
```

Per il backup manuale, esegui `python3 ./scripts/macos-drive-ops.py backup`.
Per disinstallare i due automatismi:

```bash
python3 ./scripts/uninstall-macos-autostart.py
python3 ./scripts/uninstall-macos-drive-backup.py
```

All'avvio il Mac registra lo stato del ripristino in
`~/Library/Logs/Jarvis/drive-sync.log`; i backup pianificati scrivono in
`~/Library/Logs/Jarvis/drive-backup.log`. Per cambiare computer usa un solo
server alla volta: crea un backup su richiesta, aspetta che Drive completi la
sincronizzazione e avvia Jarvis sull'altro dispositivo.

## Confini e protezioni

- L’interfaccia è servita solo su loopback (`127.0.0.1`); il server non accetta
  collegamenti dalla rete locale o da Internet. Non esporre la porta con router,
  tunnel o port forwarding.
- Le API locali richiedono una sessione HttpOnly, limitano i tentativi di
  accesso e controllano l’origine. Il server non registra i testi delle
  conversazioni. Il database è salvato nell’area dati dell’utente Windows, ma
  il file SQLite attivo **non è cifrato dall’app**. Proteggi l’accesso Windows
  e abilita BitLocker/Crittografia dispositivo per proteggere il disco spento.
- La chiave Gemini è cifrata con DPAPI su questo account Windows. Il server la
  invia a Google Gemini insieme al messaggio e al contesto necessario; quindi
  l’elaborazione AI non è locale né end-to-end cifrata. Non includere dati che
  non vuoi inviare al fornitore AI.
- La trascrizione vocale può essere elaborata dal fornitore del browser, non
  dal server locale. Concedi il microfono solo se accetti tale trattamento.
- Il login locale protegge l’interfaccia nell’account Windows in uso, ma non
  sostituisce la sicurezza dell’account Windows/macOS né protegge da malware o
  da processi già eseguiti con i tuoi stessi permessi.
- Attiva BitLocker/Crittografia dispositivo su Windows e FileVault su macOS:
  i database SQLite attivi non sono cifrati dall’app. I backup trasferibili
  sono cifrati con AES-256-GCM.
- Non cancellare il database Firebase remoto finché non hai verificato
  l’importazione locale e almeno un backup cifrato funzionante.

Configura l’avvio automatico solo dopo aver provato l’avvio manuale, il login,
una conversazione e il ripristino del backup.

## Configurazione Mac mini, M5Stack ATOM Echo e Tunnel da telefono

- **Chiave Gemini per servizi in background (`launchd`)**: su macOS 10.9 (Mac mini)
  il Portachiavi di login può risultare bloccato nei processi avviati da `launchd`.
  Il server cerca la chiave nell'ordine:
  1. variabile d'ambiente `JARVIS_GEMINI_API_KEY`;
  2. file `~/Library/Application Support/Jarvis/gemini.key` **solo se protetto con permessi `0600`** (`chmod 600`);
  3. Portachiavi macOS (`com.jarvis.local.gemini`).
- **Listener dedicato per M5Stack ATOM Echo (`porta 8768`)**:
  - La porta principale `8767` (esposta tramite tunnel HTTPS per il telefono) rimane
    vincolata a `127.0.0.1` e richiede sempre il login con cookie `HttpOnly`
    (`Secure` su HTTPS).
  - Il satellite vocale M5Stack ATOM Echo comunica **solo sulla rete Wi-Fi di casa**
    tramite la porta separata `8768`, che rifiuta qualsiasi connessione non-LAN o
    proveniente da tunnel (`X-Forwarded-For`/`X-Forwarded-Proto`) e richiede
    l'header `X-Atom-Token` corrispondente a `~/Library/Application Support/Jarvis/atom.token` (`0600`).
- **Opzioni Tunnel a costo zero per il telefono**:
  1. **PageKite (attuale)**: continua a funzionare su `https://provaprimoassistente1.pagekite.me`
     e, alla scadenza dei 28-30 giorni, può essere rinnovato gratuitamente tramite il
     modulo di estensione di PageKite.
  2. **Tailscale (alternativa gratuita senza dominio, consigliata se non vuoi scadenze)**:
     installando Tailscale su telefono e MacBook/Mac mini hai un indirizzo privato fisso
     senza pagare alcun dominio e senza esporre porte pubbliche.
  3. **Cloudflare Tunnel**:
     - *Quick Tunnel (`trycloudflare.com`)*: gratuito senza dominio, ma l'indirizzo URL
       cambia ad ogni riavvio del processo.
     - *Named Tunnel + Cloudflare Zero Trust*: indirizzo fisso e autenticazione email
       prima ancora di raggiungere il Mac mini, ma richiede un dominio registrato.

