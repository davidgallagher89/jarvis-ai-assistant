$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
$dataDirectory = Join-Path $env:LOCALAPPDATA "Jarvis\data"
$databasePath = Join-Path $dataDirectory "jarvis.sqlite3"
$keyPath = Join-Path $env:LOCALAPPDATA "Jarvis\backup-key.dpapi"
$backupDirectory = "G:\Il mio Drive\Jarvis Backups"
$logPath = Join-Path $env:LOCALAPPDATA "Jarvis\backup.log"

function Write-BackupLog([string]$Message) {
    $entry = "{0} {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $Message
    Add-Content -LiteralPath $logPath -Value $entry -Encoding UTF8
}

try {
    $deadline = (Get-Date).AddMinutes(2)
    while ((-not (Test-Path -LiteralPath $databasePath)) -or
        (-not (Test-Path -LiteralPath $backupDirectory))) {
        if ((Get-Date) -ge $deadline) {
            throw "Database locale o cartella Google Drive non disponibile."
        }
        Start-Sleep -Seconds 5
    }
    if (-not (Test-Path -LiteralPath $keyPath)) {
        throw "Password backup cifrata non trovata; esegui prima la configurazione."
    }

    $ciphertext = (Get-Content -LiteralPath $keyPath -Raw).Trim()
    $secure = ConvertTo-SecureString -String $ciphertext
    $pointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
    try {
        $env:JARVIS_BACKUP_PASSWORD = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($pointer)
    }
    finally {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($pointer)
        $secure.Dispose()
    }

    $filename = "jarvis-{0}.jarvisbackup" -f (Get-Date -Format "yyyyMMdd-HHmmss")
    $target = Join-Path $backupDirectory $filename
    Push-Location $projectRoot
    try {
        & node (Join-Path $PSScriptRoot "backup-db.js") backup $target
        if ($LASTEXITCODE -ne 0) {
            throw "La creazione del backup cifrato non è riuscita."
        }
    }
    finally {
        Pop-Location
        Remove-Item Env:JARVIS_BACKUP_PASSWORD -ErrorAction SilentlyContinue
    }

    $oldBackups = Get-ChildItem -LiteralPath $backupDirectory -Filter "jarvis-*.jarvisbackup" -File |
        Sort-Object Name -Descending |
        Select-Object -Skip 30
    foreach ($oldBackup in $oldBackups) {
        Remove-Item -LiteralPath $oldBackup.FullName
    }
    Write-BackupLog "Backup cifrato completato: $filename"
}
catch {
    Remove-Item Env:JARVIS_BACKUP_PASSWORD -ErrorAction SilentlyContinue
    Write-BackupLog ("ERRORE: " + $_.Exception.Message)
    throw
}
