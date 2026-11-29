# Istruzioni per trasferire e configurare J.A.R.V.I.S. sul Mac

Segui i passaggi nell’ordine. La cartella `Jarvis-Mac-Transfer` contiene
l’applicazione e i programmi di configurazione; il database personale viaggia
separatamente nel backup cifrato `Jarvis Backups`.

## Prima di iniziare

1. Sul Mac installa:
   - Google Drive per desktop e accedi allo stesso account Google che usi su
     Windows.
   - Python 3.
   - Node.js.
2. Verifica che Google Drive abbia finito di sincronizzare sia
   `Jarvis-Mac-Transfer` sia `Jarvis Backups`. Nella cartella dei backup deve
   esserci un file chiamato come `jarvis-AAAAMMGG-HHMMSS.jarvisbackup`.
3. Non aprire Jarvis contemporaneamente su Mac e Windows. Prima di spostarti
   tra i due computer crea un backup e attendi che Drive lo carichi del tutto.
   **Non mettere mai `jarvis.sqlite3` su Drive:** si trasferiscono solo i backup
   cifrati `.jarvisbackup`.
4. Tieni a portata di mano:
   - la password del backup scelta/configurata su Windows;
   - la chiave API Gemini, da inserire direttamente nel Portachiavi del Mac;
   - l’email e la password dell’account locale Jarvis già creato su Windows.

## 1. Copia l’app in una cartella locale del Mac

1. In Finder apri Google Drive e trova `Jarvis-Mac-Transfer`.
2. Copia l’intera cartella in una posizione locale del Mac, per esempio nella
   cartella Inizio dell’utente, in modo che il percorso sia `~/Jarvis`.
   **Non avviare Jarvis direttamente dalla cartella di Google Drive.**
3. Apri Terminale (Applicazioni > Utility > Terminale) e vai nella cartella:

   ```bash
   cd "$HOME/Jarvis"
   ```

   Se l’hai copiata altrove, modifica il percorso: puoi trascinare la cartella
   dal Finder dentro la finestra Terminale dopo aver scritto `cd `, poi premi
   Invio.
4. Controlla che i programmi necessari siano raggiungibili:

   ```bash
   python3 --version
   node --version
   ```

   Se un comando non viene trovato, installa il programma indicato e riapri
   Terminale.

## 2. Collega i backup di Google Drive

1. In Finder individua la cartella `Jarvis Backups` dentro Google Drive. Usa
   **quella cartella che contiene i file `.jarvisbackup`**, non la cartella
   `Jarvis-Mac-Transfer`.
2. Nel Terminale, ancora dentro `~/Jarvis`, avvia la configurazione:

   ```bash
   python3 ./scripts/configure-macos-drive-backup.py
   ```

3. Quando appare `Percorso Drive:`, trascina dal Finder la cartella
   `Jarvis Backups` nella finestra Terminale e premi Invio. In alternativa
   scrivi il suo percorso completo. Il percorso varia in base all’account
   Google Drive del Mac.
4. Alla richiesta del Portachiavi, inserisci la **stessa password di backup di
   Windows**. Potrebbe apparire la finestra di macOS che chiede di consentire
   l’accesso al Portachiavi: autorizzalo per il tuo account.
5. La password viene salvata nel Portachiavi Mac, non nella cartella Drive. Non
   inviarla in chat e non salvarla insieme all’app.

## 3. Salva la chiave Gemini e avvia Jarvis una prima volta

1. Nel Terminale esegui:

   ```bash
   bash ./scripts/set-gemini-key-macos.sh
   ```

2. Quando macOS chiede il valore, inserisci la chiave API Gemini e premi Invio.
   La chiave non deve essere incollata in un comando, in un file o in Drive:
   viene conservata nel Portachiavi del Mac.
3. Avvia il server locale:

   ```bash
   bash ./scripts/Start-Jarvis-macos.sh
   ```

4. Al primo avvio, se il backup cifrato di Windows è già comparso nella
   cartella Drive, Jarvis importa automaticamente il backup più recente quando
   il database Mac manca o è più vecchio. L’operazione può chiederti di
   autorizzare il Portachiavi.
5. Apri <http://localhost:8767/> nel browser. Accedi con l’email e la password
   dell’account locale già usato su Windows.
