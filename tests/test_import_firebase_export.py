import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IMPORTER = ROOT / "scripts" / "import-firebase-export.py"


class FirebaseImportTests(unittest.TestCase):
    def test_imports_only_user_data_without_overwriting(self):
        with tempfile.TemporaryDirectory() as directory:
            local_app_data = Path(directory) / "appdata"
            data_directory = local_app_data / "Jarvis" / "data"
            data_directory.mkdir(parents=True)
            database = data_directory / "jarvis.sqlite3"
            connection = sqlite3.connect(database)
            connection.executescript(
                "CREATE TABLE state (id INTEGER PRIMARY KEY, data TEXT NOT NULL);"
                "INSERT INTO state (id, data) VALUES "
                "(1, '{\"sessions\":{\"David\":{\"local-session\":{\"message\":{\"text\":\"local\"}}}}}');"
                "CREATE TABLE profiles (name TEXT PRIMARY KEY);"
            )
            connection.close()
            source = Path(directory) / "firebase-export.json"
            source.write_text(
                json.dumps(
                    {
                        "sessions": {"David": {"s1": {"m1": {"text": "hello"}}}},
                        "memories": {"David": {"items": {"k1": {"text": "private"}}}},
                        "family_board": {},
                        "_security": {"admins": {"secret-uid": True}},
                    }
                ),
                encoding="utf-8",
            )
            environment = os.environ.copy()
            environment["LOCALAPPDATA"] = str(local_app_data)
            result = subprocess.run(
                [sys.executable, str(IMPORTER), str(source)],
                cwd=ROOT,
                env=environment,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            connection = sqlite3.connect(database)
            imported = json.loads(connection.execute("SELECT data FROM state").fetchone()[0])
            profiles = connection.execute("SELECT name FROM profiles").fetchall()
            connection.close()
            self.assertEqual(imported["sessions"]["David"]["s1"]["m1"]["text"], "hello")
            self.assertEqual(
                imported["sessions"]["David"]["local-session"]["message"]["text"],
                "local",
            )
            self.assertNotIn("_security", imported)
            self.assertEqual(profiles, [("David",)])

            result = subprocess.run(
                [sys.executable, str(IMPORTER), str(source)],
                cwd=ROOT,
                env=environment,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Import annullato", result.stderr)


if __name__ == "__main__":
    unittest.main()
