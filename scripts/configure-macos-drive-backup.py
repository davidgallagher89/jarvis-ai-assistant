import json
import os
import subprocess
import sys
from pathlib import Path


SERVICE = "com.jarvis.local.backup"
CONFIG_PATH = (
    Path.home()
    / "Library"
    / "Application Support"
    / "Jarvis"
    / "backup-config.json"
)


def main():
    if sys.platform != "darwin":
        raise SystemExit("Questo comando va eseguito solo su macOS.")
    print("Incolla il percorso della cartella Jarvis Backups dentro Google Drive.")
    raw_path = input("Percorso Drive: ").strip()
    directory = Path(raw_path).expanduser()
    if not directory.is_absolute() or not directory.is_dir():
        raise SystemExit("La cartella indicata non esiste. Verifica Google Drive e riprova.")

    result = subprocess.run(
        [
            "/usr/bin/security",
            "add-generic-password",
            "-U",
            "-a",
            os.environ["USER"],
            "-s",
            SERVICE,
            "-w",
        ],
        check=False,
    )
    if result.returncode:
        raise SystemExit("Non è stato possibile salvare la password nel Portachiavi.")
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
    if secret.returncode or len(secret.stdout.rstrip("\r\n")) < 14:
        subprocess.run(
            [
                "/usr/bin/security",
                "delete-generic-password",
                "-a",
                os.environ["USER"],
                "-s",
                SERVICE,
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        raise SystemExit("Usa una password di backup di almeno 14 caratteri.")

    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    temporary = CONFIG_PATH.with_suffix(".json.tmp")
    temporary.write_text(
        json.dumps({"backupDirectory": str(directory.resolve())}, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.chmod(0o600)
    temporary.replace(CONFIG_PATH)
    print(f"Cartella backup configurata: {directory.resolve()}")
    print("Password salvata nel Portachiavi macOS, non nella cartella Drive.")


if __name__ == "__main__":
    main()
