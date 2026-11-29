import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = (
    Path.home()
    / "Library"
    / "Application Support"
    / "Jarvis"
    / "backup-config.json"
)
SERVICE = "com.jarvis.local.backup"
ENVIRONMENT = os.environ.copy()
ENVIRONMENT["PATH"] = (
    "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:"
    + ENVIRONMENT.get("PATH", "")
)


def load_configuration():
    if not CONFIG_PATH.is_file():
        raise RuntimeError(
            "Backup Drive non configurato. Esegui scripts/configure-macos-drive-backup.py."
        )
    configuration = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    directory = Path(configuration.get("backupDirectory", "")).expanduser()
    if not directory.is_dir():
        raise RuntimeError(f"Google Drive non disponibile: {directory}")
    secret = subprocess.run(
        [
            "/usr/bin/security",
            "find-generic-password",
            "-a",
            os.environ["USER"],
            "-s",
            SERVICE,
            "-w",
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    if secret.returncode:
        raise RuntimeError("Password backup non trovata nel Portachiavi macOS.")
    password = secret.stdout.rstrip("\r\n")
    if len(password) < 14:
        raise RuntimeError("Password backup non valida nel Portachiavi macOS.")
    ENVIRONMENT["JARVIS_BACKUP_DIRECTORY"] = str(directory.resolve())
    ENVIRONMENT["JARVIS_BACKUP_PASSWORD"] = password
    return directory


def run_node(*arguments):
    subprocess.run(
        ["node", *arguments],
        cwd=ROOT,
        env=ENVIRONMENT,
        check=True,
    )


def backup(directory):
    filename = f"jarvis-{datetime.now().strftime('%Y%m%d-%H%M%S')}.jarvisbackup"
    target = directory / filename
    run_node(str(ROOT / "scripts" / "backup-db.js"), "backup", str(target))
    backups = sorted(directory.glob("jarvis-*.jarvisbackup"), reverse=True)
    for old_backup in backups[30:]:
        old_backup.unlink()


def main():
    if sys.platform != "darwin":
        raise SystemExit("Questo comando va eseguito solo su macOS.")
    if len(sys.argv) != 2 or sys.argv[1] not in ("backup", "sync"):
        raise SystemExit("Uso: python3 scripts/macos-drive-ops.py backup|sync")
    directory = load_configuration()
    if sys.argv[1] == "backup":
        backup(directory)
    else:
        run_node(str(ROOT / "scripts" / "sync-drive-backup.js"))


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, subprocess.CalledProcessError, json.JSONDecodeError) as error:
        print(f"Operazione Drive non riuscita: {error}", file=sys.stderr)
        raise SystemExit(1) from error
