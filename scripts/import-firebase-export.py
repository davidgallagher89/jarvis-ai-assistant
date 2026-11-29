import json
import os
import re
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = Path(os.environ.get("LOCALAPPDATA", ROOT)) / "Jarvis" / "data"
if not os.environ.get("LOCALAPPDATA"):
    import sys
    DATA_DIR = (
        Path.home() / "Library" / "Application Support" / "Jarvis" / "data"
        if sys.platform == "darwin"
        else Path.home() / ".local" / "share" / "jarvis" / "data"
    )
DATABASE = DATA_DIR / "jarvis.sqlite3"
PROFILE = re.compile(r"^[A-Za-z][A-Za-z0-9]{0,39}$")
ALLOWED_ROOTS = {"memories", "sessions", "family_board", "core_instructions"}
MAX_EXPORT_SIZE = 100 * 1024 * 1024


def main():
    if len(sys.argv) != 2:
        raise SystemExit(
            "Uso: python scripts/import-firebase-export.py <percorso-export-json>"
        )
    source = Path(sys.argv[1]).expanduser().resolve()
    if not source.is_file():
        raise SystemExit("File export non trovato.")
    if source.stat().st_size > MAX_EXPORT_SIZE:
        raise SystemExit("Export troppo grande: limite 100 MiB.")
    if not DATABASE.is_file():
        raise SystemExit("Database locale non trovato. Avvia prima il server e crea l’account admin.")

    try:
        export = json.loads(source.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise SystemExit(f"Export JSON non leggibile: {error}") from error
    if not isinstance(export, dict):
        raise SystemExit("Il file deve contenere l’export JSON completo del database Firebase.")

    imported = {key: export[key] for key in ALLOWED_ROOTS if key in export}
    if not imported:
        raise SystemExit("Non ho trovato sessioni, memorie, bacheca o istruzioni nell’export.")
    profiles = set()
    for key in ("memories", "sessions"):
        section = imported.get(key)
        if section is None:
            continue
        if not isinstance(section, dict):
            raise SystemExit(f"La sezione {key} non ha il formato previsto.")
        if any(not PROFILE.fullmatch(name) for name in section):
            raise SystemExit(f"La sezione {key} contiene nomi profilo non validi.")
        if key == "sessions" and any(not isinstance(items, dict) for items in section.values()):
            raise SystemExit("La sezione sessions contiene un profilo non valido.")
        profiles.update(section)

    connection = sqlite3.connect(DATABASE, timeout=10)
    try:
        connection.execute("PRAGMA synchronous=FULL")
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute("SELECT data FROM state WHERE id = 1").fetchone()
        local_root = json.loads(row[0])
        conflicts = [key for key in imported if key in local_root and key != "sessions"]
        if conflicts:
            raise SystemExit(
                "Import annullato: il database locale contiene gia' "
                + ", ".join(conflicts)
                + ". Esegui prima un backup o svuota solo il database locale."
            )
        if "sessions" in imported and "sessions" in local_root:
            local_sessions = local_root["sessions"]
            imported_sessions = imported["sessions"]
            if not isinstance(local_sessions, dict):
                raise SystemExit("La sezione sessions locale non ha il formato previsto.")
            for profile, sessions in imported_sessions.items():
                existing = local_sessions.get(profile, {})
                if not isinstance(existing, dict):
                    raise SystemExit(
                        f"Le sessioni locali del profilo {profile} non hanno il formato previsto."
                    )
                if set(existing).intersection(sessions):
                    raise SystemExit(
                        f"Import annullato: alcuni ID sessione esistono gia' per il profilo {profile}."
                    )
            for profile, sessions in imported_sessions.items():
                local_sessions.setdefault(profile, {}).update(sessions)
            imported.pop("sessions")
        local_root.update(imported)
        connection.execute(
            "UPDATE state SET data = ? WHERE id = 1",
            (json.dumps(local_root, ensure_ascii=False, separators=(",", ":")),),
        )
        for profile in profiles:
            connection.execute(
                "INSERT OR IGNORE INTO profiles (name) VALUES (?)", (profile,)
            )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()

    print("Import locale completato.")
    print(f"Profili importati: {', '.join(sorted(profiles)) or 'nessuno'}")
    print("Firebase non e' stato modificato; conserva l’export in un luogo sicuro.")


if __name__ == "__main__":
    main()
