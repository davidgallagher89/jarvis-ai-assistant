"""Motore di auto-apprendimento operativo e fabbrica di tool per J.A.R.V.I.S. (Opzione A).

Consente a J.A.R.V.I.S. di creare, verificare staticamente (AST security scanner),
testare in sandbox isolata con auto-riparazione (fino a 3 tentativi), registrare in modo
permanente ed eseguire nuovi strumenti Python sul MacBook Pro ogniqualvolta l'utente
chiede un'operazione non coperta dagli strumenti nativi.

Modalità sicurezza (Opzione A — Autonomia Ibrida):
- Tool di sola lettura / analisi / creazione di NUOVI file ('safe_read_create'):
  creati, verificati, testati in sandbox, approvati ed eseguiti subito automaticamente.
- Tool che modificano/spostano/eliminano file esistenti o inviano mutazioni esterne
  ('modifies_existing'): creati e testati SOLO in sandbox temporanea, poi messi in
  stato 'awaiting_approval' finché l'utente non risponde esplicitamente 'sì, approva'.

Compatibile con Python 3.9+ (solo libreria standard).
"""

import ast
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

# ---------------------------------------------------------------------------
# Configurazione & Costanti
# ---------------------------------------------------------------------------
DEFAULT_CODER_MODELS = (
    "gemini-3.6-flash",
    "gemini-3.5-flash",
    "gemini-3.5-flash-lite",
)

FORGE_USER_AGENT = "JarvisToolForge/1.0"
TOOL_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{2,42}$")
CUSTOM_TOOL_PREFIX = "custom_"
MAX_FORGE_ATTEMPTS = 3
MAX_CUSTOM_TOOLS = 60
SANDBOX_TIMEOUT_SEC = 14
EXEC_TIMEOUT_SEC = 35
SYNC_WAIT_BUDGET_SEC = 13.0

_FORGE_LOCK = threading.Lock()
_FORGE_JOBS = {}
_MANIFEST_CACHE = {"fetched_at": 0.0, "tools": []}

# Moduli Python vietati nei tool autogenerati (sicurezza hard-coded)
BANNED_IMPORTS = {
    "ctypes", "cffi", "pty", "tty", "termios", "fcntl", "resource", "signal",
    "socketserver", "multiprocessing", "concurrent", "pickle", "marshal",
    "importlib", "runpy", "code", "codeop", "inspect", "keyring",
    "smtplib", "imaplib", "poplib", "ftplib", "telnetlib", "paramiko",
    "webbrowser", "antigravity", "turtle", "tkinter",
}

# Builtin / chiamate dinamiche vietate
BANNED_CALL_NAMES = {
    "eval", "exec", "compile", "__import__", "breakpoint", "input",
}

# Chiamate su moduli/oggetti vietate
BANNED_ATTR_CALLS = {
    ("os", "system"),
    ("os", "popen"),
    ("os", "execv"),
    ("os", "execve"),
    ("os", "execl"),
    ("os", "execlp"),
    ("os", "spawnv"),
    ("os", "fork"),
    ("os", "kill"),
    ("os", "killpg"),
    ("os", "chmod"),
    ("os", "chown"),
    ("os", "chroot"),
    ("os", "setuid"),
    ("os", "setgid"),
    ("shutil", "chown"),
}

# Binari sicuri consentiti dentro subprocess.run([...], shell=False)
ALLOWED_SUBPROCESS_BINARIES = {
    "sips", "textutil", "afconvert", "mdls", "mdfind",
    "ffmpeg", "ffprobe", "zip", "unzip", "tar", "gzip", "gunzip",
    "python3", "node", "google chrome",
}

# Token/comandi vietati ovunque nel codice generato
BANNED_CODE_TOKENS_RE = re.compile(
    r"(?:gemini\.key|atom\.token|tuya\.json|jarvis\.sqlite3|\.ssh\b|id_rsa|id_ed25519|"
    r"Library/Keychains|Application Support/Jarvis|Desktop/jarvis copia|"
    r"\bsudo\b|\blaunchctl\b|\bdiskutil\b|\bshutdown\b|\breboot\b|\bcsrutil\b|"
    r"\bnvram\b|\bdscl\b|\bkillall\b|\bpkill\b|\bosascript\b|"
    r"checkout\.stripe\.com|paypal\.com/checkout|homebanking)",
    re.IGNORECASE,
)

# Operazioni che classificano automaticamente un tool come 'modifies_existing' (Opzione A)
DESTRUCTIVE_OS_SHUTIL_ATTRS = {
    "unlink", "remove", "removedirs", "rmdir", "rmtree",
    "move", "rename", "renames", "replace", "truncate",
}
DESTRUCTIVE_UNAMBIGUOUS_METHOD_ATTRS = {
    "unlink", "rmdir", "rmtree", "rename", "truncate",
}
EXTERNAL_MUTATION_HTTP_ATTRS = {"post", "put", "patch", "delete"}

# ---------------------------------------------------------------------------
# Percorsi & Storage Manifest
# ---------------------------------------------------------------------------

def get_custom_tools_dir():
    env_dir = os.environ.get("JARVIS_CUSTOM_TOOLS_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser().resolve()
    if os.environ.get("LOCALAPPDATA"):
        return (Path(os.environ["LOCALAPPDATA"]) / "Jarvis" / "custom_tools").resolve()
    return (Path.home() / "Library" / "Application Support" / "Jarvis" / "custom_tools").resolve()


def _manifest_path(tools_dir=None):
    return (tools_dir or get_custom_tools_dir()) / "manifest.json"


def _mirror_manifest_path(tools_dir=None):
    return (tools_dir or get_custom_tools_dir()) / "manifest_mirror.json"


def _versions_dir(tools_dir=None):
    return (tools_dir or get_custom_tools_dir()) / "versions"


def load_manifest(tools_dir=None):
    p = _manifest_path(tools_dir)
    if not p.is_file():
        return {"version": 1, "tools": {}}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("tools"), dict):
            return data
    except Exception:
        pass
    return {"version": 1, "tools": {}}


def save_manifest(data, tools_dir=None):
    tdir = tools_dir or get_custom_tools_dir()
    tdir.mkdir(parents=True, exist_ok=True)
    p = _manifest_path(tdir)
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(p)


