import http.cookiejar
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


class LocalServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp_dir = tempfile.TemporaryDirectory()
        cls.config_dir = tempfile.TemporaryDirectory()
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            cls.port = probe.getsockname()[1]
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            cls.atom_port = probe.getsockname()[1]
        environment = os.environ.copy()
        environment["JARVIS_DATA_DIR"] = cls.temp_dir.name
        environment["JARVIS_CONFIG_DIR"] = cls.config_dir.name
        environment["JARVIS_PORT"] = str(cls.port)
        environment["JARVIS_ATOM_PORT"] = str(cls.atom_port)
        environment["JARVIS_ATOM_HOST"] = "127.0.0.1"
        environment["JARVIS_SNAPSHOTS"] = "0"
        environment.pop("JARVIS_GEMINI_API_KEY", None)
        environment["JARVIS_DISABLE_KEYCHAIN"] = "1"
        cls.process = subprocess.Popen(
            [sys.executable, str(ROOT / "local_server.py")],
            cwd=ROOT,
            env=environment,
            stdout=None,
            stderr=None,
        )
        cls.base = f"http://127.0.0.1:{cls.port}"
        cls.cookies = http.cookiejar.CookieJar()
        cls.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(cls.cookies)
        )
        for _ in range(50):
            try:
                cls.request("GET", "/api/status")
                break
            except (OSError, urllib.error.URLError):
                time.sleep(0.1)
        else:
            raise RuntimeError("Il server locale di test non si è avviato.")

    @classmethod
    def tearDownClass(cls):
        cls.process.terminate()
        cls.process.wait(timeout=5)
        cls.temp_dir.cleanup()

    @classmethod
    def request(cls, method, path, body=None, opener=None, headers=None):
        data = None if body is None else json.dumps(body).encode("utf-8")
        request = urllib.request.Request(
            cls.base + path,
            data=data,
            headers={
                **({"Content-Type": "application/json"} if data is not None else {}),
                **(headers or {}),
            },
            method=method,
        )
        return (opener or cls.opener).open(request, timeout=5)

    def test_02_access_requires_local_session(self):
        with self.assertRaises(urllib.error.HTTPError) as denied:
            self.request(
                "POST",
                "/api/data",
                {"path": "sessions/David", "method": "GET"},
                opener=urllib.request.build_opener(),
            )
        self.assertEqual(denied.exception.code, 401)
        with self.assertRaises(urllib.error.HTTPError) as denied_database:
            self.request(
                "GET",
                "/api/database-overview",
                opener=urllib.request.build_opener(),
            )
        self.assertEqual(denied_database.exception.code, 401)

    def test_00_local_setup_data_and_gemini_gate(self):
        status = json.load(self.request("GET", "/api/status"))
        self.assertFalse(status["initialized"])

        setup = json.load(
            self.request(
                "POST",
                "/api/setup",
                {
                    "email": "admin@example.test",
                    "profile": "David",
                    "password": "a-long-local-test-password",
                },
            )
        )
        self.assertEqual(setup["profile"], "David")

        self.request(
            "POST",
            "/api/data",
            {
                "path": "sessions/David/session_test/message_test",
                "method": "PUT",
                "body": {
                    "role": "user",
                    "text": "test local",
                    "timestamp": 123,
                },
            },
        )
        result = json.load(
            self.request(
                "POST",
                "/api/data",
                {"path": "sessions/David", "method": "GET"},
            )
        )
        self.assertEqual(
            result["data"]["session_test"]["message_test"]["text"], "test local"
        )

        overview = json.load(self.request("GET", "/api/database-overview"))
        self.assertEqual(overview["account"]["email"], "admin@example.test")
        self.assertEqual(overview["profiles"], ["David"])
        self.assertEqual(
            {table["name"] for table in overview["tables"]},
            {"state", "users", "sessions", "profiles"},
        )
        self.assertEqual(
            overview["applicationData"]["sessions"]["David"]["session_test"]
            ["message_test"]["text"],
            "test local",
        )
        self.assertIn("password_hash", overview["omittedSensitiveValues"])
        self.assertIn("token_hash", overview["omittedSensitiveValues"])
        self.assertNotIn("a-long-local-test-password", json.dumps(overview))

        with self.assertRaises(urllib.error.HTTPError) as no_api_key:
            self.request("POST", "/api/ask", {"text": "ciao", "history": []})
        self.assertEqual(no_api_key.exception.code, 503)

        with self.assertRaises(urllib.error.HTTPError) as private_file:
            self.request("GET", "/data/jarvis.sqlite3")
        self.assertEqual(private_file.exception.code, 404)

    def test_01_admin_memory_injection_requires_existing_profile(self):
        with self.assertRaises(urllib.error.HTTPError) as missing:
            self.request(
                "POST",
                "/api/inject-memory",
                {"targetProfile": "Tommaso", "text": "promemoria"},
            )
        self.assertEqual(missing.exception.code, 404)

        self.request(
            "POST",
            "/api/data",
            {
                "path": "memories/Tommaso/personality",
                "method": "PUT",
                "body": {
                    "sarcasmo": 50,
                    "loquacita": 50,
                    "formalita": 50,
                    "ottimismo": 50,
                },
            },
        )
        self.request(
            "POST",
            "/api/inject-memory",
            {"targetProfile": "Tommaso", "text": "Ricorda i compiti"},
        )
        memories = json.load(
            self.request(
                "POST",
                "/api/data",
                {"path": "memories/Tommaso/items", "method": "GET"},
            )
        )
        record = next(iter(memories["data"].values()))
        self.assertEqual(record["injectedBy"], "David")

    def test_03_bad_origin_is_rejected(self):
        with self.assertRaises(urllib.error.HTTPError) as denied:
            self.request(
                "POST",
                "/api/logout",
                {},
                headers={"Origin": "https://attacker.invalid"},
            )
        self.assertEqual(denied.exception.code, 403)

    def login(self, password, headers=None):
        return self.request(
            "POST",
            "/api/login",
            {"email": "admin@example.test", "password": password},
            opener=urllib.request.build_opener(),
            headers=headers,
        )

    def test_04_cookie_secure_only_over_https(self):
        good = "a-long-local-test-password"
        local = self.login(good)
        self.assertNotIn("Secure", local.headers["Set-Cookie"])
        self.assertIn("HttpOnly", local.headers["Set-Cookie"])
        tunneled = self.login(good, headers={"X-Forwarded-Proto": "https"})
        self.assertIn("Secure", tunneled.headers["Set-Cookie"])

    def test_05_login_lockout_is_per_client(self):
        attacker = {"X-Forwarded-For": "203.0.113.9"}
        owner = {"X-Forwarded-For": "198.51.100.7"}
        for _ in range(8):
            with self.assertRaises(urllib.error.HTTPError) as wrong:
                self.login("wrong-password-attempt", headers=attacker)
            self.assertEqual(wrong.exception.code, 401)
        with self.assertRaises(urllib.error.HTTPError) as locked:
            self.login("wrong-password-attempt", headers=attacker)
        self.assertEqual(locked.exception.code, 429)
        self.assertEqual(
            self.login("a-long-local-test-password", headers=owner).status, 200
        )

    def test_06_long_term_memory_retrieval(self):
        import local_server
        mock_root = {
            "sessions": {
                "David": {
                    "session_1": {
                        "m1": {"role": "user", "text": "Ieri ho fatto la pasta con molto sugo", "timestamp": 1000},
                        "m2": {"role": "model", "text": "Ottima scelta, ricordati il basilico", "timestamp": 2000},
                    }
                }
            }
        }
        found = local_server.find_relevant_past_exchanges(mock_root, "David", "ti ricordi come fare la pasta?")
        self.assertIn("pasta con molto sugo", found)
        self.assertIn("ricordati il basilico", found)

    def test_07_atom_endpoint_not_exposed_on_main_port(self):
        # Il vecchio endpoint non autenticato non deve più esistere sulla porta pubblica
        for path in ("/api/atom/ask", "/api/atom/voice"):
            with self.assertRaises(urllib.error.HTTPError) as gone:
                self.request("POST", path, {"text": "ciao"}, opener=urllib.request.build_opener())
            self.assertEqual(gone.exception.code, 404)
        with self.assertRaises(urllib.error.HTTPError) as gone_ping:
            self.request("GET", "/api/atom/ping", opener=urllib.request.build_opener())
        self.assertEqual(gone_ping.exception.code, 404)

    def atom_request(self, method, path, token=None, data=None, headers=None):
        request_headers = dict(headers or {})
        if token is not None:
            request_headers["X-Atom-Token"] = token
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.atom_port}{path}",
            data=data,
            headers=request_headers,
            method=method,
        )
        return urllib.request.build_opener().open(request, timeout=10)

    def atom_token(self):
        return (Path(self.config_dir.name) / "atom.token").read_text().strip()

    def test_08_atom_listener_requires_token(self):
        for token in (None, "token-sbagliato"):
            with self.assertRaises(urllib.error.HTTPError) as denied:
                self.atom_request("GET", "/api/atom/ping", token=token)
            self.assertEqual(denied.exception.code, 401)
        ok = json.load(self.atom_request("GET", "/api/atom/ping", token=self.atom_token()))
        self.assertTrue(ok["ok"])
        mode = (Path(self.config_dir.name) / "atom.token").stat().st_mode & 0o777
        self.assertEqual(mode, 0o600)
        with self.assertRaises(urllib.error.HTTPError) as other:
            self.atom_request("GET", "/api/status", token=self.atom_token())
        self.assertEqual(other.exception.code, 404)
        with self.assertRaises(urllib.error.HTTPError) as tunneled:
            self.atom_request(
                "GET", "/api/atom/ping", token=self.atom_token(),
                headers={"X-Forwarded-For": "203.0.113.5"},
            )
        self.assertEqual(tunneled.exception.code, 403)

    def test_09_atom_voice_chunked_reaches_gemini_gate(self):
        token = self.atom_token()
        with self.assertRaises(urllib.error.HTTPError) as short:
            self.atom_request(
                "POST", "/api/atom/voice", token=token, data=b"\x00" * 100,
                headers={"Content-Type": "audio/L16; rate=16000"},
            )
        self.assertEqual(short.exception.code, 400)
        # Corpo chunked reale: 2 chunk da 8000 byte (0,5 s) -> arriva fino al controllo della chiave
        with socket.create_connection(("127.0.0.1", self.atom_port), timeout=10) as sock:
            head = (
                "POST /api/atom/voice HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                f"X-Atom-Token: {token}\r\nContent-Type: audio/L16; rate=16000\r\n"
                "Transfer-Encoding: chunked\r\nConnection: close\r\n\r\n"
            )
            sock.sendall(head.encode())
            for _ in range(2):
                sock.sendall(b"1f40\r\n" + b"\x00" * 8000 + b"\r\n")
            sock.sendall(b"0\r\n\r\n")
            response = b""
            while True:
                piece = sock.recv(4096)
                if not piece:
                    break
                response += piece
        self.assertIn(b" 503 ", response.split(b"\r\n", 1)[0])
        self.assertIn("Chiave Gemini".encode(), response)

    def test_10_voice_endpoints_require_session(self):
        anonymous = urllib.request.build_opener()
        for path, body in (("/api/ask-stream", {"text": "ciao"}), ("/api/tts", {"text": "ciao"})):
            with self.assertRaises(urllib.error.HTTPError) as denied:
                self.request("POST", path, body, opener=anonymous)
            self.assertEqual(denied.exception.code, 401)
        request = urllib.request.Request(
            self.base + "/api/transcribe", data=b"RIFF" + b"\x00" * 100, method="POST"
        )
        with self.assertRaises(urllib.error.HTTPError) as denied_audio:
            anonymous.open(request, timeout=5)
        self.assertEqual(denied_audio.exception.code, 401)

    def test_11_logged_in_voice_endpoints_gate_and_validate(self):
        with self.assertRaises(urllib.error.HTTPError) as no_key:
            self.request("POST", "/api/ask-stream", {"text": "ciao", "history": []})
        self.assertEqual(no_key.exception.code, 503)
        with self.assertRaises(urllib.error.HTTPError) as bad_text:
            self.request("POST", "/api/tts", {"text": "x" * 1000})
        self.assertEqual(bad_text.exception.code, 400)
        request = urllib.request.Request(
            self.base + "/api/transcribe", data=b"non-un-wav" * 20, method="POST"
        )
        with self.assertRaises(urllib.error.HTTPError) as bad_audio:
            self.opener.open(request, timeout=5)
        self.assertEqual(bad_audio.exception.code, 400)

    def test_12_tag_filter_never_leaks_commands(self):
        import local_server
        tag_filter = local_server.TagFilter()
        pieces = ["Certo signore. [SET_", "MOOD: 10,20,30,", "40] Fatto. [SAVE_ME", "MORY: ama il caffè] Ecco [1]"]
        emitted = "".join(tag_filter.feed(piece) for piece in pieces) + tag_filter.flush()
        self.assertNotIn("SET_MOOD", emitted)
        self.assertNotIn("SAVE_MEMORY", emitted)
        self.assertIn("Certo signore.", emitted)
        self.assertIn("Fatto.", emitted)
        self.assertTrue(emitted.endswith("[1]"))
        dangling = local_server.TagFilter()
        text = dangling.feed("Ok [SAVE_MEMORY: non chiuso") + dangling.flush()
        self.assertEqual(text.strip(), "Ok")

    def test_13_chunked_reader_and_wav(self):
        import io
        import local_server
        from jarvis_tools import pcm_to_wav
        body = io.BytesIO(b"3\r\nabc\r\n2;ext=1\r\nde\r\n0\r\n\r\n")
        self.assertEqual(local_server.read_chunked_body(body, 100), b"abcde")
        with self.assertRaises(local_server.ApiError) as too_big:
            local_server.read_chunked_body(io.BytesIO(b"a\r\n" + b"x" * 10 + b"\r\n0\r\n\r\n"), 5)
        self.assertEqual(too_big.exception.status, 413)
        with self.assertRaises(local_server.ApiError):
            local_server.read_chunked_body(io.BytesIO(b"zz\r\n"), 100)
        wav = pcm_to_wav(b"\x00\x00" * 10, 24000)
        self.assertEqual(len(wav), 44 + 20)
        self.assertEqual(wav[:4], b"RIFF")

    def test_14_tool_loop_executes_function_calls(self):
        import local_server
        calls = []

        def fake_round(api_key, payload):
            calls.append(payload)
            if len(calls) == 1:
                return [{"functionCall": {"name": "get_system_health", "args": {}}}], {}
            return [{"text": "Tutto in ordine, signore."}], {"totalTokenCount": 5}

        original_round, original_tool = local_server.plain_round, local_server.run_tool
        local_server.plain_round = fake_round
        local_server.run_tool = lambda name, args, db_path=None: {"ok": name}
        try:
            parts, usage = local_server.chat_rounds("k", "sistema", [{"role": "user", "parts": [{"text": "stato?"}]}])
        finally:
            local_server.plain_round, local_server.run_tool = original_round, original_tool
        self.assertEqual(parts[0]["text"], "Tutto in ordine, signore.")
        self.assertEqual(len(calls), 2)
        response = calls[1]["contents"][-1]["parts"][0]["functionResponse"]
        self.assertEqual(response["response"]["result"], {"ok": "get_system_health"})
        self.assertIn("tools", calls[0])

    def test_15_database_snapshot_rotates_without_touching_source(self):
        import gzip
        import sqlite3
        import local_server
        with tempfile.TemporaryDirectory() as work:
            db_file = Path(work) / "source.sqlite3"
            connection = sqlite3.connect(db_file)
            connection.execute("PRAGMA journal_mode=WAL")
            connection.execute("CREATE TABLE t (v TEXT)")
            connection.execute("INSERT INTO t VALUES ('dato')")
            connection.commit()
            connection.close()
            before = db_file.read_bytes()
            original_path = local_server.DB_PATH
            local_server.DB_PATH = db_file
            try:
                snapshots = Path(work) / "snap"
                snapshots.mkdir()
                for index in range(3):
                    (snapshots / f"jarvis-2000010{index}-0000.sqlite3.gz").write_bytes(b"x")
                result = local_server.snapshot_database(snapshots, keep=2)
            finally:
                local_server.DB_PATH = original_path
            self.assertEqual((snapshots.stat().st_mode & 0o777), 0o700)
            self.assertEqual(len(list(snapshots.glob("jarvis-*.sqlite3.gz"))), 2)
            restored = Path(work) / "restored.sqlite3"
            restored.write_bytes(gzip.open(result).read())
            self.assertEqual(sqlite3.connect(restored).execute("SELECT v FROM t").fetchone()[0], "dato")
            self.assertEqual(db_file.read_bytes()[:16], before[:16])

    def test_16_wav_voice_energy_filters_silence(self):
        import array
        import math
        import local_server
        from jarvis_tools import pcm_to_wav
        silence = pcm_to_wav(b"\x00\x00" * 8000, 16000)
        self.assertFalse(local_server.wav_has_voice_energy(silence))
        tone = array.array(
            "h",
            [int(math.sin(i * 0.15) * 4000) for i in range(8000)],
        )
        self.assertTrue(local_server.wav_has_voice_energy(pcm_to_wav(tone.tobytes(), 16000)))

    def test_17_voice_dictionary_and_spoken_punctuation(self):
        import local_server
        # Puntiamo il dizionario vocale a un file temporaneo
        with tempfile.TemporaryDirectory() as tmp:
            old_path = local_server.VOICE_DICT_PATH
            local_server.VOICE_DICT_PATH = Path(tmp) / "voice_dictionary.json"
            try:
                # 1. Apprendimento inline da frase naturale
                local_server.apply_voice_corrections(
                    "Quando dico traggiaia intendo Treggiaia", auto_learn=True
                )
                loaded = local_server.load_voice_dictionary()
                self.assertEqual(loaded["replacements"].get("traggiaia"), "Treggiaia")
                # 2. Applicazione sostituzione + punteggiatura parlata
                corrected = local_server.apply_voice_corrections(
                    "jarvis sai dove si trova traggiaia", auto_learn=False
                )
                formatted = local_server.format_spoken_punctuation(corrected)
                self.assertEqual(formatted, "Jarvis sai dove si trova Treggiaia?")
                self.assertEqual(
                    local_server.format_spoken_punctuation("che bello"),
                    "Che bello!",
                )
                self.assertEqual(
                    local_server.format_spoken_punctuation("oggi vado al lavoro"),
                    "Oggi vado al lavoro",
                )
            finally:
                local_server.VOICE_DICT_PATH = old_path

        # Test endpoint REST /api/voice-dictionary
        added = json.load(
            self.request(
                "POST",
                "/api/voice-dictionary",
                {"action": "add", "wrong": "scianara", "right": "Shannara"},
            )
        )
        self.assertEqual(added["replacements"].get("scianara"), "Shannara")
        fetched = json.load(self.request("GET", "/api/voice-dictionary"))
        self.assertEqual(fetched["replacements"].get("scianara"), "Shannara")
        deleted = json.load(
            self.request(
                "POST",
                "/api/voice-dictionary",
                {"action": "delete", "wrong": "scianara"},
            )
        )
        self.assertNotIn("scianara", deleted["replacements"])

    def test_18_temporal_context_speaker_pitch_and_new_tags(self):
        import array
        import math
        import local_server
        from jarvis_tools import analyze_voice_profile, pcm_to_wav

        # 1. Pitch analysis: voce maschile adulta (~120 Hz), ragazza (~215 Hz), bambino (~270 Hz)
        sr = 16000
        adult_samples = array.array(
            "h",
            [int(math.sin(2.0 * math.pi * 120.0 * i / sr) * 6000) for i in range(sr)],
        )
        girl_samples = array.array(
            "h",
            [int(math.sin(2.0 * math.pi * 215.0 * i / sr) * 6000) for i in range(sr)],
        )
        child_samples = array.array(
            "h",
            [int(math.sin(2.0 * math.pi * 270.0 * i / sr) * 6000) for i in range(sr)],
        )
        adult_profile = analyze_voice_profile(pcm_to_wav(adult_samples.tobytes(), sr))
        girl_profile = analyze_voice_profile(pcm_to_wav(girl_samples.tobytes(), sr))
        child_profile = analyze_voice_profile(pcm_to_wav(child_samples.tobytes(), sr))
        self.assertIn("adulto", adult_profile["voice_type"])
        self.assertTrue(105 <= adult_profile["pitch_hz"] <= 135)
        self.assertIn("giovane", child_profile["voice_type"])
        self.assertTrue(250 <= child_profile["pitch_hz"] <= 290)

        # 2. Riconoscimento vocale biometrico disattivato: per default parla sempre David
        #    (anche se il microfono misura una frequenza alta), a meno di presentazione esplicita a parole
        _, who_default_child_pitch, prefix_default = local_server.detect_speaker_context(
            "Chi sono io?", [], child_profile, return_meta=True
        )
        self.assertEqual(who_default_child_pitch, "David")
        self.assertEqual(prefix_default, "")

        _, who_tommy, prefix_tommy = local_server.detect_speaker_context(
            "Io sono Tommaso", [], child_profile, return_meta=True
        )
        _, who_asia, prefix_asia = local_server.detect_speaker_context(
            "Io sono Asia", [], girl_profile, return_meta=True
        )
        self.assertEqual(who_tommy, "Tommaso")
        self.assertIn("TOMMASO", prefix_tommy)
        self.assertEqual(who_asia, "Asia")
        self.assertIn("ASIA", prefix_asia)

        now_ts = time.time()
        now_ms = int(now_ts * 1000)
        mock_root = {
            "sessions": {
                "David": {
                    "s1": {
                        "m1": {
                            "role": "user",
                            "text": "Stiamo andando all'allenamento di calcio di Tommaso, dura un'ora e mezzo",
                            "timestamp": now_ms - 15 * 60 * 1000,
                        }
                    }
                }
            },
            "schedule": {
                "David": {
                    "ev1": {
                        "text": "Allenamento calcio Tommaso (1,5h)",
                        "timestamp": now_ms - 15 * 60 * 1000,
                    }
                }
            },
        }
        temporal, today_msgs = local_server.build_temporal_context(mock_root, "David", now_ts=now_ts)
        self.assertIn("15 minuti fa", temporal)
        self.assertIn("Allenamento calcio Tommaso", temporal)
        self.assertEqual(len(today_msgs), 1)

        # 3. TagFilter con LEARN_CORRECTION e SAVE_EVENT
        tf = local_server.TagFilter()
        streamed = (
            tf.feed("Certamente! [LEARN_CORRECTION: traggiaia => Treggiaia] ")
            + tf.feed("[SAVE_EVENT: Allenamento Tommaso 10:00-11:30] Tutto salvato.")
            + tf.flush()
        )
        self.assertNotIn("LEARN_CORRECTION", streamed)
        self.assertNotIn("SAVE_EVENT", streamed)
        self.assertIn("Certamente!", streamed)
        self.assertIn("Tutto salvato.", streamed)

    def test_19_pdf_vault_and_settings_page(self):
        import base64
        import local_server
        from jarvis_tools import extract_pdf_text_local, search_pdf_library

        # 1. Verifica che la nuova pagina settings.html sia servita correttamente
        settings_res = self.request("GET", "/settings.html")
        self.assertEqual(settings_res.status, 200)
        settings_html = settings_res.read().decode("utf-8")
        self.assertIn("Cassaforte Documenti PDF", settings_html)

        # 2. Crea un PDF minimale valido con testo integrato ("Contratto Fotovoltaico Casa Vella 6kW")
        sample_pdf = (
            b"%PDF-1.4\n"
            b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n"
            b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n"
            b"3 0 obj << /Type /Page /Parent 2 0 R /Contents 4 0 R >> endobj\n"
            b"4 0 obj << /Length 74 >>\n"
            b"stream\n"
            b"BT /F1 12 Tf 72 720 Td (Contratto Fotovoltaico Casa Vella 6kW) Tj ET\n"
            b"endstream\n"
            b"endobj\n"
            b"%%EOF\n"
        )
        extracted = extract_pdf_text_local(sample_pdf)
        self.assertIn("Contratto Fotovoltaico Casa Vella 6kW", extracted)

        # 3. Upload del PDF tramite REST API /api/pdfs (salvato nella JARVIS_DATA_DIR del server di test)
        old_pdf_dir = local_server.PDF_DIR
        old_pdf_index = local_server.PDF_INDEX_PATH
        local_server.PDF_DIR = Path(self.temp_dir.name) / "pdfs"
        local_server.PDF_INDEX_PATH = Path(self.temp_dir.name) / "pdf_library.json"
        try:
            uploaded = json.load(
                self.request(
                    "POST",
                    "/api/pdfs",
                    {
                        "action": "upload",
                        "filename": "preventivo_fotovoltaico.pdf",
                        "profile": "David",
                        "dataBase64": base64.b64encode(sample_pdf).decode("ascii"),
                    },
                )
            )
            self.assertTrue(uploaded["ok"])
            doc = uploaded["document"]
            self.assertEqual(doc["filename"], "preventivo_fotovoltaico.pdf")
            self.assertIn("Contratto Fotovoltaico Casa Vella 6kW", doc["summary"])

            # Verifica che il contesto PDF venga costruito e iniettato in build_pdf_context
            pdf_ctx = local_server.build_pdf_context("Quanti kW prevede il preventivo nel PDF?")
            self.assertIn("preventivo_fotovoltaico.pdf", pdf_ctx)
            self.assertIn("Contratto Fotovoltaico Casa Vella 6kW", pdf_ctx)

            # Verifica ricerca tramite tool search_pdf_library
            fake_db = Path(self.temp_dir.name) / "jarvis.sqlite3"
            tool_res = search_pdf_library("Fotovoltaico", db_path=fake_db)
            self.assertEqual(tool_res["totale_pdf_salvati"], 1)
            self.assertIn("6kW", tool_res["risultati"][0]["contenuto_estratto"])

            # Eliminazione PDF dalla cassaforte
            deleted = json.load(
                self.request(
                    "POST",
                    "/api/pdfs",
                    {"action": "delete", "docId": doc["id"]},
                )
            )
            self.assertEqual(len(deleted["documents"]), 0)

            # Con cassaforte vuota, se l'utente chiede della busta paga/PDF, build_pdf_context deve avvisare che è vuota
            empty_ctx = local_server.build_pdf_context("Ti ha salvato la busta paga di settembre, lo vedi?")
            self.assertIn("VUOTO", empty_ctx)
        finally:
            local_server.PDF_DIR = old_pdf_dir
            local_server.PDF_INDEX_PATH = old_pdf_index

    def test_20_regression_fixes_speaker_pdf_vad_and_tts(self):
        import array
        import local_server
        from jarvis_tools import pcm_to_wav

        # 1. Negated self-intro ("Non sono Asia, sono Tommaso!" / "Non sono Tommaso, sono Asia!")
        self.assertEqual(
            local_server.extract_speaker_self_intro("Non sono Asia, sono Tommaso!"),
            "Tommaso",
        )
        self.assertEqual(
            local_server.extract_speaker_self_intro("Non sono un'ascia, sono Tommaso!"),
            "Tommaso",
        )
        self.assertEqual(
            local_server.extract_speaker_self_intro("Non sono Tommaso, sono Asia!"),
            "Asia",
        )

        # 2. Senza presentazione esplicita nella frase, detect_speaker_context assume sempre David
        #    e postprocess_answer NON sovrascrive i parametri manuali di personalità se compare [SET_MOOD: ...]
        varied_tommy = {
            "pitch_hz": 234.0,
            "pitch_std": 22.0,
            "centroid_hz": 790.0,
            "zcr_hz": 690.0,
            "bands": [0.31, 0.59, 0.08, 0.02],
            "voice_type": "voce giovane",
        }
        _, chosen, _ = local_server.detect_speaker_context(
            "Dimmi un indovinello", [], varied_tommy, return_meta=True
        )
        self.assertEqual(chosen, "David")

        local_server.update_personality("David", 85, 70, 20, 60)
        cleaned_ans = local_server.postprocess_answer(
            "[SET_MOOD: 10, 10, 90, 10] Ecco la risposta, signore.", "David"
        )
        self.assertEqual(cleaned_ans, "Ecco la risposta, signore.")
        with local_server.connect_db() as conn:
            root = json.loads(conn.execute("SELECT data FROM state WHERE id = 1").fetchone()["data"])
        saved_pers = local_server.get_node(root, ["memories", "David", "personality"])
        self.assertEqual(saved_pers["sarcasmo"], 85)
        self.assertEqual(saved_pers["loquacita"], 70)
        self.assertEqual(saved_pers["formalita"], 20)
        self.assertEqual(saved_pers["ottimismo"], 60)

        # 3. Un singolo click impulsivo seguito da silenzio viene scartato da wav_has_voice_energy
        click_samples = array.array("h", [0] * 8000)
        for i in range(100, 140):
            click_samples[i] = 5000
        self.assertFalse(local_server.wav_has_voice_energy(pcm_to_wav(click_samples.tobytes(), 16000)))

        # 4. Correzione fonetica "Non sono un'ascia" -> "non sono Asia", "merced at amani" -> "MS Arredamenti", e blocco poison verso "merced at amani"
        corrected = local_server.apply_voice_corrections("Non sono un'ascia, sono Tommaso!", auto_learn=False)
        self.assertIn("non sono Asia", corrected)
        corrected_ms = local_server.apply_voice_corrections("Abbiamo parlato di merced at amani e di adidas error", auto_learn=False)
        self.assertIn("MS Arredamenti", corrected_ms)
        self.assertIn("adesso dà errore", corrected_ms)
        self.assertIsNone(local_server.learn_voice_correction("MS Arredamenti", "merced at amani"))
        self.assertIsNotNone(local_server.learn_voice_correction("merced at amani", "MS Arredamenti"))

        # 5. Fallback TTS locale macOS: produce PCM solo se è installata una voce italiana, altrimenti None (browser fallback)
        voice = local_server._detect_macos_italian_voice()
        pcm = local_server.synthesize_speech_macos_local("Ciao signore", sample_rate=24000)
        if voice and Path("/usr/bin/say").is_file() and Path("/usr/bin/afconvert").is_file():
            self.assertIsNotNone(pcm)
            self.assertGreater(len(pcm), 1000)
        else:
            self.assertIsNone(pcm)

    def test_22_sports_tool_query_normalization_and_tts_handling(self):
        import jarvis_tools
        import local_server

        # 1. Normalizzazione query sportive per Google News RSS:
        # Elimina date esplicite, frasi lunghe e parole riempitive che degradano la ricerca
        self.assertEqual(
            jarvis_tools._clean_news_query("Fiorentina prossima partita calendario 18 ottobre 2026"),
            "Fiorentina"
        )
        self.assertEqual(
            jarvis_tools._clean_news_query("a che ora gioca la fiorentina oggi"),
            "Fiorentina"
        )
        self.assertEqual(
            jarvis_tools._clean_news_query("quando gioca milan inter stasera"),
            "Milan Inter"
        )
        self.assertEqual(
            jarvis_tools._clean_news_query("notizie italia oggi"),
            "notizie italia oggi"
        )

        # 2. Verifica che chat_rounds restituisca correttamente le parti dell'ultimo round
        old_plain = local_server.plain_round
        round_calls = []
        try:
            def mock_plain(key, payload):
                idx = len(round_calls)
                round_calls.append(idx)
                if idx == 0:
                    return [
                        {
                            "functionCall": {
                                "name": "get_weather",
                                "args": {"city": "Firenze"},
                                "id": "call_123",
                            }
                        }
                    ], {"totalTokenCount": 50}
                return [{"text": "A Firenze ci sono 20 gradi e cielo sereno."}], {"totalTokenCount": 120}

            local_server.plain_round = mock_plain
            parts, usage = local_server.chat_rounds(
                "fake-key", "Istruzioni sistema", [{"role": "user", "parts": [{"text": "Che tempo fa a Firenze?"}]}]
            )
            self.assertEqual(len(round_calls), 2)
            self.assertEqual(len(parts), 1)
            self.assertEqual(parts[0].get("text"), "A Firenze ci sono 20 gradi e cielo sereno.")
        finally:
            local_server.plain_round = old_plain

        # 3. Cooldown TTS: un errore HTTP 500 temporaneo non deve bloccare il TTS per mezz'ora; solo il 429 imposta il cooldown
        old_call = local_server.call_gemini_with_retry
        old_cooldown = local_server.TTS_QUOTA_COOLDOWN_UNTIL
        old_local_synth = local_server.synthesize_speech_macos_local
        old_google_synth = getattr(local_server, "synthesize_speech_google_free", None)
        try:
            local_server.TTS_QUOTA_COOLDOWN_UNTIL = 0.0
            local_server.synthesize_speech_macos_local = lambda *a, **k: None
            if old_google_synth:
                local_server.synthesize_speech_google_free = lambda *a, **k: None

            def mock_fail_500(req, **kw):
                raise local_server.ApiError(500, "Errore 500 temporaneo Google")

            local_server.call_gemini_with_retry = mock_fail_500
            with self.assertRaises(local_server.ApiError):
                local_server.synthesize_speech("fake-key", "Test 500")
            self.assertEqual(local_server.TTS_QUOTA_COOLDOWN_UNTIL, 0.0)

            def mock_fail_429(req, **kw):
                raise local_server.ApiError(429, "Quota esaurita")

            local_server.call_gemini_with_retry = mock_fail_429
            with self.assertRaises(local_server.ApiError):
                local_server.synthesize_speech("fake-key", "Test 429")
            self.assertGreater(local_server.TTS_QUOTA_COOLDOWN_UNTIL, time.time())
        finally:
            local_server.call_gemini_with_retry = old_call
            local_server.TTS_QUOTA_COOLDOWN_UNTIL = old_cooldown
            local_server.synthesize_speech_macos_local = old_local_synth
            if old_google_synth:
                local_server.synthesize_speech_google_free = old_google_synth


    def test_26_record_atom_conversation_in_db(self):
        import local_server, secrets
        sess_id = f"test_atom_sess_{secrets.token_hex(4)}"
        local_server.record_atom_conversation_in_db("David", "Che ore sono?", "Sono le 12:00.", session_id=sess_id)
        with local_server.connect_db() as connection:
            row = connection.execute("SELECT data FROM state WHERE id = 1").fetchone()
            root = json.loads(row["data"])
            sess = root.get("sessions", {}).get("David", {}).get(sess_id, {})
            self.assertEqual(len(sess), 2)
            roles = [msg["role"] for msg in sess.values()]
            self.assertIn("user", roles)
            self.assertIn("model", roles)
            texts = [msg["text"] for msg in sess.values()]
            self.assertIn("Che ore sono?", texts)
            self.assertIn("Sono le 12:00.", texts)

    def test_27_tuya_token_caching_and_auto_refresh(self):
        import io
        import urllib.request
        import jarvis_tools

        jarvis_tools._TUYA_TOKEN_CACHE.clear()
        calls = []

        class _FakeResp:
            def __init__(self, payload):
                self._bytes = json.dumps(payload).encode("utf-8")

            def read(self):
                return self._bytes

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        def fake_urlopen(req, timeout=10):
            url = req.full_url
            tok = req.get_header("Access_token") or req.headers.get("access_token") or ""
            calls.append((req.get_method(), url, tok))
            if "/v1.0/token" in url:
                token_num = sum(1 for _, u, _ in calls if "/v1.0/token" in u)
                return _FakeResp(
                    {
                        "success": True,
                        "result": {"access_token": f"tok_{token_num}", "expire_time": 7200},
                    }
                )
            if tok == "tok_expired":
                return _FakeResp({"success": False, "code": 1010, "msg": "token is expired"})
            return _FakeResp({"success": True, "result": True})

        old_urlopen = urllib.request.urlopen
        try:
            urllib.request.urlopen = fake_urlopen
            # 1st command fetches tok_1
            r1 = jarvis_tools.control_smart_light(device="1", action="on")
            self.assertTrue(r1.get("ok"))
            # 2nd command reuses cached tok_1 without calling /v1.0/token again
            r2 = jarvis_tools.control_smart_light(device="1", action="off")
            self.assertTrue(r2.get("ok"))
            token_calls = [c for c in calls if "/v1.0/token" in c[1]]
            self.assertEqual(len(token_calls), 1)

            # Simulate expired cached token -> should auto-invalidate and fetch tok_2
            jarvis_tools._TUYA_TOKEN_CACHE["token"] = "tok_expired"
            r3 = jarvis_tools.control_smart_light(device="1", action="on")
            self.assertTrue(r3.get("ok"))
            token_calls_after = [c for c in calls if "/v1.0/token" in c[1]]
            self.assertEqual(len(token_calls_after), 2)
        finally:
            urllib.request.urlopen = old_urlopen
            jarvis_tools._TUYA_TOKEN_CACHE.clear()

    def test_28_prune_sessions_in_root(self):
        import local_server

        root = {
            "sessions": {
                "David": {
                    "sess_1": {
                        f"m{i}": {"role": "user", "text": f"msg {i}", "timestamp": 1000 + i}
                        for i in range(6)
                    },
                    "sess_2": {
                        "m1": {"role": "user", "text": "second", "timestamp": 2000}
                    },
                    "sess_3": {
                        "m1": {"role": "user", "text": "third", "timestamp": 3000}
                    },
                }
            }
        }
        pruned = local_server.prune_sessions_in_root(
            root, max_sessions=2, max_messages=3, archive=True
        )
        self.assertGreater(pruned, 0)
        david_sessions = root["sessions"]["David"]
        self.assertEqual(set(david_sessions.keys()), {"sess_2", "sess_3"})

        # Verify message limit inside a session
        root2 = {
            "sessions": {
                "David": {
                    "sess_big": {
                        f"m{i}": {"role": "user", "text": f"msg {i}", "timestamp": 5000 + i}
                        for i in range(10)
                    }
                }
            }
        }
        local_server.prune_sessions_in_root(root2, max_sessions=5, max_messages=4, archive=False)
        self.assertEqual(len(root2["sessions"]["David"]["sess_big"]), 4)
        kept_timestamps = sorted(
            m["timestamp"] for m in root2["sessions"]["David"]["sess_big"].values()
        )
        self.assertEqual(kept_timestamps, [5006, 5007, 5008, 5009])

    def test_29_fast_path_smart_light_commands(self):
        import local_server

        self.assertEqual(
            local_server.parse_direct_light_command("Accendi la luce 1."),
            {"action": "on", "target": "1"},
        )
        self.assertEqual(
            local_server.parse_direct_light_command("Jarvis, spegni 1 per favore!"),
            {"action": "off", "target": "1"},
        )
        self.assertEqual(
            local_server.parse_direct_light_command("Metti la luce 1 al 45%"),
            {"action": "brightness", "target": "1", "brightness": 45},
        )
        self.assertIsNone(
            local_server.parse_direct_light_command("Accendi la luce 1 e dimmi che tempo fa")
        )
        self.assertIsNone(
            local_server.parse_direct_light_command("Accendi la televisione")
        )

        old_run_tool = local_server.run_tool
        try:
            local_server.run_tool = lambda name, args, db_path=None: {"ok": True, "action": args.get("action"), "target": args.get("target")}
            fast = local_server.try_fast_smart_light_command("Accendi la luce 1")
            self.assertIsNotNone(fast)
            reply, usage = fast
            self.assertIn("acceso la luce 1", reply)
            self.assertEqual(usage.get("fastPath"), "control_smart_light")
        finally:
            local_server.run_tool = old_run_tool

    def test_30_operational_agents_red_zone_and_vision_injection(self):
        import jarvis_tools
        import local_server

        # 1. Verifica che tutti i 10 strumenti operativi siano registrati in TOOL_DECLARATIONS
        declared_names = {d["name"] for d in jarvis_tools.TOOL_DECLARATIONS}
        for expected in (
            "manage_app",
            "manage_browser",
            "see_screen",
            "manage_productivity",
            "control_system_and_media",
            "manage_files",
            "control_app_ui",
            "control_mouse",
            "run_dev_command",
            "trigger_jarvis_backup",
        ):
            self.assertIn(expected, declared_names)

        # 1a. Verifica generazione tracciati per disegno a mano libera e blocchi sicurezza run_dev_command
        house_strokes = jarvis_tools._generate_shape_strokes("house", cx=500, cy=500, size=200)
        self.assertGreaterEqual(len(house_strokes), 4)
        star_strokes = jarvis_tools._generate_shape_strokes("star", cx=500, cy=500, size=200)
        self.assertEqual(len(star_strokes), 1)
        self.assertFalse(jarvis_tools.run_dev_command("rm -rf /tmp/test")["ok"])
        self.assertFalse(jarvis_tools.run_dev_command("sudo ls")["ok"])
        self.assertFalse(jarvis_tools.run_dev_command("python3 -c 'print(1)'; ls")["ok"])
        self.assertFalse(jarvis_tools.run_dev_command("git push origin main")["ok"])
        py_ok = jarvis_tools.run_dev_command("python3 -c \"print('jarvis_dev_ok')\"", folder="/tmp")
        self.assertTrue(py_ok["ok"])
        self.assertIn("jarvis_dev_ok", py_ok["stdout"])

        # 1b. Verifica creazione, modifica, conferma obbligatoria su delete_path e rollback con undo
        with tempfile.TemporaryDirectory() as tmp_work:
            old_undo_dir = jarvis_tools.UNDO_STACK_DIR
            jarvis_tools.UNDO_STACK_DIR = Path(tmp_work) / "undo_stack"
            try:
                sub_dir = Path(tmp_work) / "prova_scrittura"
                res_dir = jarvis_tools.manage_files(action="create_folder", folder=str(sub_dir))
                self.assertTrue(res_dir["ok"])
                self.assertTrue(sub_dir.is_dir())

                res_create = jarvis_tools.manage_files(
                    action="create_file",
                    folder=str(sub_dir),
                    query="nota.txt",
                    content="Riga 1 originale",
                )
                self.assertTrue(res_create["ok"])
                self.assertEqual((sub_dir / "nota.txt").read_text(encoding="utf-8"), "Riga 1 originale")

                res_edit = jarvis_tools.manage_files(
                    action="edit_file",
                    folder=str(sub_dir),
                    query="nota.txt",
                    old_text="originale",
                    new_text="modificata",
                )
                self.assertTrue(res_edit["ok"])
                self.assertEqual((sub_dir / "nota.txt").read_text(encoding="utf-8"), "Riga 1 modificata")

                # Undo della modifica: deve tornare a "Riga 1 originale"
                res_undo = jarvis_tools.manage_files(action="undo")
                self.assertTrue(res_undo["ok"])
                self.assertEqual((sub_dir / "nota.txt").read_text(encoding="utf-8"), "Riga 1 originale")

                # Richiesta di cancellazione SENZA confirmed=True: non deve cancellare nulla e deve chiedere conferma
                res_del_unconfirmed = jarvis_tools.manage_files(
                    action="delete_path",
                    folder=str(sub_dir),
                    query="nota.txt",
                    confirmed=False,
                )
                self.assertTrue(res_del_unconfirmed["ok"])
                self.assertTrue(res_del_unconfirmed.get("requires_confirmation"))
                self.assertTrue((sub_dir / "nota.txt").exists())
            finally:
                jarvis_tools.UNDO_STACK_DIR = old_undo_dir

        # 2. Guardrail Zona Rossa (Hard-Block su pagamenti, checkout, bonifici, home banking)
        self.assertIsNotNone(jarvis_tools.check_red_zone(text="Clicca su Paga ora"))
        self.assertIsNotNone(jarvis_tools.check_red_zone(text="Conferma ordine e acquista subito"))
        self.assertIsNotNone(jarvis_tools.check_red_zone(url="https://www.amazon.it/gp/buy/spc/handlers/display.html"))
        self.assertIsNotNone(jarvis_tools.check_red_zone(url="https://checkout.stripe.com/pay/cs_test_123"))
        self.assertIsNone(jarvis_tools.check_red_zone(text="Cerca ricetta carbonara", url="https://www.giallozafferano.it"))

        blocked_click = jarvis_tools.manage_browser(action="click_on_page", query="Paga ora")
        self.assertFalse(blocked_click["ok"])
        self.assertTrue(blocked_click.get("blocked_red_zone"))

        blocked_url = jarvis_tools.manage_browser(action="open_url", url="https://paypal.com/checkout/now")
        self.assertFalse(blocked_url["ok"])
        self.assertTrue(blocked_url.get("blocked_red_zone"))

        # 3. Protezione cartelle di sistema e ~/Jarvis in manage_files
        self.assertTrue(jarvis_tools._is_protected_path(Path("/System/Library")))
        self.assertTrue(jarvis_tools._is_protected_path(Path.home() / "Jarvis"))
        prot_res = jarvis_tools.manage_files(action="list_folder", folder="/System")
        self.assertFalse(prot_res["ok"])

        # 4. Esclusione schede di Jarvis stesso (_is_jarvis_self_url)
        self.assertTrue(jarvis_tools._is_jarvis_self_url("http://localhost:8767/index.html"))
        self.assertTrue(jarvis_tools._is_jarvis_self_url("http://127.0.0.1:8767/"))
        self.assertTrue(jarvis_tools._is_jarvis_self_url("https://provaprimoassistente1.pagekite.me/"))
        self.assertFalse(jarvis_tools._is_jarvis_self_url("https://www.youtube.com/watch?v=123"))

        # 5. Iniezione Vision live in chat_rounds quando see_screen restituisce _vision_image_b64
        old_plain = local_server.plain_round
        old_run_tool = local_server.run_tool
        captured_payloads = []
        try:
            def mock_run_tool(name, args, db_path=None):
                return {
                    "ok": True,
                    "reason": "test schermo",
                    "_vision_image_b64": "ZmFrZV9qcGVnX2J5dGVz",
                    "message": "Screenshot acquisito.",
                }

            def mock_plain(key, payload):
                captured_payloads.append(json.loads(json.dumps(payload)))
                if len(captured_payloads) == 1:
                    return [{"functionCall": {"name": "see_screen", "args": {"reason": "test"}, "id": "c1"}}], {}
                return [{"text": "Vedo la finestra del Finder aperta sullo schermo."}], {}

            local_server.run_tool = mock_run_tool
            local_server.plain_round = mock_plain
            parts, _ = local_server.chat_rounds(
                "fake-key",
                "System",
                [{"role": "user", "parts": [{"text": "Guarda il mio schermo"}]}],
            )
            self.assertEqual(parts[0]["text"], "Vedo la finestra del Finder aperta sullo schermo.")
            self.assertEqual(len(captured_payloads), 2)
            second_contents = captured_payloads[1]["contents"]
            # Verifica che _vision_image_b64 sia stato rimosso da functionResponse e iniettato come inline_data
            fn_resp_turn = second_contents[-2]
            vision_turn = second_contents[-1]
            self.assertNotIn("_vision_image_b64", fn_resp_turn["parts"][0]["functionResponse"]["response"]["result"])
            self.assertEqual(vision_turn["parts"][1]["inline_data"]["mime_type"], "image/jpeg")
            self.assertEqual(vision_turn["parts"][1]["inline_data"]["data"], "ZmFrZV9qcGVnX2J5dGVz")
        finally:
            local_server.plain_round = old_plain
            local_server.run_tool = old_run_tool

        # 6. Endpoint interno /api/internal/agent rifiuta chiamate esterne con X-Forwarded-For
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self.request(
                "POST",
                "/api/internal/agent",
                {"name": "control_system_and_media", "args": {"action": "system_info"}},
                headers={"X-Forwarded-For": "94.160.185.175"},
            )
        self.assertEqual(ctx.exception.code, 403)


if __name__ == "__main__":
    unittest.main()




