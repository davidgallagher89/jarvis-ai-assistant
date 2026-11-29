import email.message
import os
import sqlite3
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

import jarvis_tools
import local_server


def _write_emlx(path: Path, msg: email.message.EmailMessage):
    raw = msg.as_bytes()
    plist_trailer = b'<?xml version="1.0" encoding="UTF-8"?>\n<plist version="1.0"><dict></dict></plist>\n'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(f"{len(raw)}\n".encode("ascii") + raw + plist_trailer)


def _build_synthetic_mail_fixture(root: Path):
    mail_v10 = root / "Mail" / "V10"
    mail_data = mail_v10 / "MailData"
    mail_data.mkdir(parents=True, exist_ok=True)

    # 1. Accounts4.sqlite (iCloud, Google/Gmail, Outlook)
    acc_db = root / "Accounts4.sqlite"
    with sqlite3.connect(str(acc_db)) as ac:
        ac.execute(
            "CREATE TABLE ZACCOUNT (Z_PK INTEGER PRIMARY KEY, ZIDENTIFIER TEXT, "
            "ZACCOUNTDESCRIPTION TEXT, ZUSERNAME TEXT, ZPARENTACCOUNT INTEGER)"
        )
        ac.execute("INSERT INTO ZACCOUNT VALUES (1, 'UUID-ICLOUD-PARENT', 'iCloud', 'david@icloud.com', NULL)")
        ac.execute("INSERT INTO ZACCOUNT VALUES (2, 'UUID-ICLOUD-IMAP', '', '', 1)")
        ac.execute("INSERT INTO ZACCOUNT VALUES (3, 'UUID-GOOGLE-IMAP', 'Google', 'davidgallagher89@gmail.com', NULL)")
        ac.execute("INSERT INTO ZACCOUNT VALUES (4, 'UUID-OUTLOOK-EWS', 'Outlook', 'david@outlook.it', NULL)")
        ac.commit()

    # 2. Envelope Index SQLite (schema Apple Mail V10)
    idx = mail_data / "Envelope Index"
    with sqlite3.connect(str(idx)) as db:
        db.executescript(
            """
            CREATE TABLE mailboxes (ROWID INTEGER PRIMARY KEY, url TEXT, total_count INTEGER);
            CREATE TABLE subjects (ROWID INTEGER PRIMARY KEY, subject TEXT);
            CREATE TABLE addresses (ROWID INTEGER PRIMARY KEY, address TEXT, comment TEXT);
            CREATE TABLE summaries (ROWID INTEGER PRIMARY KEY, summary TEXT);
            CREATE TABLE messages (
                ROWID INTEGER PRIMARY KEY,
                message_id INTEGER,
                subject INTEGER,
                sender INTEGER,
                date_sent INTEGER,
                date_received INTEGER,
                mailbox INTEGER,
                deleted INTEGER DEFAULT 0,
                read INTEGER DEFAULT 1,
                flagged INTEGER DEFAULT 0,
                size INTEGER DEFAULT 1000,
                summary INTEGER
            );
            CREATE TABLE attachments (ROWID INTEGER PRIMARY KEY, message INTEGER, name TEXT);
            CREATE TABLE recipients (ROWID INTEGER PRIMARY KEY, message INTEGER, address INTEGER, type INTEGER);
            """
        )
        db.executemany(
            "INSERT INTO mailboxes VALUES (?, ?, ?)",
            [
                (1, "imap://UUID-ICLOUD-IMAP/INBOX", 10),
                (2, "imap://UUID-GOOGLE-IMAP/INBOX", 10),
                (3, "imap://UUID-GOOGLE-IMAP/%5BGmail%5D/Tutti%20i%20messaggi", 10),
                (4, "ews://UUID-OUTLOOK-EWS/Inbox", 10),
                (5, "imap://UUID-GOOGLE-IMAP/%5BGmail%5D/Cestino", 2),
            ],
        )
        db.executemany(
            "INSERT INTO subjects VALUES (?, ?)",
            [
                (1, "Ricevuta pagamento Publiacqua luglio 2026"),
                (2, "Fattura Amazon ordine #404-123456"),
                (3, "Preventivo lavori casa"),
                (4, "Conferma pagamento bolletta luce Enel"),
                (5, "Ricevuta cancellata nel cestino"),
            ],
        )
        db.executemany(
            "INSERT INTO addresses VALUES (?, ?, ?)",
            [
                (1, "noreply@publiacqua.it", "Publiacqua"),
                (2, "auto-confirm@amazon.it", "Amazon.it"),
                (3, "idraulico@rossi.it", "Mario Rossi"),
                (4, "servizioclienti@enel.it", "Enel Energia"),
            ],
        )
        db.executemany(
            "INSERT INTO summaries VALUES (?, ?)",
            [
                (1, "Gentile cliente, in allegato la ricevuta del pagamento."),
                (2, "Grazie per il tuo ordine Amazon del 2026."),
                (3, "Ciao David, come d'accordo ti mando i dettagli."),
                (4, "Bolletta energia elettrica periodo agosto 2026."),
                (5, "Vecchia ricevuta eliminata."),
            ],
        )
        ts_2026_jul = int(datetime(2026, 7, 12, 10, 30).timestamp())
        ts_2026_mar = int(datetime(2026, 3, 5, 14, 0).timestamp())
        ts_2021_nov = int(datetime(2021, 11, 18, 9, 15).timestamp())
        ts_2026_aug = int(datetime(2026, 8, 20, 18, 45).timestamp())
        db.executemany(
            "INSERT INTO messages (ROWID, message_id, subject, sender, date_sent, date_received, mailbox, deleted, flagged, summary) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                # 101: iCloud 2026 ricevuta con allegato PDF embedded + pixel inline da scartare
                (101, 9001, 1, 1, ts_2026_jul, ts_2026_jul, 1, 0, 1, 1),
                # 102: Gmail INBOX 2026 ricevuta HTML-only (senza allegati)
                (102, 9002, 2, 2, ts_2026_mar, ts_2026_mar, 2, 0, 0, 2),
                # 103: DUPLICATO Gmail in [Gmail]/Tutti i messaggi (stesso message_id 9002!)
                (103, 9002, 2, 2, ts_2026_mar, ts_2026_mar, 3, 0, 0, 2),
                # 104: Gmail 2021 mail con parola 'Vaillant' SOLO nel corpo .emlx (non in oggetto/summary!)
                (104, 9003, 3, 3, ts_2021_nov, ts_2021_nov, 2, 0, 0, 3),
                # 105: Outlook 2026 bolletta .partial.emlx con allegato esterno in Attachments/105/2/bolletta_enel.pdf
                (105, 9004, 4, 4, ts_2026_aug, ts_2026_aug, 4, 0, 0, 4),
                # 106: Cestino 2026 (deve essere esclusa di default)
                (106, 9005, 5, 1, ts_2026_jul, ts_2026_jul, 5, 0, 0, 5),
            ],
        )
        db.executemany(
            "INSERT INTO attachments VALUES (?, ?, ?)",
            [
                (1, 101, "ricevuta_publiacqua_2026.pdf"),
                (2, 105, "bolletta_enel_ago2026.pdf"),
            ],
        )
        db.commit()

    # 3. File .emlx reali su disco
    # 101: embedded PDF + tiny inline pixel
    m101 = email.message.EmailMessage()
    m101["Subject"] = "Ricevuta pagamento Publiacqua luglio 2026"
    m101["From"] = "Publiacqua <noreply@publiacqua.it>"
    m101["To"] = "david@icloud.com"
    m101.set_content("In allegato la ricevuta ufficiale del pagamento 2026.")
    m101.add_related(b"\x89PNG\r\n\x1a\nTINYPIXEL", maintype="image", subtype="png", cid="<pixel@tracker>", filename="pixel.png")
    m101.add_attachment(b"%PDF-1.4\n%FakePDFRicevutaPubliacqua2026\n", maintype="application", subtype="pdf", filename="ricevuta_publiacqua_2026.pdf")
    _write_emlx(mail_v10 / "UUID-ICLOUD-IMAP" / "INBOX.mbox" / "STORE1" / "Data" / "Messages" / "101.emlx", m101)

    # 102: HTML-only Amazon receipt
    m102 = email.message.EmailMessage()
    m102["Subject"] = "Fattura Amazon ordine #404-123456"
    m102["From"] = "Amazon.it <auto-confirm@amazon.it>"
    m102["To"] = "davidgallagher89@gmail.com"
    m102.set_content("Ordine confermato: 89,90 EUR")
    m102.add_alternative("<html><body><h2>Ricevuta Amazon 2026</h2><p>Totale pagato: 89,90 EUR</p></body></html>", subtype="html")
    _write_emlx(mail_v10 / "UUID-GOOGLE-IMAP" / "INBOX.mbox" / "STORE2" / "Data" / "Messages" / "102.emlx", m102)

    # 104: 2021 email with keyword 'Vaillant' ONLY in body
    m104 = email.message.EmailMessage()
    m104["Subject"] = "Preventivo lavori casa"
    m104["From"] = "Mario Rossi <idraulico@rossi.it>"
    m104["To"] = "davidgallagher89@gmail.com"
    m104.set_content("Ciao David, per la caldaia Vaillant ecoTEC pro il costo montaggio è 2.150 euro IVA inclusa.")
    _write_emlx(mail_v10 / "UUID-GOOGLE-IMAP" / "INBOX.mbox" / "STORE2" / "Data" / "Messages" / "104.emlx", m104)

    # 105: partial.emlx + external attachment directory
    m105 = email.message.EmailMessage()
    m105["Subject"] = "Conferma pagamento bolletta luce Enel"
    m105["From"] = "Enel Energia <servizioclienti@enel.it>"
    m105["To"] = "david@outlook.it"
    m105.set_content("Ecco la tua bolletta luce pagata.")
    _write_emlx(mail_v10 / "UUID-OUTLOOK-EWS" / "Inbox.mbox" / "STORE3" / "Data" / "Messages" / "105.partial.emlx", m105)
    ext_att = mail_v10 / "UUID-OUTLOOK-EWS" / "Inbox.mbox" / "STORE3" / "Data" / "Attachments" / "105" / "2" / "bolletta_enel_ago2026.pdf"
    ext_att.parent.mkdir(parents=True, exist_ok=True)
    ext_att.write_bytes(b"%PDF-1.4\n%FakePDFBollettaEnel2026\n")

    # 4. Cartella Google Drive simulata con 2026_ARCHIVIO_RICEVUTE
    drive_root = root / "FakeGoogleDrive" / "Il mio Drive"
    (drive_root / "2026_ARCHIVIO_RICEVUTE" / "00_archivio_ricevute").mkdir(parents=True, exist_ok=True)
    return mail_v10.parent, acc_db, drive_root


class MailAgentAndHonestyTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.root = Path(self.tmpdir.name)
        self.mail_root, self.acc_db, self.drive_root = _build_synthetic_mail_fixture(self.root)
        self.env_patch = mock.patch.dict(
            os.environ,
            {
                "JARVIS_MAIL_ROOT": str(self.mail_root),
                "JARVIS_ACCOUNTS_DB": str(self.acc_db),
                "JARVIS_DRIVE_ROOT": str(self.drive_root),
            },
        )
        self.env_patch.start()
        with jarvis_tools._MAIL_LOCK:
            jarvis_tools._MAIL_EMLX_CACHE["root"] = ""
            jarvis_tools._MAIL_EMLX_CACHE["emlx_map"] = {}
            jarvis_tools._MAIL_EMLX_CACHE["att_map"] = {}

    def tearDown(self):
        self.env_patch.stop()
        self.tmpdir.cleanup()

    def test_01_list_accounts_maps_icloud_google_outlook_and_years(self):
        res = jarvis_tools.manage_mail("list_accounts")
        self.assertTrue(res["ok"])
        self.assertEqual(res["accounts_count"], 3)
        labels = " ".join(a["account"] for a in res["accounts"]).lower()
        self.assertIn("icloud", labels)
        self.assertIn("google", labels)
        self.assertIn("outlook", labels)
        self.assertTrue(res["google_drive_ready"])

    def test_02_deep_search_finds_old_email_by_body_only_keyword(self):
        res = jarvis_tools.manage_mail(
            "search_emails",
            query="Vaillant",
            year="2021",
        )
        self.assertTrue(res["ok"])
        self.assertEqual(res["total_found"], 1)
        self.assertEqual(res["emails"][0]["message_id"], 104)
        self.assertEqual(res["emails"][0]["matched_in"], "corpo_email")
        self.assertIn("Vaillant", res["emails"][0]["snippet"])

    def test_03_search_receipts_2026_dedup_gmail_and_excludes_trash(self):
        # Anche al plurale ('ricevute|fatture|bollette') deve trovare 101 (iCloud), 102 (Gmail deduplicata), 105 (Outlook) e NON 106 (Cestino)
        res = jarvis_tools.manage_mail(
            "search_emails",
            query="ricevute|fatture|bollette",
            year="2026",
            account="icloud, google e outlook",
        )
        self.assertTrue(res["ok"])
        ids = {e["message_id"] for e in res["emails"]}
        self.assertEqual(ids, {101, 102, 105})

        # Verifica alias ASR 'cloud' -> iCloud
        res_ic = jarvis_tools.manage_mail("search_emails", query="ricevute", year="2026", account="cloud")
        self.assertEqual([e["message_id"] for e in res_ic["emails"]], [101])

        # Verifica che 'ricevute'/'ricevuta' NON faccia falsi positivi su 'hai ricevuto questa email'
        compiled = jarvis_tools._compile_mail_query("ricevute")
        self.assertTrue(jarvis_tools._matches_compiled_query("ricevuta del pagamento", compiled))
        self.assertFalse(jarvis_tools._matches_compiled_query("hai ricevuto questa email perche hai usato google", compiled))

    def test_08_remote_http_500_never_reports_macbook_offline(self):
        import io
        import urllib.error
        fake_err = urllib.error.HTTPError(
            "http://127.0.0.1:8771/api/internal/agent",
            500,
            "Internal Server Error",
            {},
            io.BytesIO(b'{"error":"Errore test interno"}'),
        )
        with mock.patch.dict(os.environ, {"JARVIS_REMOTE_AGENT_URL": "http://127.0.0.1:8771/api/internal/agent"}):
            with mock.patch.object(jarvis_tools.urllib.request, "urlopen", side_effect=fake_err):
                res = jarvis_tools.run_tool("manage_mail", {"action": "list_accounts"})
        self.assertFalse(res["ok"])
        self.assertFalse(res.get("macbook_offline", False))
        self.assertEqual(res.get("remote_http_error"), 500)
        self.assertNotIn("SPENTO", res.get("error", "").upper())

    def test_09_general_action_bluff_and_socket_timeout_and_shallow_git_clone(self):
        import socket
        # 1. Tutte le frasi bluff della sessione reale 20:51-21:00 devono essere bloccate se executed_names è vuoto
        for lie in (
            "Visto che hai chiesto di aprirlo, te lo apro subito sul browser e cloniamo il repository sul desktop.",
            "Adesso non ho più scuse, ti scarico subito quel benedetto CrewAI sul desktop.",
            "Ci metto un secondo a clonarlo come si deve da zero con un comando pulito.",
            "Ora sblocco davvero la situazione e ci metto mano come si deve.",
            "Intanto ti ho aperto la pagina e clonato il repository sul desktop.",
        ):
            reason, corr = local_server._detect_hallucinated_response(lie, tool_audit=[], user_text="Avvisami quando l'hai fatto")
            self.assertEqual(reason, "fake_general_action_bluff", f"Non bloccata: {lie}")
            self.assertIsNotNone(corr)

        # 2. socket.timeout su _try_remote_macbook_agent NON deve dire MacBook spento né dare colpa al tunnel SSH
        with mock.patch.dict(os.environ, {"JARVIS_REMOTE_AGENT_URL": "http://127.0.0.1:8771/api/internal/agent"}):
            with mock.patch.object(jarvis_tools.urllib.request, "urlopen", side_effect=socket.timeout("timed out")):
                res = jarvis_tools.run_tool("run_dev_command", {"command": "git status"})
        self.assertFalse(res["ok"])
        self.assertFalse(res.get("macbook_offline", False))
        self.assertIn("tunnel SSH sono attivi", res.get("error", ""))

        # 3. run_dev_command su 'git clone' inietta automaticamente --depth 1 --single-branch e GIT_TERMINAL_PROMPT=0
        captured = {}
        def fake_run(tokens, cwd=None, capture_output=True, text=True, timeout=None, env=None):
            captured["tokens"] = tokens
            captured["timeout"] = timeout
            captured["git_prompt"] = (env or {}).get("GIT_TERMINAL_PROMPT")
            m = mock.Mock()
            m.returncode = 0
            m.stdout = "Cloning..."
            m.stderr = ""
            return m
        with mock.patch.object(jarvis_tools.subprocess, "run", side_effect=fake_run):
            r_git = jarvis_tools.run_dev_command("git clone https://github.com/crewAIInc/crewAI.git", folder="Desktop")
        self.assertTrue(r_git["ok"])
        self.assertIn("--depth", captured["tokens"])
        self.assertIn("1", captured["tokens"])
        self.assertIn("--single-branch", captured["tokens"])
        self.assertEqual(captured["git_prompt"], "0")
        self.assertEqual(captured["timeout"], 180)

    def test_10_fake_tunnel_excuse_and_unfulfilled_next_step_and_audio_settings(self):
        # 1. Scusa inventata sul tunnel quando mbp_online=True e nessun tool è andato offline -> BLOCCATA
        r1, c1 = local_server._detect_hallucinated_response(
            "Visto? Te l'avevo detto che senza le braccia operative collegate non si muove una foglia. Il tunnel sta ancora facendo i capricci.",
            tool_audit=[],
            user_text="Non vedo nessuna sezione dell'audio.",
            mbp_online=True,
        )
        self.assertEqual(r1, "fake_tunnel_offline_excuse")
        self.assertIsNotNone(c1)

        # 2. Se mbp_online=False (davvero spento), la risposta è consentita
        r_off, _ = local_server._detect_hallucinated_response(
            "Il MacBook Pro è spento o scollegato, accendilo e lo faccio.",
            tool_audit=[],
            user_text="Apri audio",
            mbp_online=False,
        )
        self.assertIsNone(r_off)

        # 3. Promessa non eseguita 'adesso ci arrivo' dopo aver chiamato solo manage_app -> BLOCCATA
        r2, c2 = local_server._detect_hallucinated_response(
            "Ecco aperte le impostazioni di sistema, adesso ci arrivo a quella sezione dell'audio così la smetti di brontolare.",
            tool_audit=[{"name": "manage_app", "ok": True, "permission_error": False, "offline_or_timeout": False}],
            user_text="Apri le preferenze di sistema e vai all'audio",
            mbp_online=True,
        )
        self.assertEqual(r2, "unfulfilled_next_step")
        self.assertIsNotNone(c2)

        # 4. Verifica mapping URI deep-link per audio/microfono
        self.assertEqual(
            jarvis_tools._MACOS_SETTINGS_URIS["audio"],
            "x-apple.systempreferences:com.apple.Sound-Settings.extension",
        )
        self.assertEqual(
            jarvis_tools._MACOS_SETTINGS_URIS["microfono"],
            "x-apple.systempreferences:com.apple.Sound-Settings.extension",
        )

    def test_04_read_email_reads_embedded_and_external_attachments(self):
        r101 = jarvis_tools.manage_mail("read_email", message_id=101)
        self.assertTrue(r101["ok"])
        self.assertIn("ricevuta ufficiale", r101["body_excerpt"])
        # Pixel inline piccolo escluso, PDF mantenuto
        self.assertEqual([a["filename"] for a in r101["attachments"]], ["ricevuta_publiacqua_2026.pdf"])

        r105 = jarvis_tools.manage_mail("read_email", message_id=105)
        self.assertTrue(r105["ok"])
        self.assertEqual([a["filename"] for a in r105["attachments"]], ["bolletta_enel_ago2026.pdf"])
        self.assertTrue(r105["attachments"][0]["local_available"])

    def test_05_export_emails_to_fuzzy_google_drive_folder_and_dedup(self):
        res = jarvis_tools.manage_mail(
            "export_emails",
            query="ricevute|fatture|bollette",
            year="2026",
            destination_folder="Archivio Ricevute",
            body_format="html",  # veloce e deterministico nei test
        )
        self.assertTrue(res["ok"])
        self.assertEqual(res["status"], "completed")
        dest = Path(res["destination_folder"])
        self.assertEqual(dest.name, "2026_ARCHIVIO_RICEVUTE")
        self.assertEqual(res["saved_count"], 3)
        saved_names = sorted(p.name for p in dest.iterdir() if p.is_file())
        self.assertTrue(any("ricevuta_publiacqua_2026.pdf" in n for n in saved_names))
        self.assertTrue(any("bolletta_enel_ago2026.pdf" in n for n in saved_names))
        self.assertTrue(any(n.endswith(".html") and "Amazon" in n for n in saved_names))

        # Rieseguire lo stesso export non deve duplicare i file già salvati
        res2 = jarvis_tools.manage_mail(
            "export_emails",
            query="ricevute|fatture|bollette",
            year="2026",
            destination_folder="Archivio Ricevute",
            body_format="html",
        )
        self.assertTrue(res2["ok"])
        self.assertEqual(res2["saved_count"], 0)
        self.assertEqual(res2["already_existed_count"], 3)

    def test_06_honest_permission_error_when_mail_blocked(self):
        with mock.patch.object(Path, "iterdir", side_effect=PermissionError("Operation not permitted")):
            res = jarvis_tools.manage_mail("search_emails", query="test", year="2026")
        self.assertFalse(res["ok"])
        self.assertTrue(res.get("full_disk_access_missing"))
        self.assertIn("Accesso completo al disco", res["error"])

    def test_07_anti_bluff_guardrail_blocks_lies_and_allows_real_tool_results(self):
        # 1. Scusa inventata sui permessi senza errore reale -> BLOCCATA
        reason, corr = local_server._detect_hallucinated_response(
            "Il mio limite è che senza i permessi di Accessibilità attivi sul tuo Mac il cursore non si muove.",
            tool_audit=[],
            user_text="Dimmi qual è il tuo limite",
        )
        self.assertEqual(reason, "fake_permission_excuse")
        self.assertIsNotNone(corr)

        # 2. Stessa risposta DOPO un errore reale di permesso -> CONSENTITA
        reason_ok, _ = local_server._detect_hallucinated_response(
            "Senza i permessi di Accesso completo al disco non riesco a leggere le email.",
            tool_audit=[{"name": "manage_mail", "ok": False, "permission_error": True}],
            user_text="Cerca le ricevute del 2026",
        )
        self.assertIsNone(reason_ok)

        # 3. Bluff email dopo aver chiamato solo manage_app -> BLOCCATO
        reason_mail, _ = local_server._detect_hallucinated_response(
            "Ecco, ti ho aperto Mail. Adesso la guardo io la posta: seleziono le ricevute del 2026 e le scarico una alla volta.",
            tool_audit=[{"name": "manage_app", "ok": True, "permission_error": False}],
            user_text="Scarica le ricevute dalla mail",
        )
        self.assertEqual(reason_mail, "fake_mail_action")

        # 4. Bluff mouse senza aver chiamato control_mouse -> BLOCCATO
        reason_mouse, _ = local_server._detect_hallucinated_response(
            "Ho l'app Mail davanti agli occhi, adesso uso il cursore per cercarle una per una.",
            tool_audit=[],
            user_text="Usa il mouse per farlo",
        )
        self.assertEqual(reason_mouse, "fake_mouse_screen_action")

        # 5. Test end-to-end su chat_rounds: il modello mente al round 0 -> il guardrail forza il round 1 -> chiama davvero manage_mail!
        fake_rounds = [
            ([{"text": "Adesso cerco tra le mail del 2021 e ti trovo subito la fattura."}], {}),
            ([{"functionCall": {"name": "manage_mail", "args": {"action": "search_emails", "query": "Vaillant", "year": "2021"}}}], {}),
            ([{"text": "Ho trovato la mail di Mario Rossi del 18 novembre 2021 sulla caldaia Vaillant."}], {}),
        ]
        with mock.patch.object(local_server, "plain_round", side_effect=fake_rounds):
            parts, _usage = local_server.chat_rounds(
                "fake-key",
                "system",
                [{"role": "user", "parts": [{"text": "Cercami la mail del 2021 sulla Vaillant"}]}],
                user_text="Cercami la mail del 2021 sulla Vaillant",
            )
        final_txt = "".join(p.get("text", "") for p in parts)
        self.assertIn("Mario Rossi", final_txt)
        self.assertIn("Vaillant", final_txt)

    def test_11_live_coding_code_and_run_and_guardrails(self):
        # 1. Rifiuto pigro ("che cazzo ne so dove... vallo a pescare") -> BLOCCATO
        r_lazy, _ = local_server._detect_hallucinated_response(
            "Ma che cazzo ne so dove hai infilato quel microfono, vallo a pescare tra le preferenze di sistema.",
            tool_audit=[],
            user_text="Dov'è che uso il microfono sul Mac?",
            mbp_online=True,
        )
        self.assertEqual(r_lazy, "lazy_refusal_on_action")

        # 2. Bluff scrittura file in VS Code senza manage_files -> BLOCCATO
        r_code, _ = local_server._detect_hallucinated_response(
            "Ti ho appena creato il file lezione1.py e aperto in Visual Studio Code:\n```python\nprint('ciao')\n```",
            tool_audit=[],
            user_text="Scriviamo un file python per studiare insieme",
            mbp_online=True,
        )
        self.assertEqual(r_code, "unwritten_live_code")

        # 3. find_relevant_past_exchanges filtra via vecchie scuse del modello ("tunnel fa i capricci")
        import time
        now_ms = int(time.time() * 1000)
        fake_root = {
            "sessions": {
                "David": {
                    "sess_old": {
                        "m1": {"role": "user", "text": "Non vedo la sezione audio", "timestamp": now_ms - 60000},
                        "m2": {"role": "model", "text": "Il tunnel sta ancora facendo i capricci senza le braccia operative.", "timestamp": now_ms - 59000},
                    }
                }
            }
        }
        past = local_server.find_relevant_past_exchanges(fake_root, "David", "sezione audio")
        self.assertNotIn("capricci", past)

        # 4. manage_files(action="code_and_run") crea il file, simula input() ed esegue lo script
        with tempfile.TemporaryDirectory() as tmp_lab:
            old_skip = os.environ.get("JARVIS_SKIP_EDITOR_OPEN")
            os.environ["JARVIS_SKIP_EDITOR_OPEN"] = "1"
            try:
                res = jarvis_tools.manage_files(
                    action="code_and_run",
                    folder=tmp_lab,
                    query="lezione_input.py",
                    content="nome = input('Nome: ')\nprint('Ciao', nome)\n",
                )
                self.assertTrue(res["ok"])
                self.assertTrue(res.get("executed"))
                self.assertEqual(res.get("returncode"), 0)
                self.assertIn("Ciao David", res.get("stdout", ""))
            finally:
                if old_skip is None:
                    os.environ.pop("JARVIS_SKIP_EDITOR_OPEN", None)
                else:
                    os.environ["JARVIS_SKIP_EDITOR_OPEN"] = old_skip

    def test_12_level0_router_direct_orchestrator_worker_isolation(self):
        # 1. Comandi reali di David che ieri fallivano -> DIRECT (0 chiamate AI)
        t1, r1 = local_server.classify_route_tier("Mi trovi sul Mac, dov'è che io uso il microfono?")
        self.assertEqual(t1, "direct")
        self.assertEqual(
            local_server.parse_direct_mac_command("Mi trovi sul Mac, dov'è che io uso il microfono?"),
            {"kind": "audio_devices"},
        )

        t2, r2 = local_server.classify_route_tier(
            "Se io ti chiedo di fare questa cosa, vuol dire che voglio che tu apri le preferenze di sistema e vai all'audio."
        )
        self.assertEqual(t2, "direct")
        self.assertEqual(
            local_server.parse_direct_mac_command(
                "Se io ti chiedo di fare questa cosa, vuol dire che voglio che tu apri le preferenze di sistema e vai all'audio."
            ),
            {"kind": "open_settings", "section": "audio"},
        )

        # 2. Chiacchiere / meteo / ATOM Echo -> WORKER (NON consuma mai le 20 chiamate smart!)
        t3, _ = local_server.classify_route_tier("Ciao Jarvis, come stai? Che tempo fa oggi?")
        self.assertEqual(t3, "worker")
        t_atom, _ = local_server.classify_route_tier(
            "Scrivimi uno script python",
            client_source="M5Stack ATOM Echo",
        )
        self.assertEqual(t_atom, "worker")

        # 3. Codice / studio / nuovi tool / export mail -> ORCHESTRATOR (gemini-3.6-flash)
        t4, _ = local_server.classify_route_tier("Scriviamo insieme uno script Python per studiare i cicli for su VS Code")
        self.assertEqual(t4, "orchestrator")
        t5, _ = local_server.classify_route_tier("Crearmi un nuovo tool per convertire immagini")
        self.assertEqual(t5, "orchestrator")

        # 4. Follow-up breve dentro una sessione di coding -> ORCHESTRATOR
        prev_contents = [
            {"role": "user", "parts": [{"text": "Crea lezione_01.py"}]},
            {"role": "model", "parts": [{"text": "Ho aperto lezione_01.py in Laboratorio_Codice su Visual Studio Code."}]},
            {"role": "user", "parts": [{"text": "Modifica la riga 5 aggiungendo un altro esempio"}]},
        ]
        t6, r6 = local_server.classify_route_tier(
            "Modifica la riga 5 aggiungendo un altro esempio",
            contents=prev_contents,
        )
        self.assertEqual(t6, "orchestrator")
        self.assertEqual(r6, "coding_session_followup")

        # 5. Verifica che _can_try_smart_model rispetti rigorosamente _ROUTE_CTX.allow_smart
        old_env = os.environ.pop("JARVIS_MODEL", None)
        old_cd = dict(local_server._MODEL_COOLDOWN_UNTIL)
        local_server._MODEL_COOLDOWN_UNTIL.clear()
        try:
            local_server._ROUTE_CTX.allow_smart = False
            self.assertFalse(local_server._can_try_smart_model())
            local_server._ROUTE_CTX.allow_smart = True
            self.assertTrue(local_server._can_try_smart_model())
        finally:
            local_server._ROUTE_CTX.allow_smart = False
            local_server._MODEL_COOLDOWN_UNTIL.clear()
            local_server._MODEL_COOLDOWN_UNTIL.update(old_cd)
            if old_env is not None:
                os.environ["JARVIS_MODEL"] = old_env

        # 6. Direct fast-path quando MBP è offline: risposta onesta immediata con 0 chiamate AI
        res_off = local_server.try_fast_mac_command("Che microfono sto usando?", mbp_online=False)
        self.assertIsNotNone(res_off)
        self.assertIn("spento", res_off[0].lower())
        self.assertEqual(res_off[1]["routeTier"], "direct")
        self.assertEqual(res_off[1]["totalTokenCount"], 0)

    def test_13_vscode_live_eye_syntax_checkers_and_tutor_trigger(self):
        # 1. SQL syntax checker: errore reale (virgola mancante) -> rilevato; MySQL valido -> OK
        bad_sql = "CREATE TABLE utenti (\n  id INT AUTO_INCREMENT PRIMARY KEY\n  nome VARCHAR(100)\n);"
        sc_bad_sql = jarvis_tools._analyze_code_syntax("esercizio.sql", bad_sql)
        self.assertFalse(sc_bad_sql["ok"])
        self.assertTrue(len(sc_bad_sql["errors"]) >= 1)

        good_sql = (
            "CREATE TABLE utenti (\n"
            "  id INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,\n"
            "  nome VARCHAR(100) NOT NULL,\n"
            "  email VARCHAR(150) UNIQUE,\n"
            "  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP\n"
            ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;"
        )
        sc_good_sql = jarvis_tools._analyze_code_syntax("esercizio.sql", good_sql)
        self.assertTrue(sc_good_sql["ok"], f"Errore inatteso su MySQL valido: {sc_good_sql}")

        # DELETE senza WHERE -> warning di sicurezza
        warn_sql = "DELETE FROM utenti;"
        sc_warn_sql = jarvis_tools._analyze_code_syntax("esercizio.sql", warn_sql)
        self.assertTrue(any("WHERE" in w for w in sc_warn_sql["warnings"]))

        # 2. PHP/Laravel checker: manca <?php e parentesi sbilanciata -> rilevati
        bad_php = "class UserController {\n  public function index() {\n    return view('users');\n"
        sc_bad_php = jarvis_tools._analyze_code_syntax("UserController.php", bad_php)
        self.assertFalse(sc_bad_php["ok"])
        self.assertTrue(any("<?php" in e for e in sc_bad_php["errors"]))

        # 3. React/JSX checker: class= invece di className= e useState senza import -> warning precisi
        react_jsx = "export default function Card() {\n  const [n, setN] = useState(0);\n  return <div class=\"box\" onclick={() => setN(n+1)}>{n}</div>;\n}\n"
        sc_jsx = jarvis_tools._analyze_code_syntax("Card.jsx", react_jsx)
        self.assertEqual(sc_jsx["language"], "react_jsx")
        self.assertTrue(any("className" in w for w in sc_jsx["warnings"]))
        self.assertTrue(any("onClick" in w for w in sc_jsx["warnings"]))
        self.assertTrue(any("useState" in w for w in sc_jsx["warnings"]))

        # 4. Trigger 'fatto' in sessione Tutor Laravel/React/SQL -> True + ORCHESTRATOR
        tutor_hist = [
            {"role": "user", "parts": [{"text": "Insegnami a fare una tabella SQL per phpMyAdmin su VS Code"}]},
            {"role": "model", "parts": [{"text": "Crea la tabella utenti con id e nome in esercizio_01_sql.sql, poi dimmi fatto!"}]},
            {"role": "user", "parts": [{"text": "Fatto"}]},
        ]
        self.assertTrue(local_server.detect_vscode_review_trigger("Fatto", contents=tutor_hist))
        tier_f, reason_f = local_server.classify_route_tier("Fatto", contents=tutor_hist)
        self.assertEqual(tier_f, "orchestrator")
        self.assertEqual(reason_f, "vscode_live_review")

        # 5. 'Fatto' in una chat NON di coding -> NON attiva l'occhio VS Code
        casual_hist = [
            {"role": "user", "parts": [{"text": "Ricordami di comprare il latte"}]},
            {"role": "model", "parts": [{"text": "Segnato, appena lo compri dimmelo."}]},
            {"role": "user", "parts": [{"text": "Fatto"}]},
        ]
        self.assertFalse(local_server.detect_vscode_review_trigger("Fatto", contents=casual_hist))

        # 6. Richiesta esplicita anche senza cronologia -> True
        self.assertTrue(local_server.detect_vscode_review_trigger("Guarda cosa ho scritto su VS Code", contents=[]))
        self.assertTrue(local_server.detect_vscode_review_trigger("Fatto, controlla", contents=[]))

        # 7. Protezione file sensibili (.env non deve mai essere letto da read_vscode_active)
        self.assertTrue(jarvis_tools._is_sensitive_code_file("/Users/david_vella/Desktop/ProgettoEsame/backend/.env"))
        self.assertFalse(jarvis_tools._is_sensitive_code_file("/Users/david_vella/Desktop/Laboratorio_Codice/esercizio_01_sql.sql"))

    def test_14_vscode_side_board_quality_gate_and_comparison(self):
        # 1. Naming paired lavagna _jarvis (anche per .blade.php!)
        self.assertEqual(
            jarvis_tools._paired_jarvis_board_path("/tmp/esercizio_01.sql").name,
            "esercizio_01_jarvis.sql",
        )
        self.assertEqual(
            jarvis_tools._paired_jarvis_board_path("/tmp/home.blade.php").name,
            "home_jarvis.blade.php",
        )
        self.assertTrue(jarvis_tools._is_jarvis_board_path("/tmp/home_jarvis.blade.php"))
        self.assertFalse(jarvis_tools._is_jarvis_board_path("/tmp/home.blade.php"))

        # 2. Quality Gate anti-cazzate: blocca Jarvis se prova a scrivere SQL rotto o React con class= sulla lavagna!
        with tempfile.TemporaryDirectory() as tmp_board:
            old_skip = os.environ.get("JARVIS_SKIP_EDITOR_OPEN")
            os.environ["JARVIS_SKIP_EDITOR_OPEN"] = "1"
            try:
                fake_student = Path(tmp_board) / "tabella.sql"
                fake_student.write_text("-- spazio David\n", encoding="utf-8")
                with mock.patch.object(
                    jarvis_tools,
                    "_list_vscode_windows",
                    return_value=([(1, "tabella.sql", str(fake_student))], ""),
                ):
                    bad_res = jarvis_tools.write_vscode_side_board(
                        "CREATE TABLE utenti (\n  id INT PRIMARY KEY\n  nome VARCHAR(50)\n);"
                    )
                    self.assertFalse(bad_res["ok"])
                    self.assertTrue(bad_res.get("quality_gate_rejected"))
                    self.assertFalse((Path(tmp_board) / "tabella_jarvis.sql").exists())

                    # Codice pulito -> passa il Quality Gate e NON tocca il file di David!
                    good_code = "CREATE TABLE utenti (\n  id INT AUTO_INCREMENT PRIMARY KEY,\n  nome VARCHAR(50) NOT NULL\n);\n"
                    good_res = jarvis_tools.write_vscode_side_board(good_code)
                    self.assertTrue(good_res["ok"])
                    self.assertEqual(good_res["board_file"], "tabella_jarvis.sql")
                    self.assertEqual(fake_student.read_text(encoding="utf-8"), "-- spazio David\n")
                    self.assertEqual((Path(tmp_board) / "tabella_jarvis.sql").read_text(encoding="utf-8"), good_code)
            finally:
                if old_skip is None:
                    os.environ.pop("JARVIS_SKIP_EDITOR_OPEN", None)
                else:
                    os.environ["JARVIS_SKIP_EDITOR_OPEN"] = old_skip

        # 3. Confronto deterministico tra scrittura di David e lavagna Jarvis
        c_match = jarvis_tools._compare_student_vs_board(
            "-- commento di David\nCREATE TABLE utenti (\n  id INT PRIMARY KEY,\n  nome VARCHAR(50)\n);\n",
            "CREATE TABLE utenti (\n  id INT PRIMARY KEY,\n  nome VARCHAR(50)\n);\n",
            ext=".sql",
        )
        self.assertTrue(c_match["logical_match"])

        c_diff = jarvis_tools._compare_student_vs_board(
            "CREATE TABLE utenti (\n  id INT PRIMARY KEY,\n  cognome VARCHAR(50)\n);\n",
            "CREATE TABLE utenti (\n  id INT PRIMARY KEY,\n  nome VARCHAR(50)\n);\n",
            ext=".sql",
        )
        self.assertFalse(c_diff["logical_match"])
        self.assertIn("cognome", c_diff["diff"])
        self.assertIn("nome", c_diff["diff"])

        # 4. Trigger confronto vocale ("confronta le due scritture" / "sono identiche?")
        self.assertTrue(local_server.detect_vscode_review_trigger("Controlla se le due scritture sono identiche", contents=[]))
        self.assertTrue(local_server.detect_vscode_review_trigger("Confronta con la lavagna", contents=[]))

    def test_15_live_api_quota_ledger_tracks_chat_voice_study_and_other_models(self):
        import jarvis_study

        with tempfile.TemporaryDirectory() as tmp_study:
            old_db = jarvis_study.STUDY_DB_PATH
            jarvis_study.STUDY_DB_PATH = Path(tmp_study) / "study_test.sqlite3"
            try:
                # 1. Simula chiamate in chat, trascrizione audio, studio, 3.6 Flash, TTS e Pro
                jarvis_study.record_api_call("gemini-3.5-flash-lite", source="chat", calls=3, tokens_in=900, tokens_out=300)
                jarvis_study.record_api_call("gemini-3.5-flash-lite", source="voice_stt", calls=2, tokens_in=400, tokens_out=80)
                jarvis_study.record_api_call("gemini-3.5-flash-lite", source="study_dev", calls=4, tokens_in=1200, tokens_out=600)
                jarvis_study.record_api_call("gemini-3.6-flash", source="chat", calls=2, tokens_in=2000, tokens_out=500)
                jarvis_study.record_api_call("gemini-2.5-flash-preview-tts", source="tts", calls=3)
                jarvis_study.record_api_call("gemini-3.1-pro-preview", source="chat", calls=0, hit_429=True)

                ov = jarvis_study.get_api_quota_overview()
                lite = ov["primary"]["flash_lite"]
                smart = ov["primary"]["flash_smart"]
                tts = ov["primary"]["tts"]

                self.assertEqual(lite["used_chat"], 5)   # 3 chat + 2 voice_stt
                self.assertEqual(lite["used_study"], 4)  # 4 study_dev
                self.assertEqual(lite["used"], 9)
                self.assertEqual(lite["remaining"], lite["limit"] - 9)

                self.assertEqual(smart["used"], 2)
                self.assertEqual(smart["limit"], 20)
                self.assertEqual(smart["remaining"], 18)

                self.assertEqual(tts["used"], 3)
                self.assertEqual(tts["limit"], 10)
                self.assertEqual(tts["remaining"], 7)

                self.assertEqual(ov["total_calls_today"], 14)
                self.assertTrue(any(m["model"] == "gemini-3.1-pro-preview" and m["tier_type"] == "paid" for m in ov["other_models"]))

                # 2. Se Google ritorna 429 su 3.6 Flash -> remaining scende subito a 0
                jarvis_study.record_api_call("gemini-3.6-flash", source="chat", calls=0, hit_429=True)
                ov2 = jarvis_study.get_api_quota_overview()
                self.assertEqual(ov2["primary"]["flash_smart"]["remaining"], 0)
                self.assertEqual(ov2["primary"]["flash_smart"]["status"], "exhausted")

                # 3. Dashboard completa include api_quotas
                dash = jarvis_study.get_study_dashboard(limit=5)
                self.assertTrue(dash["ok"])
                self.assertIn("api_quotas", dash)
                self.assertEqual(dash["api_quotas"]["primary"]["flash_lite"]["used"], 9)
            finally:
                jarvis_study.STUDY_DB_PATH = old_db


if __name__ == "__main__":
    unittest.main()
