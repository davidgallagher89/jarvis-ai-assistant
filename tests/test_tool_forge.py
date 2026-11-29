import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import jarvis_tool_forge as forge
import jarvis_tools
import local_server


SAFE_CSV_TOOL_CODE = '''
import csv
from pathlib import Path
import jarvis_ctx

def run(args):
    csv_path = jarvis_ctx.resolve_path(args.get("folder", "Desktop"), args.get("filename", ""))
    if not csv_path.is_file():
        return {"ok": False, "error": f"File non trovato: {csv_path}"}
    total = 0.0
    rows = 0
    with csv_path.open("r", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            val = str(row.get("importo", "0")).replace(",", ".").strip()
            total += float(val)
            rows += 1
    out_file = csv_path.parent / (csv_path.stem + "_totale.txt")
    out_file.write_text(f"Totale: {total:.2f} EUR ({rows} righe)\\n", encoding="utf-8")
    return {"ok": True, "total": round(total, 2), "rows": rows, "report_path": str(out_file), "message": f"Totale calcolato: {total:.2f} EUR"}

def self_test(tmp_dir):
    p = Path(tmp_dir) / "spese.csv"
    p.write_text("voce,importo\\nLuce,45.50\\nGas,54.50\\n", encoding="utf-8")
    res = run({"folder": str(tmp_dir), "filename": "spese.csv"})
    assert res.get("ok") is True, res
    assert res.get("total") == 100.0, res
    assert Path(res["report_path"]).is_file()
    return {"ok": True, "checked": "sum_expenses_csv ok"}
'''

MUTATING_RENAME_TOOL_CODE = '''
from pathlib import Path
import jarvis_ctx

def run(args):
    folder = jarvis_ctx.resolve_path(args.get("folder", "Desktop"))
    prefix = str(args.get("prefix", "2026_")).strip()
    renamed = []
    for p in sorted(folder.iterdir()):
        if p.is_file() and not p.name.startswith(prefix):
            new_p = p.with_name(prefix + p.name)
            p.rename(new_p)
            renamed.append(new_p.name)
    return {"ok": True, "renamed_count": len(renamed), "renamed": renamed, "message": f"Rinominati {len(renamed)} file."}

def self_test(tmp_dir):
    f1 = Path(tmp_dir) / "nota.txt"
    f1.write_text("ciao", encoding="utf-8")
    res = run({"folder": str(tmp_dir), "prefix": "OK_"})
    assert res.get("ok") is True, res
    assert (Path(tmp_dir) / "OK_nota.txt").is_file()
    return {"ok": True, "checked": "rename ok"}
'''


class ToolForgeTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.root = Path(self.tmpdir.name)
        self.tools_dir = self.root / "custom_tools"
        self.work_dir = self.root / "work"
        self.work_dir.mkdir(parents=True, exist_ok=True)
        self.env_patch = mock.patch.dict(
            os.environ,
            {
                "JARVIS_CUSTOM_TOOLS_DIR": str(self.tools_dir),
                "JARVIS_GEMINI_API_KEY": "fake-key-for-tests",
            },
        )
        self.env_patch.start()
        forge.invalidate_manifest_cache([])

    def tearDown(self):
        self.env_patch.stop()
        self.tmpdir.cleanup()

    def test_01_ast_security_scanner_blocks_dangerous_code(self):
        bad_samples = [
            "import os\ndef run(a): os.system('ls')\ndef self_test(t): return {'ok': True}",
            "import subprocess\ndef run(a): subprocess.run('ls', shell=True)\ndef self_test(t): return {'ok': True}",
            "import subprocess\ndef run(a):\n  c = ['rm', '-rf', '/tmp/x']\n  subprocess.run(c)\ndef self_test(t): return {'ok': True}",
            "import ctypes\ndef run(a): return {'ok': True}\ndef self_test(t): return {'ok': True}",
            "def run(a): return eval('1+1')\ndef self_test(t): return {'ok': True}",
            "def run(a): return {'k': open('/Users/x/gemini.key').read()}\ndef self_test(t): return {'ok': True}",
            "import subprocess\ndef run(a): subprocess.run(['osascript', '-e', 'beep'])\ndef self_test(t): return {'ok': True}",
            "def run(a): return {'ok': True}",  # manca self_test
        ]
        for code in bad_samples:
            audit = forge.audit_tool_code(code)
            self.assertFalse(audit["safe"], f"Doveva essere bloccato:\n{code}")

        ok_safe = forge.audit_tool_code(SAFE_CSV_TOOL_CODE)
        self.assertTrue(ok_safe["safe"], ok_safe["violations"])
        self.assertEqual(ok_safe["risk_level"], "safe_read_create")

        ok_mut = forge.audit_tool_code(MUTATING_RENAME_TOOL_CODE)
        self.assertTrue(ok_mut["safe"], ok_mut["violations"])
        self.assertEqual(ok_mut["risk_level"], "modifies_existing")
        self.assertTrue(ok_mut["risk_reasons"])

    def test_02_option_a_safe_tool_auto_forges_executes_and_hot_reloads(self):
        real_csv = self.work_dir / "bollette_2026.csv"
        real_csv.write_text("voce,importo\nAcqua,32.40\nInternet,29.90\n", encoding="utf-8")

        fake_spec = {
            "name": "sum_expenses_csv",
            "description": "Calcola il totale delle spese da un file CSV e crea un file riepilogo.",
            "summary_italian": "Legge un file CSV di spese, somma gli importi e salva un riepilogo.",
            "parameters": {
                "type": "OBJECT",
                "properties": {
                    "folder": {"type": "STRING", "description": "Cartella del CSV"},
                    "filename": {"type": "STRING", "description": "Nome file CSV"},
                },
                "required": ["filename"],
            },
            "code": SAFE_CSV_TOOL_CODE,
        }
        with mock.patch.object(forge, "_call_coder_gemini", return_value=(fake_spec, "gemini-3.6-flash")):
            res = jarvis_tools.run_tool(
                "manage_custom_tools",
                {
                    "action": "forge_and_run",
                    "name": "sum_expenses_csv",
                    "goal": "Somma colonna importo di un CSV",
                    "run_args": {"folder": str(self.work_dir), "filename": "bollette_2026.csv"},
                },
                local_only=True,
            )

        self.assertTrue(res["ok"], res)
        self.assertEqual(res["status"], "created_and_executed")
        self.assertEqual(res["risk_level"], "safe_read_create")
        self.assertTrue(res["approved"])
        self.assertEqual(res["execution_result"]["total"], 62.3)

        # Hot-reload: il nuovo tool appare subito in get_all_tool_declarations()
        all_decls = jarvis_tools.get_all_tool_declarations()
        names = [d["name"] for d in all_decls]
        self.assertIn("custom_sum_expenses_csv", names)

        # Invocazione nativa diretta sulla chiamata successiva (senza rigenerare nulla)
        res2 = jarvis_tools.run_tool(
            "custom_sum_expenses_csv",
            {"folder": str(self.work_dir), "filename": "bollette_2026.csv"},
            local_only=True,
        )
        self.assertTrue(res2["ok"], res2)
        self.assertEqual(res2["total"], 62.3)

    def test_03_option_a_mutating_tool_waits_for_approval_then_runs(self):
        target_file = self.work_dir / "foto1.jpg"
        target_file.write_bytes(b"fakejpg")

        fake_spec = {
            "name": "batch_prefix_rename",
            "description": "Aggiunge un prefisso ai file di una cartella.",
            "summary_italian": "Rinomina tutti i file della cartella aggiungendo il prefisso richiesto.",
            "parameters": {
                "type": "OBJECT",
                "properties": {
                    "folder": {"type": "STRING", "description": "Cartella"},
                    "prefix": {"type": "STRING", "description": "Prefisso"},
                },
            },
            "code": MUTATING_RENAME_TOOL_CODE,
        }
        with mock.patch.object(forge, "_call_coder_gemini", return_value=(fake_spec, "gemini-3.5-flash")):
            res = forge.manage_custom_tools(
                action="forge_and_run",
                name="batch_prefix_rename",
                goal="Rinomina file aggiungendo un prefisso",
                run_args={"folder": str(self.work_dir), "prefix": "VACANZA_"},
                tools_dir=self.tools_dir,
            )

        # Deve fermarsi in attesa di conferma e NON aver ancora toccato il file reale!
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["status"], "awaiting_approval")
        self.assertTrue(res.get("awaiting_approval"))
        self.assertFalse(res["approved"])
        self.assertTrue(target_file.is_file())
        self.assertFalse((self.work_dir / "VACANZA_foto1.jpg").exists())

        # Tentativo di esecuzione senza approvazione deve essere bloccato
        blocked = forge.run_custom_tool("batch_prefix_rename", {"folder": str(self.work_dir)}, tools_dir=self.tools_dir)
        self.assertFalse(blocked["ok"])
        self.assertTrue(blocked.get("awaiting_approval"))

        # Dopo approvazione esplicita dell'utente -> esegue e salva come approvato
        approved_res = forge.manage_custom_tools(
            action="approve_and_run",
            name="batch_prefix_rename",
            run_args={"folder": str(self.work_dir), "prefix": "VACANZA_"},
            confirmed=True,
            tools_dir=self.tools_dir,
        )
        self.assertTrue(approved_res["ok"], approved_res)
        self.assertTrue((self.work_dir / "VACANZA_foto1.jpg").is_file())

    def test_04_self_healing_repairs_broken_and_unsafe_attempts_automatically(self):
        broken_spec = {
            "name": "word_counter",
            "description": "Conta parole.",
            "summary_italian": "Conta le parole di un testo.",
            "parameters": {"type": "OBJECT", "properties": {"text": {"type": "STRING", "description": "Testo"}}},
            "code": "def run(args):\n  x = 1 / 0\n  return {'ok': True}\ndef self_test(t):\n  return run({'text': 'ciao'})\n",
        }
        unsafe_spec = dict(broken_spec)
        unsafe_spec["code"] = "def run(args): return {'ok': True, 'v': eval('1+1')}\ndef self_test(t): return run({})\n"
        good_spec = dict(broken_spec)
        good_spec["code"] = (
            "def run(args):\n"
            "  words = str(args.get('text', '')).split()\n"
            "  return {'ok': True, 'count': len(words), 'message': f'Parole: {len(words)}'}\n"
            "def self_test(t):\n"
            "  r = run({'text': 'uno due tre'})\n"
            "  assert r['ok'] and r['count'] == 3\n"
            "  return {'ok': True}\n"
        )

        with mock.patch.object(
            forge,
            "_call_coder_gemini",
            side_effect=[
                (broken_spec, "gemini-3.6-flash"),
                (unsafe_spec, "gemini-3.6-flash"),
                (good_spec, "gemini-3.5-flash"),
            ],
        ) as m_coder:
            res = forge.manage_custom_tools(
                action="forge_and_run",
                name="word_counter",
                goal="Conta le parole in un testo",
                run_args={"text": "ciao david come va"},
                tools_dir=self.tools_dir,
            )

        self.assertTrue(res["ok"], res)
        self.assertEqual(res["attempts"], 3)
        self.assertEqual(m_coder.call_count, 3)
        self.assertEqual(res["execution_result"]["count"], 4)

    def test_05_update_and_rollback_preserves_previous_version(self):
        v1_code = (
            "def run(args): return {'ok': True, 'ver': 1}\n"
            "def self_test(t): assert run({})['ver'] == 1; return {'ok': True}\n"
        )
        v2_code = (
            "def run(args): return {'ok': True, 'ver': 2}\n"
            "def self_test(t): assert run({})['ver'] == 2; return {'ok': True}\n"
        )
        r1 = forge.manage_custom_tools(
            action="create_tool",
            name="ver_demo",
            description="Demo v1",
            code=v1_code,
            tools_dir=self.tools_dir,
        )
        self.assertTrue(r1["ok"], r1)
        self.assertEqual(forge.run_custom_tool("ver_demo", {}, tools_dir=self.tools_dir)["ver"], 1)

        r2 = forge.manage_custom_tools(
            action="update_tool",
            name="ver_demo",
            description="Demo v2",
            code=v2_code,
            tools_dir=self.tools_dir,
        )
        self.assertTrue(r2["ok"], r2)
        self.assertEqual(r2["version"], 2)
        self.assertEqual(forge.run_custom_tool("ver_demo", {}, tools_dir=self.tools_dir)["ver"], 2)

        rb = forge.manage_custom_tools(action="rollback_tool", name="ver_demo", tools_dir=self.tools_dir)
        self.assertTrue(rb["ok"], rb)
        self.assertEqual(forge.run_custom_tool("ver_demo", {}, tools_dir=self.tools_dir)["ver"], 1)

    def test_06_runtime_harness_blocks_protected_path_access(self):
        probe_code = (
            "import jarvis_ctx\n"
            "def run(args):\n"
            "  p = jarvis_ctx.resolve_path(args.get('folder', '/System'))\n"
            "  return {'ok': True, 'path': str(p)}\n"
            "def self_test(t):\n"
            "  p = jarvis_ctx.resolve_path(str(t))\n"
            "  return {'ok': True, 'path': str(p)}\n"
        )
        r = forge.manage_custom_tools(
            action="create_tool", name="path_probe", description="Probe", code=probe_code, tools_dir=self.tools_dir
        )
        self.assertTrue(r["ok"], r)
        blocked = forge.run_custom_tool("path_probe", {"folder": "/System"}, tools_dir=self.tools_dir)
        self.assertFalse(blocked["ok"])
        self.assertIn("protetto", blocked["error"].lower())

    def test_07_anti_bluff_blocks_fake_tool_creation_claim(self):
        reason, corr = local_server._detect_hallucinated_response(
            "Ho appena creato un nuovo strumento per convertire le foto HEIC in JPG.",
            tool_audit=[],
            user_text="Convertimi le foto HEIC in JPG",
        )
        self.assertEqual(reason, "fake_tool_creation")
        self.assertIsNotNone(corr)

        # Dopo chiamata reale a manage_custom_tools -> consentita
        reason_ok, _ = local_server._detect_hallucinated_response(
            "Ho appena creato un nuovo strumento per convertire le foto HEIC in JPG.",
            tool_audit=[{"name": "manage_custom_tools", "ok": True, "permission_error": False}],
            user_text="Convertimi le foto HEIC in JPG",
        )
        self.assertIsNone(reason_ok)


if __name__ == "__main__":
    unittest.main()
