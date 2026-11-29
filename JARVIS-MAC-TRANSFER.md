# J.A.R.V.I.S. - trasferimento su Mac

Questa cartella contiene l'app locale e gli script di avvio. Non contiene
database, chiavi Gemini o password. I dati viaggiano separatamente come backup
`.jarvisbackup` cifrati AES-256-GCM.

## 1. Prepara il trasferimento da Windows

1. Installa e apri Google Drive per desktop; verifica che `G:\Il mio Drive` sia
   disponibile.
2. Se non hai già configurato i backup, fai doppio clic su
   `Configura-Backup-Google-Drive.bat`, scegli una password lunga almeno 14
   caratteri e conservala. La configurazione salva il primo backup.
3. Per aggiornare un backup prima del trasferimento, apri PowerShell nella
   cartella di J.A.R.V.I.S. ed esegui:

   ```powershell
   powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\Invoke-Jarvis-DriveBackup.ps1
   ```

4. Attendi che Google Drive abbia completato il caricamento del file `.jarvisbackup`.
5. Copia `Jarvis-Mac-Transfer` su Drive. Non spostare né copiare su Drive
   `jarvis.sqlite3`, file `-wal` o `-shm`.

## 2. Installa l'app sul Mac

1. Installa Google Drive per desktop, Python 3 e Node.js.
2. Copia `Jarvis-Mac-Transfer` da Drive in una cartella locale del Mac, per
   esempio `~/Jarvis`. Non eseguire l'app direttamente dalla cartella Drive.
3. In Terminale, esegui:

   ```bash
   cd "$HOME/Jarvis"
   python3 ./scripts/configure-macos-drive-backup.py
   ```

   Quando richiesto, inserisci il percorso della cartella `Jarvis Backups`
   dentro Google Drive. Nella richiesta di Portachiavi inserisci la stessa
   password di backup scelta su Windows. La password rimane nel Portachiavi del
   Mac e non viene copiata nella cartella Drive.
4. Salva la chiave Gemini nel Portachiavi e avvia Jarvis:

   ```bash
   bash ./scripts/set-gemini-key-macos.sh
   bash ./scripts/Start-Jarvis-macos.sh
   ```

   Se il backup Windows è già arrivato su Drive, l'avvio importa
   automaticamente il backup più recente quando manca un database locale o
   quello presente è più vecchio. Poi accedi con l'account locale esistente.
   Se non c'è ancora un backup, crea l'account al primo avvio.
5. Dopo aver provato login e conversazione, installa avvio automatico e backup
   giornaliero alle 17:30:

   ```bash
   python3 ./scripts/install-macos-autostart.py
   python3 ./scripts/install-macos-drive-backup.py
   ```

## 3. Uso quotidiano e passaggio tra computer

- Su Windows, i backup cifrati sono pianificati ogni giorno alle 17:30.
- Su Mac, i backup cifrati sono pianificati ogni giorno alle 17:30. Se il Mac è
  sospeso, macOS prova a eseguirli al risveglio; se è spento, il backup
  giornaliero salta.
- Per un backup immediato su Mac, da Terminale nella cartella dell'app esegui:

  ```bash
  python3 ./scripts/macos-drive-ops.py backup
  ```

- Per un backup immediato su Windows, da PowerShell nella cartella dell'app
  esegui:

  ```powershell
  powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\Invoke-Jarvis-DriveBackup.ps1
  ```

Prima di passare da un computer all'altro, crea un backup su richiesta e
attendi che Drive ne completi la sincronizzazione. Avvia poi Jarvis sull'altro
computer: se il backup su Drive è più recente dei dati locali, verrà ripristinato
automaticamente. Usa un solo Jarvis alla volta: Google Drive non sincronizza in
modo sicuro un database SQLite attivo e due copie usate contemporaneamente
possono divergere. Conserva la password di backup separatamente; senza di essa
non è possibile decifrare i dati.

Se Drive non è disponibile all'avvio, Jarvis usa i dati locali e registra
l'errore nei log; non elimina né sovrascrive silenziosamente il database
locale. Sul Mac controlla `~/Library/Logs/Jarvis/drive-sync.log`.