6. Prova a inviare un breve messaggio e verifica che Jarvis risponda.
7. Lascia aperta la finestra Terminale mentre usi Jarvis. Per arrestarlo premi
   `Ctrl+C`. Il server e il database sono locali sul Mac; chiudendo il browser
   il server potrebbe continuare a funzionare.

Se non esiste ancora un backup in Drive, il Mac crea un database nuovo e
mostra la procedura per creare l’account iniziale. Se il ripristino segnala un
errore, **non creare un nuovo account o un nuovo backup sopra quello di
Windows**: controlla che Drive abbia scaricato il file `.jarvisbackup`, che la
password sia corretta e consulta i log indicati nella sezione “Controllo
problemi”.

## 4. Attiva avvio automatico e backup quotidiano

Esegui questa parte solo dopo aver verificato l’accesso e una conversazione
manuale.

1. Arresta il server nella finestra Terminale con `Ctrl+C`.
2. Nel Terminale torna nella cartella dell’app, se necessario:

   ```bash
   cd "$HOME/Jarvis"
   ```

3. Installa l’avvio automatico all’accesso al Mac:

   ```bash
   python3 ./scripts/install-macos-autostart.py
   ```

   J.A.R.V.I.S. si avvierà quando accedi al tuo utente macOS, dopo l’accensione.
   Il Mac deve essere acceso e la sessione utente deve essere attiva.
4. Installa il backup cifrato giornaliero alle 17:30:

   ```bash
   python3 ./scripts/install-macos-drive-backup.py
   ```

5. Per verificare il funzionamento, riavvia il Mac o esci e rientra nel tuo
   utente; poi apri <http://localhost:8767/>.

L’attività delle 17:30 può fare il backup solo se il Mac è acceso e Google
Drive è disponibile. Un Mac spento non può eseguire il backup saltato; fai un
backup manuale quando riaccendi o prima di cambiare computer.

## 5. Crea un backup su richiesta

Usalo prima di passare da Windows a Mac o da Mac a Windows.

### Dal Mac

Apri Terminale ed esegui:

```bash
cd "$HOME/Jarvis"
python3 ./scripts/macos-drive-ops.py backup
```

### Da Windows

Apri PowerShell nella cartella di Jarvis ed esegui:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\Invoke-Jarvis-DriveBackup.ps1
```

Aspetta che Google Drive mostri il completamento della sincronizzazione prima
di avviare Jarvis sull’altro computer. Il backup è cifrato; per ripristinarlo
serve la password di backup.

## 6. Regole per usare Windows e Mac senza perdere dati

- Usa **una sola copia di Jarvis alla volta**. Il database locale non è un
  documento condiviso: Drive contiene solo snapshot cifrati.
- Prima di cambiare computer crea un backup manuale e attendi che Drive finisca
  di sincronizzarlo.
- Sul computer successivo avvia Jarvis normalmente. All’avvio controllerà se
  l’ultimo backup Drive è più recente dei dati locali e, in tal caso, lo
  ripristinerà.
- Se i dati locali sono più recenti del backup, Jarvis li conserva. Non
  cancellare database o backup per forzare una sincronizzazione: chiedi aiuto
  prima di procedere.
- Non modificare, rinominare o cancellare manualmente i file `.jarvisbackup`
  durante una sincronizzazione.
- Il backup automatico Windows è programmato alle 17:30; quello Mac è
  programmato alle 17:30. Su Windows è necessario che l’account abbia effettuato
  l’accesso; su Mac serve che il Mac sia acceso e Google Drive disponibile.

## 7. Controllo problemi e rimozione avvio automatico

### Log del Mac

- Sincronizzazione/ripristino all’avvio:
  `~/Library/Logs/Jarvis/drive-sync.log`
- Backup delle 17:30:
  `~/Library/Logs/Jarvis/drive-backup.log`
- Errori backup:
  `~/Library/Logs/Jarvis/drive-backup-error.log`
- Server:
  `~/Library/Logs/Jarvis/server.log` e `server-error.log`

### Disattiva le attività automatiche su Mac

Da Terminale, nella cartella di Jarvis:

```bash
python3 ./scripts/uninstall-macos-drive-backup.py
python3 ./scripts/uninstall-macos-autostart.py
```

La disinstallazione delle attività non cancella il database, la cartella Drive
o la chiave nel Portachiavi.

### Indirizzo locale

Con il server attivo, Jarvis è disponibile solo su questo computer:
<http://localhost:8767/>. Non è un indirizzo Internet e non va aperta la porta
del server sul router.
