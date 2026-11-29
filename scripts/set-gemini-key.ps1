$ErrorActionPreference = "Stop"

Write-Host "Inserisci la chiave Gemini. Il testo non verra mostrato e sara cifrato per il tuo account Windows."
$secret = Read-Host "Chiave Gemini" -AsSecureString
if ($secret.Length -lt 20) {
    throw "La chiave inserita sembra troppo corta. Nessun file e' stato salvato."
}

$keyDirectory = Join-Path $env:LOCALAPPDATA "Jarvis"
$keyPath = Join-Path $keyDirectory "gemini-key.dpapi"
New-Item -ItemType Directory -Path $keyDirectory -Force | Out-Null
$encrypted = ConvertFrom-SecureString -SecureString $secret
Set-Content -LiteralPath $keyPath -Value $encrypted -Encoding UTF8
Write-Host "Chiave salvata cifrata per questo account Windows."