def save_manifest_mirror(tools_list, tools_dir=None):
    """Salva sul Mac mini uno specchio leggero delle dichiarazioni dei tool personalizzati del MacBook Pro."""
    try:
        tdir = tools_dir or get_custom_tools_dir()
        tdir.mkdir(parents=True, exist_ok=True)
        p = _mirror_manifest_path(tdir)
        tmp = p.with_suffix(".json.tmp")
        tmp.write_text(
            json.dumps({"updated_at": time.time(), "tools": tools_list}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        tmp.replace(p)
    except Exception:
        pass


def load_manifest_mirror(tools_dir=None):
    p = _mirror_manifest_path(tools_dir)
    if not p.is_file():
        return []
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("tools"), list):
            return data["tools"]
    except Exception:
        pass
    return []


def normalize_tool_name(raw_name):
    s = str(raw_name or "").strip().lower()
    if s.startswith(CUSTOM_TOOL_PREFIX):
        s = s[len(CUSTOM_TOOL_PREFIX):]
    s = re.sub(r"[^a-z0-9_]+", "_", s)
    s = re.sub(r"_+", "_", s).strip("_")
    if s and not s[0].isalpha():
        s = "tool_" + s
    return s[:42]


def _load_gemini_key(explicit_key=""):
    if explicit_key and str(explicit_key).strip():
        return str(explicit_key).strip()
    env_k = os.environ.get("JARVIS_GEMINI_API_KEY", "").strip()
    if env_k:
        return env_k
    if os.environ.get("LOCALAPPDATA"):
        kf = Path(os.environ["LOCALAPPDATA"]) / "Jarvis" / "gemini.key"
    else:
        kf = Path.home() / "Library" / "Application Support" / "Jarvis" / "gemini.key"
    try:
        if kf.is_file():
            return kf.read_text(encoding="utf-8").strip()
    except Exception:
        pass
    return ""


def _get_coder_models():
    raw = os.environ.get("JARVIS_FORGE_MODELS", "").strip()
    if raw:
        items = [m.strip() for m in raw.split(",") if m.strip()]
        if items:
            return tuple(items)
    return DEFAULT_CODER_MODELS


# ---------------------------------------------------------------------------
# Introspezione ambiente reale del MacBook Pro
# ---------------------------------------------------------------------------

def detect_runtime_environment():
    """Rileva pacchetti Python e utility CLI realmente disponibili su questa macchina."""
    extra_pkgs = []
    for mod in ("PIL", "numpy", "requests", "bs4", "yaml", "pypdf", "openpyxl", "qrcode", "docx"):
        try:
            __import__(mod)
            extra_pkgs.append(mod)
        except Exception:
            pass

    cli_found = {}
    search_path = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:" + os.environ.get("PATH", "")
    for binary in ("sips", "textutil", "afconvert", "mdls", "mdfind", "ffmpeg", "ffprobe", "zip", "unzip", "tar", "node"):
        found = shutil.which(binary, path=search_path)
        if found:
            cli_found[binary] = found

    chrome_bin = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
    if os.path.isfile(chrome_bin):
        cli_found["google_chrome"] = chrome_bin

    return {
        "python_version": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
        "extra_packages": extra_pkgs,
        "cli_tools": cli_found,
        "home": str(Path.home()),
    }


# ---------------------------------------------------------------------------
# Scanner di Sicurezza AST Statico & Classificatore Rischio (Opzione A)
# ---------------------------------------------------------------------------

def audit_tool_code(code_str):
    """Analizza staticamente il codice Python generato prima di salvarlo o eseguirlo.

    Restituisce un dict:
      {
        "safe": bool,
        "violations": [str, ...],
        "risk_level": "safe_read_create" | "modifies_existing",
        "risk_reasons": [str, ...],
        "has_run": bool,
        "has_self_test": bool,
      }
    """
    violations = []
    risk_reasons = []
    code_str = str(code_str or "")

    if not code_str.strip():
        return {
            "safe": False,
            "violations": ["Codice sorgente vuoto."],
            "risk_level": "modifies_existing",
            "risk_reasons": [],
            "has_run": False,
            "has_self_test": False,
        }
    if len(code_str) > 35_000:
        violations.append("Codice troppo lungo (max 35 KB per singolo tool).")

    m_tok = BANNED_CODE_TOKENS_RE.search(code_str)
    if m_tok:
        violations.append(f"Rilevato riferimento/comando bloccato per sicurezza: '{m_tok.group(0)}'.")

    try:
        tree = ast.parse(code_str)
    except SyntaxError as err:
        return {
            "safe": False,
            "violations": [f"Errore di sintassi Python alla riga {err.lineno}: {err.msg}"],
            "risk_level": "modifies_existing",
            "risk_reasons": [],
            "has_run": False,
            "has_self_test": False,
        }

    top_funcs = {
        node.name
        for node in tree.body
        if isinstance(node, ast.FunctionDef)
    }
    has_run = "run" in top_funcs
    has_self_test = "self_test" in top_funcs
    if not has_run:
        violations.append("Manca la funzione obbligatoria di ingresso 'def run(args):'.")
    if not has_self_test:
        violations.append("Manca la funzione obbligatoria di auto-test 'def self_test(tmp_dir):'.")

    # Mappa alias import per tracciare es. `import subprocess as sp`
    alias_to_mod = {}

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root_mod = alias.name.split(".")[0]
                local_name = alias.asname or root_mod
                alias_to_mod[local_name] = root_mod
                if root_mod in BANNED_IMPORTS:
                    violations.append(f"Import vietato per sicurezza: '{alias.name}'.")

        elif isinstance(node, ast.ImportFrom):
            root_mod = (node.module or "").split(".")[0]
            if root_mod in BANNED_IMPORTS:
                violations.append(f"Import vietato per sicurezza: 'from {node.module} import ...'.")
            for alias in node.names:
                local_name = alias.asname or alias.name
                alias_to_mod[local_name] = f"{root_mod}.{alias.name}"
                if alias.name in BANNED_CALL_NAMES:
                    violations.append(f"Import di funzione vietata: '{alias.name}'.")
                if (root_mod, alias.name) in BANNED_ATTR_CALLS:
                    violations.append(f"Import di primitiva vietata: '{root_mod}.{alias.name}'.")
                if root_mod in ("os", "shutil") and alias.name in DESTRUCTIVE_OS_SHUTIL_ATTRS:
                    risk_reasons.append(f"usa '{root_mod}.{alias.name}' su file/cartelle")

        elif isinstance(node, ast.Call):
            fn = node.func
            if isinstance(fn, ast.Name):
                if fn.id in BANNED_CALL_NAMES:
                    violations.append(f"Chiamata vietata per sicurezza: '{fn.id}()'.")
                resolved = alias_to_mod.get(fn.id, "")
                if resolved.startswith("subprocess."):
                    _audit_subprocess_call(node, violations, risk_reasons)
                elif resolved.startswith(("os.", "shutil.")) and fn.id in DESTRUCTIVE_OS_SHUTIL_ATTRS:
                    risk_reasons.append(f"esegue '{resolved}()' su file esistenti")

            elif isinstance(fn, ast.Attribute):
                attr = fn.attr
                base_id = fn.value.id if isinstance(fn.value, ast.Name) else ""
                base_mod = alias_to_mod.get(base_id, base_id)

                if (base_mod, attr) in BANNED_ATTR_CALLS:
                    violations.append(f"Chiamata vietata per sicurezza: '{base_mod}.{attr}()'.")
                if attr in ("__subclasses__", "__globals__", "__builtins__", "__import__"):
                    violations.append(f"Accesso riflessivo vietato: '.{attr}'.")

                if base_mod == "subprocess" and attr in ("run", "Popen", "call", "check_call", "check_output"):
                    _audit_subprocess_call(node, violations, risk_reasons)

                if base_mod in ("os", "shutil") and attr in DESTRUCTIVE_OS_SHUTIL_ATTRS:
                    risk_reasons.append(f"esegue '{base_mod}.{attr}()' su file/cartelle")
                elif attr in DESTRUCTIVE_UNAMBIGUOUS_METHOD_ATTRS:
                    risk_reasons.append(f"esegue '.{attr}()' su file/cartelle")
                elif attr == "replace" and len(node.args) == 1 and not node.keywords:
                    # Path.replace(target) ha 1 solo argomento, a differenza di str.replace(old, new)
                    risk_reasons.append("esegue '.replace()' su percorso file")

                if base_mod == "requests" and attr in EXTERNAL_MUTATION_HTTP_ATTRS:
                    risk_reasons.append(f"invia richiesta HTTP {attr.upper()} esterna")

                if attr == "Request":
                    for kw in node.keywords:
                        if kw.arg == "method" and isinstance(kw.value, ast.Constant):
                            if str(kw.value.value).upper() in ("POST", "PUT", "PATCH", "DELETE"):
                                risk_reasons.append(f"invia richiesta HTTP {str(kw.value.value).upper()} esterna")

    # Verifica anche eventuali liste comando assegnate a variabili se subprocess è importato
    uses_subprocess = any(v == "subprocess" or v.startswith("subprocess.") for v in alias_to_mod.values())
    if uses_subprocess:
        for node in ast.walk(tree):
            if isinstance(node, (ast.List, ast.Tuple)) and node.elts:
                first = node.elts[0]
                if isinstance(first, ast.Constant) and isinstance(first.value, str):
                    cand = Path(first.value).name.lower()
                    if cand in BANNED_SUBPROCESS_BINARIES:
                        violations.append(f"Comando di sistema vietato rilevato in lista: '{first.value}'.")

    # Deduplica motivazioni di rischio
    unique_reasons = sorted(set(risk_reasons))
    risk_level = "modifies_existing" if unique_reasons else "safe_read_create"

    return {
        "safe": len(violations) == 0,
        "violations": violations,
        "risk_level": risk_level,
        "risk_reasons": unique_reasons,
        "has_run": has_run,
        "has_self_test": has_self_test,
    }


# Binari esplicitamente vietati ovunque in liste comando
BANNED_SUBPROCESS_BINARIES = {
    "rm", "rmdir", "sh", "bash", "zsh", "dash", "csh", "tcsh", "fish",
    "sudo", "su", "launchctl", "diskutil", "shutdown", "reboot", "halt",
    "security", "dscl", "nvram", "csrutil", "chmod", "chown", "kill",
    "killall", "pkill", "osascript", "curl", "wget", "ssh", "scp",
    "rsync", "nc", "netcat", "telnet", "ftp", "sftp", "dd", "mkfs",
}


def _audit_subprocess_call(call_node, violations, risk_reasons):
    """Controlla che subprocess venga invocato SOLO senza shell=True e con binari whitelisted."""
    for kw in call_node.keywords:
        if kw.arg == "shell":
            if isinstance(kw.value, ast.Constant) and kw.value.value:
                violations.append("subprocess con shell=True è vietato per sicurezza.")
            elif not isinstance(kw.value, ast.Constant):
                violations.append("subprocess con argomento shell dinamico è vietato.")

    if not call_node.args:
        violations.append("subprocess chiamato senza argomenti.")
        return
    cmd_arg = call_node.args[0]
    if isinstance(cmd_arg, ast.Constant) and isinstance(cmd_arg.value, str):
        violations.append("subprocess deve usare una lista di argomenti (es. ['sips', ...]), mai una stringa singola.")
        return
    if isinstance(cmd_arg, (ast.List, ast.Tuple)) and cmd_arg.elts:
        first = cmd_arg.elts[0]
        if isinstance(first, ast.Constant) and isinstance(first.value, str):
            bin_name = Path(first.value).name.lower()
            if bin_name not in ALLOWED_SUBPROCESS_BINARIES:
                violations.append(
                    f"Binario '{first.value}' non consentito in subprocess "
                    f"(consentiti: {', '.join(sorted(ALLOWED_SUBPROCESS_BINARIES))})."
                )
        for elt in cmd_arg.elts:
            if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                cand = Path(elt.value).name.lower()
                if cand in BANNED_SUBPROCESS_BINARIES and elt is first:
                    violations.append(f"Binario vietato in subprocess: '{elt.value}'.")


# ---------------------------------------------------------------------------
# Runner Isolato in Subprocess (Sandbox & Esecuzione Reale)
# ---------------------------------------------------------------------------

_RUNNER_HARNESS = r'''
import json
import os
import re
import sys
import types
import unicodedata
from pathlib import Path

PROTECTED_PREFIXES = [
    str(Path.home() / "Jarvis"),
    str(Path.home() / "jarvis"),
    str(Path.home() / "Desktop" / "jarvis copia"),
    str(Path.home() / "Library" / "Application Support" / "Jarvis"),
    str(Path.home() / ".ssh"),
    "/System", "/Library", "/Applications", "/usr", "/bin", "/sbin", "/etc", "/var",
]

def _is_protected(p):
    rp = os.path.abspath(os.path.expanduser(str(p)))
    for tmp_p in ("/tmp/", "/private/tmp/", "/var/folders/", "/private/var/folders/"):
        if rp.startswith(tmp_p):
            return False
    for prot in PROTECTED_PREFIXES:
        pa = os.path.abspath(prot)
        if rp == pa or rp.startswith(pa + os.sep):
            return True
    return False

def _norm_tokens(text):
    raw = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode("ascii").lower()
    return [t for t in re.sub(r"[^a-z0-9]+", " ", raw).strip().split() if t]

def _google_drive_root():
    env_r = os.environ.get("JARVIS_DRIVE_ROOT", "").strip()
    if env_r and os.path.isdir(env_r):
        return Path(env_r)
    cd = Path.home() / "Library" / "CloudStorage"
    try:
        if cd.is_dir():
            for e in sorted(cd.iterdir()):
                if e.name.lower().startswith("googledrive"):
                    for sub in ("Il mio Drive", "My Drive"):
                        sp = e / sub
                        if sp.is_dir():
                            return sp
                    return e
    except Exception:
        pass
    return None

def _resolve_path(folder_or_path="Desktop", filename=""):
    home = Path.home()
    fmap = {
        "desktop": home / "Desktop",
        "scrivania": home / "Desktop",
        "downloads": home / "Downloads",
        "download": home / "Downloads",
        "documents": home / "Documents",
        "documenti": home / "Documents",
        "home": home,
    }
    raw = str(folder_or_path or "Desktop").strip()
    fn = str(filename or "").strip()
    if fn.startswith(("/", "~")):
        target = Path(fn).expanduser()
    elif raw.startswith(("/", "~")):
        target = Path(raw).expanduser()
        if fn:
            target = target / fn
    else:
        low = raw.lower()
        dr = _google_drive_root()
        if dr and (low in ("google drive", "drive", "il mio drive", "my drive") or low.startswith(("google drive/", "drive/", "il mio drive/", "my drive/"))):
            sub = re.sub(r"^(?:google\s*drive|il\s+mio\s+drive|my\s+drive|drive)(?:[/\\]+|$)", "", raw, flags=re.IGNORECASE).strip(" /\\")
            target = (dr / sub) if sub else dr
            if sub and not target.exists():
                wt = _norm_tokens(sub)
                best = None
                try:
                    for item in sorted(dr.iterdir()):
                        if item.is_dir() and not item.name.startswith("."):
                            ct = set(_norm_tokens(item.name))
                            if wt and all(any(w in c or c in w for c in ct) for w in wt):
                                best = item
                                break
                except Exception:
                    pass
                if best is not None:
                    target = best
        elif low in fmap:
            target = fmap[low]
        else:
            parts = Path(raw).parts
            if parts and parts[0].lower() in fmap:
                target = fmap[parts[0].lower()].joinpath(*parts[1:])
            else:
                target = (home / "Desktop") / raw
        if fn:
            target = target / fn
    if _is_protected(target):
        raise PermissionError(f"Percorso protetto non consentito: {target}")
    return target

ctx_mod = types.ModuleType("jarvis_ctx")
ctx_mod.resolve_path = _resolve_path
ctx_mod.is_protected = _is_protected
ctx_mod.google_drive_root = _google_drive_root
ctx_mod.chrome_path = lambda: "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
sys.modules["jarvis_ctx"] = ctx_mod

def main():
    payload = json.loads(sys.stdin.read() or "{}")
    script_path = payload["script_path"]
    mode = payload["mode"]
    args = payload.get("args")
    ns = {"__name__": "__jarvis_custom_tool__", "__file__": script_path}
    with open(script_path, "r", encoding="utf-8") as fh:
        src = fh.read()
    exec(compile(src, script_path, "exec"), ns)
    if mode == "self_test":
        fn = ns.get("self_test")
        if not callable(fn):
            raise RuntimeError("Funzione self_test(tmp_dir) non trovata.")
        out = fn(payload["tmp_dir"])
    else:
        fn = ns.get("run")
        if not callable(fn):
            raise RuntimeError("Funzione run(args) non trovata.")
        out = fn(args if isinstance(args, dict) else {})
    if not isinstance(out, dict):
        out = {"ok": True, "result": out}
    print("__JARVIS_TOOL_JSON_START__")
    print(json.dumps(out, ensure_ascii=False, default=str))

if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback
        print("__JARVIS_TOOL_JSON_START__")
        print(json.dumps({
            "ok": False,
            "error": f"{type(exc).__name__}: {exc}",
            "traceback": traceback.format_exc()[-1800:],
        }, ensure_ascii=False))
        sys.exit(1)
'''


def _execute_script_isolated(script_path, mode="run", args=None, timeout=EXEC_TIMEOUT_SEC):
    """Esegue un custom tool Python in un subprocess isolato con timeout e harness jarvis_ctx."""
    tmp_sandbox = None
    runner_dir = tempfile.mkdtemp(prefix="jarvis_forge_run_")
    try:
        runner_file = Path(runner_dir) / "runner.py"
        runner_file.write_text(_RUNNER_HARNESS, encoding="utf-8")
        payload = {
            "script_path": str(script_path),
            "mode": mode,
            "args": args or {},
        }
        if mode == "self_test":
            tmp_sandbox = tempfile.mkdtemp(prefix="jarvis_forge_sandbox_")
            payload["tmp_dir"] = tmp_sandbox

        env = dict(os.environ)
        env["PATH"] = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:" + env.get("PATH", "")
        env["PYTHONUNBUFFERED"] = "1"
        proc = subprocess.run(
            [sys.executable, str(runner_file)],
            input=json.dumps(payload, ensure_ascii=False),
            capture_output=True,
            text=True,
            timeout=timeout,
            env=env,
        )
        stdout = proc.stdout or ""
        marker = "__JARVIS_TOOL_JSON_START__"
        if marker in stdout:
            json_part = stdout.split(marker, 1)[1].strip()
            try:
                parsed = json.loads(json_part)
                if isinstance(parsed, dict):
                    return parsed
            except json.JSONDecodeError:
                pass
        stderr = (proc.stderr or "").strip()
        if proc.returncode == 0:
            return {"ok": True, "stdout": stdout[:2500]}
        return {
            "ok": False,
            "error": f"Errore esecuzione (exit {proc.returncode}): {(stderr or stdout)[:1000]}",
            "traceback": stderr[-1500:],
        }
    except subprocess.TimeoutExpired:
        return {
            "ok": False,
            "error": f"Timeout ({timeout}s) durante l'esecuzione del tool personalizzato.",
        }
    except Exception as err:
        return {"ok": False, "error": f"Errore lancio subprocess isolato: {err}"}
    finally:
        shutil.rmtree(runner_dir, ignore_errors=True)
        if tmp_sandbox:
            shutil.rmtree(tmp_sandbox, ignore_errors=True)


# ---------------------------------------------------------------------------
# Coder LLM — Generazione & Auto-Riparazione del Codice
# ---------------------------------------------------------------------------

def _call_coder_gemini(api_key, prompt_text, system_text):
    """Chiama i modelli Gemini coder in cascata (es. 3.6-flash -> 3.5-flash -> 3.5-flash-lite)."""
    if not api_key:
        raise RuntimeError("Chiave Gemini non disponibile per generare il tool.")
    last_err = None
    for model in _get_coder_models():
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        payload = {
            "system_instruction": {"parts": [{"text": system_text}]},
            "contents": [{"role": "user", "parts": [{"text": prompt_text}]}],
            "generationConfig": {
                "temperature": 0.15,
                "maxOutputTokens": 4096,
                "responseMimeType": "application/json",
            },
        }
        req = urllib.request.Request(
            url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "x-goog-api-key": api_key,
                "User-Agent": FORGE_USER_AGENT,
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=22) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            cands = data.get("candidates") or []
            if not cands:
                last_err = f"{model}: risposta vuota"
                continue
            parts = (cands[0].get("content") or {}).get("parts") or []
            raw_txt = "".join(
                p.get("text", "") for p in parts if isinstance(p, dict) and not p.get("thought")
            ).strip()
            if not raw_txt:
                last_err = f"{model}: nessun testo generato"
                continue
            return _parse_json_spec(raw_txt), model
        except urllib.error.HTTPError as err:
            body = err.read().decode("utf-8", errors="ignore")[:220]
            last_err = f"{model} HTTP {err.code}: {body}"
            if err.code in (400, 401, 403):
                break
            continue
        except Exception as err:
            last_err = f"{model}: {err}"
            continue
    raise RuntimeError(f"Impossibile contattare il modello coder Gemini ({last_err}).")


def _parse_json_spec(raw_text):
    txt = str(raw_text or "").strip()
    if txt.startswith("```"):
        txt = re.sub(r"^```(?:json)?\s*", "", txt)
        txt = re.sub(r"\s*```$", "", txt)
    try:
        obj = json.loads(txt)
        if isinstance(obj, dict):
            return obj
    except json.JSONDecodeError:
        pass
    m = re.search(r"\{.*\}", txt, flags=re.DOTALL)
    if m:
        obj = json.loads(m.group(0))
        if isinstance(obj, dict):
            return obj
    raise ValueError("Il modello coder non ha restituito un JSON valido.")


def _sanitize_parameters_schema(schema):
    """Garantisce che lo schema parametri sia 100% compatibile con Gemini functionDeclarations."""
    if not isinstance(schema, dict):
        return {"type": "OBJECT", "properties": {}}
    props_in = schema.get("properties") if isinstance(schema.get("properties"), dict) else {}
    clean_props = {}
    valid_types = {"STRING", "INTEGER", "NUMBER", "BOOLEAN", "ARRAY", "OBJECT"}
    for k, v in list(props_in.items())[:12]:
        key = re.sub(r"[^a-zA-Z0-9_]", "_", str(k).strip())
        if not key or not isinstance(v, dict):
            continue
        t = str(v.get("type") or "STRING").upper()
        if t not in valid_types:
            t = "STRING"
        prop = {
            "type": t,
            "description": str(v.get("description") or f"Parametro {key}")[:260],
        }
        if t == "ARRAY":
            prop["items"] = {"type": "STRING"}
        clean_props[key] = prop
    req_in = schema.get("required") if isinstance(schema.get("required"), list) else []
    clean_req = [r for r in req_in if isinstance(r, str) and r in clean_props]
    out = {"type": "OBJECT", "properties": clean_props}
    if clean_req:
        out["required"] = clean_req
    return out


def _build_coder_system_prompt(env_info):
    return (
        "Sei l'architetto Python della Fabbrica di Tool di J.A.R.V.I.S. su macOS.\n"
        f"AMBIENTE REALE SUL MACBOOK PRO:\n"
        f"- Python: {env_info['python_version']} (compatibile Python 3.9: VIETATE annotazioni 'str | None' o match/case!)\n"
        f"- Pacchetti terzi installati: {env_info['extra_packages']} + tutta la libreria standard Python.\n"
        f"- Utility CLI disponibili: {list(env_info['cli_tools'].keys())}\n"
        "- Modulo helper pre-caricato 'jarvis_ctx' (import jarvis_ctx):\n"
        "  * jarvis_ctx.resolve_path(folder_or_path, filename='') -> Path sicuro (risolve Desktop, Downloads, Documents, Google Drive, Il mio Drive, percorsi assoluti; blocca cartelle protette).\n"
        "  * jarvis_ctx.google_drive_root() -> Path o None\n"
        "  * jarvis_ctx.chrome_path() -> percorso Google Chrome per eventuale --headless=new --print-to-pdf\n\n"
        "REGOLE DI SICUREZZA RIGIDE (VIOLAZIONE = RIGETTO IMMEDIATO):\n"
        "1. VIETATO usare eval, exec, compile, __import__, os.system, os.popen, subprocess con shell=True, osascript, sudo, rm, launchctl, diskutil.\n"
        "2. Se usi subprocess.run, usa SOLO liste esplicite con binari sicuri (sips, textutil, afconvert, mdls, mdfind, ffmpeg, ffprobe, zip, unzip, tar, python3, node, Google Chrome) e timeout.\n"
        "3. NON accedere mai a gemini.key, atom.token, tuya.json, jarvis.sqlite3, .ssh, Keychain, ~/Jarvis, /System.\n"
        "4. PREFERISCI SEMPRE modalità non distruttiva ('safe_read_create'): salva i risultati in NUOVI file o in una nuova sottocartella invece di cancellare/sovrascrivere originali, a meno che l'utente non chieda esplicitamente di rinominare/spostare/eliminare file esistenti.\n"
        "5. Il codice DEVE definire ESATTAMENTE due funzioni top-level:\n"
        "   - def run(args): riceve un dict 'args', esegue davvero l'operazione richiesta, e restituisce un dict JSON-serializzabile con {'ok': True/False, 'message': '...', ...}.\n"
        "   - def self_test(tmp_dir): riceve una cartella temporanea reale 'tmp_dir', crea lì dentro piccoli file di prova realistici, chiama run(...) usando percorsi dentro tmp_dir, verifica con assert che il risultato abbia ok=True e gli output attesi esistano davvero, e restituisce {'ok': True, 'checked': '...'}.\n\n"
        "FORMATO RISPOSTA: restituisci ESCLUSIVAMENTE un oggetto JSON con queste chiavi:\n"
        "{\n"
        '  "name": "nome_snake_case_breve",\n'
        '  "description": "Descrizione chiara in italiano di cosa fa il tool e quando usarlo (max 300 caratteri)",\n'
        '  "summary_italian": "Spiegazione in 1-2 frasi semplici per l\'utente di cosa fa lo script",\n'
        '  "parameters": {"type": "OBJECT", "properties": {...}, "required": [...]},\n'
        '  "code": "codice Python completo e pulito"\n'
        "}"
    )


# ---------------------------------------------------------------------------
# Dichiarazioni Dinamiche per Gemini & Hot-Reload
# ---------------------------------------------------------------------------

def _manifest_entry_to_declaration(entry):
    name = entry.get("name", "")
    desc = str(entry.get("description") or f"Strumento personalizzato {name}").strip()
    if entry.get("risk_level") == "modifies_existing" and not entry.get("approved"):
        desc += " [RICHIEDE APPROVAZIONE UTENTE tramite manage_custom_tools(action='approve_and_run') prima della prima esecuzione]"
    return {
        "name": f"{CUSTOM_TOOL_PREFIX}{name}",
        "description": f"[Tool Appreso da J.A.R.V.I.S.] {desc}"[:420],
        "parameters": _sanitize_parameters_schema(entry.get("parameters")),
    }


def get_local_custom_declarations(tools_dir=None):
    """Restituisce le functionDeclarations dei tool personalizzati verificati in locale
    (inclusi quelli in attesa di approvazione Opzione A, così Jarvis ricorda sempre di averli creati
    mentre run_custom_tool blocca comunque l'esecuzione finché non sono approvati)."""
    manifest = load_manifest(tools_dir)
    decls = []
    for name, entry in sorted(manifest.get("tools", {}).items()):
        if not isinstance(entry, dict) or entry.get("status") != "verified":
            continue
        decls.append(_manifest_entry_to_declaration(entry))
    return decls


def get_custom_tools_prompt_summary(tools_dir=None, remote_fetcher=None):
    """Restituisce un elenco sintetico dei tool appresi da iniettare nel system prompt."""
    decls = get_active_custom_declarations(tools_dir=tools_dir, remote_fetcher=remote_fetcher)
    if not decls:
        return ""
    lines = ["COMPETENZE PERSONALIZZATE APPRESE DA J.A.R.V.I.S. (già testate e pronte all'uso):"]
    for d in decls[:30]:
        lines.append(f"- {d['name']}: {d['description']}")
    return "\n".join(lines)


def get_active_custom_declarations(tools_dir=None, remote_fetcher=None, force_refresh=False):
    """Ottiene le dichiarazioni attive sia sul MacBook Pro (locale) sia sul Mac mini (via tunnel :8771 + mirror locale)."""
    is_mini = Path.home().name == "giannadori"
    if not is_mini and not os.environ.get("JARVIS_REMOTE_AGENT_URL", "").strip():
        return get_local_custom_declarations(tools_dir)

    now = time.monotonic()
    with _FORGE_LOCK:
        if not force_refresh and (now - _MANIFEST_CACHE["fetched_at"]) < 15.0 and _MANIFEST_CACHE["tools"]:
            return list(_MANIFEST_CACHE["tools"])

    if callable(remote_fetcher):
        try:
            res = remote_fetcher("manage_custom_tools", {"action": "list_declarations"})
            if isinstance(res, dict) and res.get("ok") and isinstance(res.get("declarations"), list):
                decls = res["declarations"]
                with _FORGE_LOCK:
                    _MANIFEST_CACHE["fetched_at"] = time.monotonic()
                    _MANIFEST_CACHE["tools"] = decls
                save_manifest_mirror(decls, tools_dir)
                return list(decls)
        except Exception:
            pass

    mirror = load_manifest_mirror(tools_dir)
    with _FORGE_LOCK:
        _MANIFEST_CACHE["fetched_at"] = time.monotonic()
        _MANIFEST_CACHE["tools"] = mirror
    return list(mirror)


def invalidate_manifest_cache(new_declarations=None, tools_dir=None):
    with _FORGE_LOCK:
        _MANIFEST_CACHE["fetched_at"] = time.monotonic() if new_declarations is not None else 0.0
        if new_declarations is not None:
            _MANIFEST_CACHE["tools"] = list(new_declarations)
    if new_declarations is not None:
        save_manifest_mirror(new_declarations, tools_dir)


# ---------------------------------------------------------------------------
# Esecuzione & Ciclo Completo della Fabbrica (Forge / Repair / Approve / Rollback)
# ---------------------------------------------------------------------------

def run_custom_tool(name, args=None, tools_dir=None, confirmed=False):
    """Esegue un tool personalizzato verificato in subprocess isolato, rispettando Opzione A."""
    norm = normalize_tool_name(name)
    tdir = tools_dir or get_custom_tools_dir()
    manifest = load_manifest(tdir)
    entry = manifest.get("tools", {}).get(norm)
    if not isinstance(entry, dict):
        return {
            "ok": False,
            "error": f"Strumento personalizzato '{norm}' non trovato. Usa manage_custom_tools(action='list_tools') per vedere quelli disponibili.",
        }

    script_path = tdir / f"{norm}.py"
    if not script_path.is_file():
        return {"ok": False, "error": f"File dello strumento '{norm}' mancante su disco."}

    # Ri-verifica AST prima di ogni esecuzione (difesa in profondità contro manomissioni)
    audit = audit_tool_code(script_path.read_text(encoding="utf-8", errors="replace"))
    if not audit["safe"]:
        return {
            "ok": False,
            "security_blocked": True,
            "error": "Esecuzione bloccata dallo scanner di sicurezza: " + "; ".join(audit["violations"]),
        }

    # Gate Opzione A: se modifica/elimina file esistenti e non è ancora approvato dall'utente, ferma e chiedi conferma!
    effective_risk = "modifies_existing" if (
        entry.get("risk_level") == "modifies_existing" or audit["risk_level"] == "modifies_existing"
    ) else "safe_read_create"

    if effective_risk == "modifies_existing" and not entry.get("approved") and not confirmed:
        return {
            "ok": False,
            "awaiting_approval": True,
            "tool_name": f"{CUSTOM_TOOL_PREFIX}{norm}",
            "risk_level": "modifies_existing",
            "risk_reasons": audit["risk_reasons"] or entry.get("risk_reasons") or ["modifica file esistenti"],
            "summary_italian": entry.get("summary_italian") or entry.get("description") or "",
            "error": (
                f"Lo strumento '{norm}' richiede prima la tua approvazione (Opzione A) perché "
                f"{', '.join(audit['risk_reasons'] or ['modifica file esistenti'])}. "
                "Chiedi conferma all'utente e, appena risponde sì, invoca manage_custom_tools(action='approve_and_run', name=..., run_args=..., confirmed=true)."
            ),
        }

    if confirmed and not entry.get("approved"):
        entry["approved"] = True
        entry["approved_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        manifest["tools"][norm] = entry
        save_manifest(manifest, tdir)

    result = _execute_script_isolated(script_path, mode="run", args=args or {}, timeout=EXEC_TIMEOUT_SEC)
    entry["usage_count"] = int(entry.get("usage_count") or 0) + 1
    entry["last_used_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    entry["last_ok"] = bool(result.get("ok"))
    manifest["tools"][norm] = entry
    save_manifest(manifest, tdir)

    if isinstance(result, dict):
        result.setdefault("tool_name", f"{CUSTOM_TOOL_PREFIX}{norm}")
        if not result.get("ok"):
            result["can_auto_repair"] = True
    return result


def _save_verified_tool(spec, code_str, audit, coder_model, tools_dir=None):
    tdir = tools_dir or get_custom_tools_dir()
    tdir.mkdir(parents=True, exist_ok=True)
    vdir = _versions_dir(tdir)
    vdir.mkdir(parents=True, exist_ok=True)

    manifest = load_manifest(tdir)
    tools = manifest.setdefault("tools", {})
    norm = normalize_tool_name(spec.get("name") or "")
    if not TOOL_NAME_RE.fullmatch(norm):
        raise ValueError(f"Nome tool non valido: '{norm}'.")
    if norm not in tools and len(tools) >= MAX_CUSTOM_TOOLS:
        raise ValueError(f"Limite massimo di {MAX_CUSTOM_TOOLS} tool personalizzati raggiunto. Elimina quelli inutilizzati.")

    prev = tools.get(norm)
    version = int(prev.get("version") or 0) + 1 if isinstance(prev, dict) else 1
    script_path = tdir / f"{norm}.py"

    # Backup versione precedente per rollback sicuro
    if script_path.is_file() and prev:
        prev_ver = int(prev.get("version") or 1)
        backup_file = vdir / f"{norm}_v{prev_ver}.py"
        shutil.copy2(str(script_path), str(backup_file))

    script_path.write_text(code_str, encoding="utf-8")

    risk_level = audit["risk_level"]
    # Opzione A: safe_read_create è approvato subito in automatico; modifies_existing aspetta conferma utente
    # (se era già approvato in precedenza e il rischio non è aumentato, mantiene l'approvazione)
    auto_approved = (risk_level == "safe_read_create") or (
        isinstance(prev, dict) and bool(prev.get("approved")) and prev.get("risk_level") == risk_level
    )

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    entry = {
        "name": norm,
        "version": version,
        "description": str(spec.get("description") or f"Tool personalizzato {norm}").strip()[:350],
        "summary_italian": str(spec.get("summary_italian") or spec.get("description") or "").strip()[:400],
        "parameters": _sanitize_parameters_schema(spec.get("parameters")),
        "risk_level": risk_level,
        "risk_reasons": audit["risk_reasons"],
        "approved": auto_approved,
        "status": "verified",
        "coder_model": coder_model,
        "created_at": prev.get("created_at", now_str) if isinstance(prev, dict) else now_str,
        "updated_at": now_str,
        "usage_count": int(prev.get("usage_count") or 0) if isinstance(prev, dict) else 0,
    }
    tools[norm] = entry
    save_manifest(manifest, tdir)
    return entry, script_path


def _forge_tool_core(
    goal,
    name_hint="",
    supplied_code="",
    supplied_description="",
    supplied_parameters=None,
    existing_code="",
    error_context="",
    api_key="",
    tools_dir=None,
):
    """Ciclo completo Genera -> Audit AST -> Sandbox Self-Test -> Auto-Riparazione (max 3 tentativi)."""
    tdir = tools_dir or get_custom_tools_dir()
    env_info = detect_runtime_environment()
    sys_prompt = _build_coder_system_prompt(env_info)
    resolved_key = _load_gemini_key(api_key)

    attempt_history = []
    last_code = str(supplied_code or "").strip()
    last_spec = {
        "name": normalize_tool_name(name_hint or "custom_skill"),
        "description": str(supplied_description or goal or "").strip(),
        "summary_italian": str(supplied_description or goal or "").strip(),
        "parameters": supplied_parameters or {"type": "OBJECT", "properties": {}},
    }
    used_model = "supplied_code"

    for attempt in range(1, MAX_FORGE_ATTEMPTS + 1):
        need_llm = (attempt > 1) or (not last_code)
        if need_llm:
            prompt_lines = [
                f"OBIETTIVO DEL NUOVO TOOL: {goal}",
            ]
            if name_hint:
                prompt_lines.append(f"NOME SUGGERITO (snake_case): {normalize_tool_name(name_hint)}")
            if existing_code and attempt == 1:
                prompt_lines.append(f"CODICE ESISTENTE DA AGGIORNARE/RIPARARE:\n```python\n{existing_code}\n```")
            if error_context and attempt == 1:
                prompt_lines.append(f"ERRORE RISCONTRATO DA CORREGGERE:\n{error_context}")
            if attempt_history:
                prompt_lines.append("TENTATIVI PRECEDENTI FALLITI (CORREGGI TUTTI QUESTI ERRORI):")
                for h in attempt_history[-2:]:
                    prompt_lines.append(f"- Tentativo {h['attempt']}: {h['error']}")
                if last_code:
                    prompt_lines.append(f"ULTIMO CODICE GENERATO DA CORREGGERE:\n```python\n{last_code}\n```")
            prompt_lines.append(
                "Genera il JSON completo con codice Python 3.9 pulito, sicuro, auto-testato in self_test(tmp_dir) "
                "e pronto per girare sul MacBook Pro."
            )
            try:
                spec, used_model = _call_coder_gemini(resolved_key, "\n\n".join(prompt_lines), sys_prompt)
            except Exception as err:
                attempt_history.append({"attempt": attempt, "stage": "coder_llm", "error": str(err)})
                break
            last_spec = spec
            last_code = str(spec.get("code") or "").strip()
            if name_hint and not TOOL_NAME_RE.fullmatch(normalize_tool_name(last_spec.get("name"))):
                last_spec["name"] = normalize_tool_name(name_hint)
            elif not last_spec.get("name"):
                last_spec["name"] = normalize_tool_name(name_hint or "custom_skill")
            else:
                last_spec["name"] = normalize_tool_name(last_spec["name"])

        # 1. Static AST Security Audit
        audit = audit_tool_code(last_code)
        if not audit["safe"]:
            attempt_history.append({
                "attempt": attempt,
                "stage": "security_audit",
                "error": "; ".join(audit["violations"]),
            })
            continue

        # 2. Sandbox Self-Test in subprocess isolato
        stage_dir = tempfile.mkdtemp(prefix="jarvis_forge_stage_")
        try:
            staged_py = Path(stage_dir) / f"{last_spec['name']}.py"
            staged_py.write_text(last_code, encoding="utf-8")
            test_res = _execute_script_isolated(staged_py, mode="self_test", timeout=SANDBOX_TIMEOUT_SEC)
        finally:
            shutil.rmtree(stage_dir, ignore_errors=True)

        if not isinstance(test_res, dict) or not test_res.get("ok"):
            err_msg = str(test_res.get("error") or "self_test ha restituito ok=False")
            tb = str(test_res.get("traceback") or "")
            attempt_history.append({
                "attempt": attempt,
                "stage": "sandbox_self_test",
                "error": f"{err_msg}\n{tb}"[-1200:],
            })
            continue

        # 3. Superati sicurezza + sandbox test -> registra permanentemente!
        try:
            entry, saved_path = _save_verified_tool(last_spec, last_code, audit, used_model, tools_dir=tdir)
        except Exception as save_err:
            return {
                "ok": False,
                "error": f"Errore salvataggio tool verificato: {save_err}",
                "attempts": attempt,
            }

        return {
            "ok": True,
            "entry": entry,
            "script_path": str(saved_path),
            "attempts": attempt,
            "self_test_result": test_res,
            "declarations": get_local_custom_declarations(tdir),
        }

    return {
        "ok": False,
        "error": (
            f"Non sono riuscito a creare uno strumento funzionante e sicuro dopo {len(attempt_history)} tentativi. "
            f"Ultimo errore: {attempt_history[-1]['error'] if attempt_history else 'sconosciuto'}"
        ),
        "attempts": attempt_history,
    }


def _forge_job_worker(job_id, params, tools_dir):
    try:
        res = _forge_tool_core(
            goal=params["goal"],
            name_hint=params.get("name_hint", ""),
            supplied_code=params.get("code", ""),
            supplied_description=params.get("description", ""),
            supplied_parameters=params.get("parameters"),
            existing_code=params.get("existing_code", ""),
            error_context=params.get("error_context", ""),
            api_key=params.get("_api_key", ""),
            tools_dir=tools_dir,
        )
        if not res.get("ok"):
            with _FORGE_LOCK:
                _FORGE_JOBS[job_id]["status"] = "failed"
                _FORGE_JOBS[job_id]["result"] = res
                _FORGE_JOBS[job_id]["done_event"].set()
            return

        entry = res["entry"]
        final_out = {
            "ok": True,
            "status": "created_and_verified",
            "tool_name": f"{CUSTOM_TOOL_PREFIX}{entry['name']}",
            "version": entry["version"],
            "risk_level": entry["risk_level"],
            "risk_reasons": entry["risk_reasons"],
            "approved": entry["approved"],
            "summary_italian": entry["summary_italian"],
            "description": entry["description"],
            "attempts": res["attempts"],
            "coder_model": entry["coder_model"],
            "self_test_passed": True,
            "declarations": res["declarations"],
        }

        run_args = params.get("run_args")
        should_run = bool(params.get("auto_run")) and (run_args is not None)
        if should_run:
            if entry["risk_level"] == "modifies_existing" and not entry["approved"]:
                final_out["status"] = "awaiting_approval"
                final_out["awaiting_approval"] = True
                final_out["message"] = (
                    f"Ho creato e testato in sandbox il nuovo strumento '{entry['name']}' "
                    f"({entry['summary_italian']}). Siccome {', '.join(entry['risk_reasons'] or ['modifica file esistenti'])}, "
                    "chiedo prima la tua conferma (Opzione A): vuoi che lo approvi e lo esegua adesso?"
                )
            else:
                exec_res = run_custom_tool(entry["name"], args=run_args, tools_dir=tools_dir)
                final_out["status"] = "created_and_executed"
                final_out["execution_result"] = exec_res
                final_out["ok"] = bool(exec_res.get("ok"))
                if exec_res.get("ok"):
                    final_out["message"] = (
                        f"Ho creato, testato ed eseguito il nuovo strumento permanente '{entry['name']}': "
                        f"{exec_res.get('message') or 'completato con successo.'}"
                    )
                else:
                    final_out["error"] = exec_res.get("error") or "Errore durante l'esecuzione del tool appena creato."
        else:
            if entry["risk_level"] == "modifies_existing" and not entry["approved"]:
                final_out["status"] = "awaiting_approval"
                final_out["awaiting_approval"] = True
                final_out["message"] = (
                    f"Ho creato e testato in sandbox lo strumento '{entry['name']}'. "
                    "Prima della prima esecuzione reale serve la tua conferma perché modifica/sposta file esistenti."
                )
            else:
                final_out["message"] = (
                    f"Nuovo strumento permanente '{entry['name']}' creato, verificato e attivato "
                    f"({entry['summary_italian']})."
                )

        with _FORGE_LOCK:
            _FORGE_JOBS[job_id]["status"] = "completed"
            _FORGE_JOBS[job_id]["result"] = final_out
            _FORGE_JOBS[job_id]["done_event"].set()
    except Exception as exc:
        with _FORGE_LOCK:
            _FORGE_JOBS[job_id]["status"] = "failed"
            _FORGE_JOBS[job_id]["result"] = {"ok": False, "error": f"Errore interno Tool Forge: {exc}"}
            _FORGE_JOBS[job_id]["done_event"].set()


def manage_custom_tools(
    action,
    name="",
    goal="",
    description="",
    parameters=None,
    code="",
    run_args=None,
    error_context="",
    confirmed=False,
    job_id="",
    _api_key="",
    tools_dir=None,
):
    """Entry-point principale del meta-agente Fabbrica di Tool (Opzione A)."""
    act = str(action or "").strip().lower()
    tdir = tools_dir or get_custom_tools_dir()

    if act == "list_declarations":
        return {"ok": True, "declarations": get_local_custom_declarations(tdir)}

    if act == "list_tools":
        manifest = load_manifest(tdir)
        items = []
        for nm, entry in sorted(manifest.get("tools", {}).items()):
            if not isinstance(entry, dict):
                continue
            items.append({
                "tool_name": f"{CUSTOM_TOOL_PREFIX}{nm}",
                "name": nm,
                "version": entry.get("version", 1),
                "description": entry.get("description", ""),
                "summary_italian": entry.get("summary_italian", ""),
                "risk_level": entry.get("risk_level", "safe_read_create"),
                "approved": bool(entry.get("approved")),
                "usage_count": entry.get("usage_count", 0),
                "updated_at": entry.get("updated_at", ""),
            })
        return {
            "ok": True,
            "count": len(items),
            "tools_dir": str(tdir),
            "tools": items,
            "declarations": get_local_custom_declarations(tdir),
        }

    if act == "inspect_tool":
        norm = normalize_tool_name(name)
        manifest = load_manifest(tdir)
        entry = manifest.get("tools", {}).get(norm)
        script_path = tdir / f"{norm}.py"
        if not isinstance(entry, dict) or not script_path.is_file():
            return {"ok": False, "error": f"Strumento '{norm}' non trovato."}
        src = script_path.read_text(encoding="utf-8", errors="replace")
        return {
            "ok": True,
            "tool": entry,
            "code_excerpt": src[:3500],
            "script_path": str(script_path),
        }

    if act == "job_status":
        with _FORGE_LOCK:
            if not _FORGE_JOBS:
                return {"ok": True, "jobs": [], "message": "Nessuna creazione tool in corso."}
            tid = str(job_id or "").strip()
            selected = [_FORGE_JOBS[tid]] if (tid and tid in _FORGE_JOBS) else list(_FORGE_JOBS.values())[-3:]
            out_jobs = []
            for j in selected:
                out_jobs.append({
                    "job_id": j["job_id"],
                    "status": j["status"],
                    "goal": j["goal"],
                    "started_at": j["started_at"],
                    "result": j.get("result"),
                })
        return {"ok": True, "jobs": out_jobs}

    if act == "run_tool":
        if not name:
            return {"ok": False, "error": "Specifica 'name' dello strumento personalizzato da eseguire."}
        return run_custom_tool(name, args=run_args if isinstance(run_args, dict) else {}, tools_dir=tdir, confirmed=bool(confirmed))

    if act == "approve_and_run":
        if not name:
            return {"ok": False, "error": "Specifica 'name' dello strumento da approvare ed eseguire."}
        if not confirmed:
            return {
                "ok": False,
                "awaiting_approval": True,
                "error": "Passa confirmed=true SOLO dopo che l'utente ha confermato esplicitamente a voce o in chat.",
            }
        res = run_custom_tool(name, args=run_args if isinstance(run_args, dict) else {}, tools_dir=tdir, confirmed=True)
        res["declarations"] = get_local_custom_declarations(tdir)
        return res

    if act == "delete_tool":
        norm = normalize_tool_name(name)
        manifest = load_manifest(tdir)
        if norm not in manifest.get("tools", {}):
            return {"ok": False, "error": f"Strumento '{norm}' non trovato."}
        if not confirmed:
            return {
                "ok": False,
                "confirmation_required": True,
                "tool_name": f"{CUSTOM_TOOL_PREFIX}{norm}",
                "error": f"Chiedi prima conferma all'utente: vuoi davvero eliminare lo strumento personalizzato '{norm}'?",
            }
        del manifest["tools"][norm]
        save_manifest(manifest, tdir)
        script_path = tdir / f"{norm}.py"
        if script_path.is_file():
            script_path.unlink()
        return {
            "ok": True,
            "deleted": norm,
            "message": f"Strumento personalizzato '{norm}' eliminato.",
            "declarations": get_local_custom_declarations(tdir),
        }

    if act == "rollback_tool":
        norm = normalize_tool_name(name)
        manifest = load_manifest(tdir)
        entry = manifest.get("tools", {}).get(norm)
        if not isinstance(entry, dict):
            return {"ok": False, "error": f"Strumento '{norm}' non trovato."}
        vdir = _versions_dir(tdir)
        prev_files = sorted(vdir.glob(f"{norm}_v*.py"), reverse=True) if vdir.is_dir() else []
        if not prev_files:
            return {"ok": False, "error": f"Nessuna versione precedente salvata per '{norm}'."}
        prev_code = prev_files[0].read_text(encoding="utf-8", errors="replace")
        audit = audit_tool_code(prev_code)
        if not audit["safe"]:
            return {"ok": False, "error": "La versione precedente non supera il controllo di sicurezza."}
        (tdir / f"{norm}.py").write_text(prev_code, encoding="utf-8")
        entry["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        entry["rolled_back_from"] = prev_files[0].name
        manifest["tools"][norm] = entry
        save_manifest(manifest, tdir)
        return {
            "ok": True,
            "tool_name": f"{CUSTOM_TOOL_PREFIX}{norm}",
            "restored_file": prev_files[0].name,
            "message": f"Ripristinata la versione precedente dello strumento '{norm}' ({prev_files[0].name}).",
            "declarations": get_local_custom_declarations(tdir),
        }

    if act in ("forge_and_run", "create_tool", "update_tool", "repair_tool"):
        goal_txt = str(goal or description or "").strip()
        existing_code = ""
        norm_hint = normalize_tool_name(name) if name else ""

        if act in ("update_tool", "repair_tool"):
            if not norm_hint:
                return {"ok": False, "error": "Specifica 'name' dello strumento da aggiornare o riparare."}
            sp = tdir / f"{norm_hint}.py"
            manifest = load_manifest(tdir)
            entry = manifest.get("tools", {}).get(norm_hint) or {}
            if sp.is_file():
                existing_code = sp.read_text(encoding="utf-8", errors="replace")
            if not goal_txt:
                goal_txt = str(entry.get("description") or f"Ripara/migliora lo strumento {norm_hint}")

        if not goal_txt and not str(code or "").strip():
            return {"ok": False, "error": "Specifica 'goal' (cosa deve fare il nuovo strumento) oppure 'code'."}

        new_job_id = f"forge_{int(time.time() * 1000)}"
        done_event = threading.Event()
        params = {
            "goal": goal_txt,
            "name_hint": norm_hint,
            "code": str(code or ""),
            "description": str(description or goal_txt),
            "parameters": parameters,
            "existing_code": existing_code,
            "error_context": str(error_context or ""),
            "run_args": run_args if isinstance(run_args, dict) else ({} if act == "forge_and_run" else None),
            "auto_run": act == "forge_and_run",
            "_api_key": _api_key,
        }
        with _FORGE_LOCK:
            _FORGE_JOBS[new_job_id] = {
                "job_id": new_job_id,
                "status": "running",
                "goal": goal_txt[:200],
                "started_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "result": None,
                "done_event": done_event,
            }
            if len(_FORGE_JOBS) > 10:
                oldest = next(iter(_FORGE_JOBS))
                del _FORGE_JOBS[oldest]

        worker = threading.Thread(target=_forge_job_worker, args=(new_job_id, params, tdir), daemon=True)
        worker.start()
        done_event.wait(timeout=SYNC_WAIT_BUDGET_SEC)

        with _FORGE_LOCK:
            job = _FORGE_JOBS[new_job_id]
            status = job["status"]
            res = job["result"]

        if status == "running":
            return {
                "ok": True,
                "status": "running_in_background",
                "job_id": new_job_id,
                "message": (
                    "Sto generando, verificando e testando in sandbox il nuovo strumento sul MacBook Pro. "
                    "Chiedimi tra qualche secondo lo stato per vedere il risultato."
                ),
            }
        return res if isinstance(res, dict) else {"ok": False, "error": "Risultato forge non disponibile."}

    return {"ok": False, "error": f"Azione manage_custom_tools non riconosciuta: {act}"}
