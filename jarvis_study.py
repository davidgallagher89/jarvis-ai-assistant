#!/usr/bin/env python3
"""Motore di Studio Autonomo, Sonno REM e Briefing Mattutino per J.A.R.V.I.S.

Gira in autonomia sul Mac mini (o su richiesta via API/tool), scegliendo da solo
gli argomenti dalle conversazioni recenti, memorie e progetti BOINC attivi,
cercando fonti reali sul web (Wikipedia IT/EN, Google News, arXiv) e salvando
schede strutturate in un database SQLite dedicato (data/jarvis_study.sqlite3).
"""

import difflib
import json
import os
import re
import sqlite3
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if os.environ.get("LOCALAPPDATA"):
    DEFAULT_DATA_DIR = Path(os.environ["LOCALAPPDATA"]) / "Jarvis" / "data"
elif os.name == "posix" and sys.platform == "darwin":
    DEFAULT_DATA_DIR = Path.home() / "Library" / "Application Support" / "Jarvis" / "data"
else:
    DEFAULT_DATA_DIR = Path.home() / ".local" / "share" / "jarvis" / "data"

DATA_DIR = Path(os.environ.get("JARVIS_DATA_DIR", DEFAULT_DATA_DIR)).resolve()
MAIN_DB_PATH = DATA_DIR / "jarvis.sqlite3"
STUDY_DB_PATH = DATA_DIR / "jarvis_study.sqlite3"
CONFIG_DIR = Path(os.environ.get("JARVIS_CONFIG_DIR", DATA_DIR.parent)).resolve()
KEY_FILE = CONFIG_DIR / "gemini.key"
SERVER_LOG_PATH = Path.home() / "Library" / "Logs" / "Jarvis" / "server.log"

GEMINI_MODEL = os.environ.get("JARVIS_STUDY_MODEL") or os.environ.get("JARVIS_MODEL", "gemini-3.5-flash-lite")
# Bloccato SOLO sul modello Lite (gratuito/leggero): non scala MAI su modelli più grandi o a quota ridotta.
FALLBACK_MODELS = [GEMINI_MODEL]
USER_AGENT = "JarvisAutonomousStudy/1.0 (https://localhost; personal research assistant)"
DEFAULT_BASE_DAILY_RPD = 500            # Stima base Free Tier Flash-Lite (~500 RPD, reset alle 09:00 ora italiana)
DEFAULT_QUOTA_PCT = 40                  # Default: 40% (= 200 chiamate/giorno; 10% Dev + 30% Varietà)
DEFAULT_DAILY_API_BUDGET = 200          # 40% di ~500 RPD su Flash-Lite (lascia 60% = ~300/giorno a David)
DEFAULT_PROGRAMMING_API_BUDGET = 50     # 10% del totale (= 25% dello studio) dedicato SOLO a Programmazione
DEFAULT_GENERAL_API_BUDGET = 148        # 30% del totale (= 75% dello studio) per argomenti vari (+2 REM/Briefing)
DEFAULT_CARDS_PER_SLICE = 7             # Adattato dinamicamente alla quota scelta (00:15–06:15)
GOOGLE_RESET_HOUR_LOCAL = 9             # Mezzanotte Pacific Time ≈ 09:00 ora italiana
HTTP_TIMEOUT = 15

MODEL_QUOTA_CATALOG = {
    "gemini-3.5-flash-lite": {
        "label": "Gemini 3.5 Flash-Lite",
        "role": "Chat, Voce, Trascrizioni & Studio Autonomo",
        "tier_type": "free",
        "tier_label": "Gratuita",
        "daily_limit": DEFAULT_BASE_DAILY_RPD,
        "note": "Modello principale gratuito: condiviso tra le tue chat/voce e lo studio notturno.",
    },
    "gemini-3.6-flash": {
        "label": "Gemini 3.6 Flash",
        "role": "Orchestratore Codice, Tutor VS Code & Tool Forge",
        "tier_type": "free",
        "tier_label": "Gratuita (20/giorno)",
        "daily_limit": 20,
        "note": "Riservato dal Router L0 al codice: finite le 20 passa gratis a Flash-Lite.",
    },
    "gemini-2.5-flash-preview-tts": {
        "label": "Gemini TTS Neurale",
        "role": "Voce Neurale Google",
        "tier_type": "free",
        "tier_label": "Gratuita (10/giorno)",
        "daily_limit": 10,
        "note": "Finite le 10 sintesi giornaliere passa automaticamente gratis alla voce macOS.",
    },
    "gemini-3.5-flash": {
        "label": "Gemini 3.5 Flash",
        "role": "Backup Codice / Fabbrica Tool",
        "tier_type": "free",
        "tier_label": "Gratuita (20/giorno)",
        "daily_limit": 20,
        "note": "Modello secondario gratuito usato come fallback nella creazione nuovi tool.",
    },
    "gemini-3.8-flash": {
        "label": "Gemini 3.8 Flash",
        "role": "Flash Avanzato (Extra / Billing)",
        "tier_type": "other",
        "tier_label": "Altra / Extra",
        "daily_limit": None,
        "note": "Modello avanzato (dipende da disponibilità Free Tier o piano Pay-as-you-go).",
    },
    "gemini-3.1-pro-preview": {
        "label": "Gemini 3.1 Pro",
        "role": "Modello Pro (Richiede Crediti / Billing)",
        "tier_type": "paid",
        "tier_label": "A Pagamento / Crediti",
        "daily_limit": 0,
        "note": "0 chiamate sul piano gratuito puro; si sblocca solo attivando crediti/billing API.",
    },
}

_LEDGER_LOCK = threading.Lock()


def _normalize_model_key(model_name):
    m = str(model_name or "").strip().lower()
    if m.startswith("models/"):
        m = m[7:]
    if m == "gemini-2.5-flash-tts":
        return "gemini-2.5-flash-preview-tts"
    return m or GEMINI_MODEL


def get_next_google_reset_info(now_ts=None):
    """Calcola l'orario del prossimo reset quota Google (09:00 ora italiana) e il conto alla rovescia."""
    now_ts = float(now_ts if now_ts is not None else time.time())
    lt = time.localtime(now_ts)
    today_reset = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, GOOGLE_RESET_HOUR_LOCAL, 0, 0, lt.tm_wday, lt.tm_yday, lt.tm_isdst))
    if now_ts < today_reset:
        next_ts = today_reset
        day_word = "Oggi"
    else:
        next_lt = time.localtime(now_ts + 86400)
        next_ts = time.mktime((next_lt.tm_year, next_lt.tm_mon, next_lt.tm_mday, GOOGLE_RESET_HOUR_LOCAL, 0, 0, next_lt.tm_wday, next_lt.tm_yday, next_lt.tm_isdst))
        day_word = "Domani"
    rem_sec = max(0, int(next_ts - now_ts))
    hrs, rem = divmod(rem_sec, 3600)
    mins = rem // 60
    return {
        "quota_day": _google_quota_day(),
        "reset_at_human": f"{day_word} alle {GOOGLE_RESET_HOUR_LOCAL:02d}:00",
        "reset_in_text": f"{hrs}h {mins:02d}m",
        "reset_in_seconds": rem_sec,
    }

# 16 macro-aree ordinate: più aumenta la quota %, più discipline si sbloccano automaticamente!
GENERAL_TOPIC_TIERS = [
    # Tier 1 (sempre attive: 5%-25%) -> 4 aree base (+ Programmazione)
    ("AI & Tecnologia", "innovazioni reali, robotica, domotica, informatica moderna e futuro"),
    ("Design & Arredamento", "stili d'interni, materiali, illuminazione, ergonomia, falegnameria e architettura"),
    ("Musica & Cultura", "sintetizzatori, colonne sonore, storia della musica, cinema e videogiochi"),
    ("Psicologia & Mente", "bias cognitivi, memoria, negoziazione, abitudini e creatività"),
    # Tier 2 (sbloccate da >= 30%) -> 8 aree
    ("Storia & Curiosità", "eventi sorprendenti, scoperte storiche, civiltà e aneddoti veri"),
    ("Sport & Tattica", "calcio, Fiorentina, tattiche moderne, preparazione atletica e grandi imprese sportive"),
    ("Economia & Lavoro", "imprenditoria, finanza spiegata semplice, marketing e gestione progetti"),
    ("Scienza & Natura", "fisica quotidiana, biologia curiosa, clima, geologia e spazio vario"),
    # Tier 3 (sbloccate da >= 60%) -> 12 aree
    ("Architettura & Ingegneria", "grandi opere, ponti, grattacieli, materiali innovativi e urbanistica"),
    ("Cucina & Enogastronomia", "chimica della cucina, vini, tradizioni gastronomiche italiane e dal mondo"),
    ("Geopolitica & Mondo", "geografia strategica, rotte commerciali, energia e scenari internazionali"),
    ("Sicurezza & Privacy", "crittografia spiegata semplice, privacy digitale, difese informatiche quotidiane"),
    # Tier 4 (sbloccate da >= 85% / 100% tutta la notte!) -> 16 aree complete
    ("Filosofia Pratica", "stoicismo, logica, etica moderna, pensiero critico applicato alla vita"),
    ("Cinema & Fotografia", "regia, illuminazione cinematografica, montaggio, obiettivi e storia del cinema"),
    ("Biografie & Inventori", "storie incredibili di inventori, artisti, scienziati e pionieri"),
    ("Astronomia & Universo", "pianeti, esopianeti, missioni spaziali, telescopi e fenomeni cosmici vari"),
]


def _google_quota_day():
    """Restituisce la data del 'giorno quota Google' che si azzera alle 09:00 ora italiana."""
    shifted = time.time() - (GOOGLE_RESET_HOUR_LOCAL * 3600)
    return time.strftime("%Y-%m-%d", time.localtime(shifted))


def _unlocked_general_areas(pct):
    p = max(5, min(100, int(pct)))
    if p >= 85:
        return GENERAL_TOPIC_TIERS[:16]
    if p >= 60:
        return GENERAL_TOPIC_TIERS[:12]
    if p >= 30:
        return GENERAL_TOPIC_TIERS[:8]
    return GENERAL_TOPIC_TIERS[:4]


def _compute_budgets_for_pct(pct, base_rpd=DEFAULT_BASE_DAILY_RPD):
    p = max(5, min(100, int(pct)))
    # Al 100% lasciamo comunque 8 chiamate di margine tecnico su 500 (= 492) così REM/Briefing non falliscono
    daily_budget = min(base_rpd - 8, max(8, int(round(base_rpd * (p / 100.0)))))
    # 25% dello studio (= 10% del totale quando quota=40%) dedicato a Programmazione (minimo 4 chiamate)
    prog_budget = max(4, int(round(daily_budget * 0.25)))
    gen_budget = max(2, daily_budget - prog_budget - 2)
    # 13 blocchi notturni (00:15–06:15): calcola quante schede fare per blocco
    est_cards = max(1, (daily_budget - 2) // 2)
    cards_per_slice = max(2, min(20, (est_cards + 12) // 13))
    return {
        "quota_pct": p,
        "daily_api_budget": daily_budget,
        "programming_api_budget": prog_budget,
        "general_api_budget": gen_budget,
        "cards_per_slice": cards_per_slice,
        "est_cards_per_night": est_cards,
        "areas_count": len(_unlocked_general_areas(p)) + 1,  # +1 Programmazione
    }

_RUN_LOCK = threading.Lock()


def _connect_study_db():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(STUDY_DB_PATH), timeout=15)
    try:
        os.chmod(STUDY_DB_PATH, 0o600)
    except OSError:
        pass
    conn.row_factory = sqlite3.Row
    try:
        if conn.execute("PRAGMA journal_mode").fetchone()[0].lower() != "wal":
            conn.execute("PRAGMA journal_mode=WAL")
    except sqlite3.Error:
        pass
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS study_notes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at INTEGER NOT NULL,
            topic TEXT NOT NULL,
            category TEXT NOT NULL,
            why_chosen TEXT NOT NULL,
            source_trigger TEXT NOT NULL DEFAULT 'autonomous',
            summary TEXT NOT NULL,
            key_points_json TEXT NOT NULL DEFAULT '[]',
            practical_takeaway TEXT NOT NULL DEFAULT '',
            follow_up_topic TEXT NOT NULL DEFAULT '',
            sources_json TEXT NOT NULL DEFAULT '[]',
            search_queries_json TEXT NOT NULL DEFAULT '[]',
            model_used TEXT NOT NULL DEFAULT ''
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS rem_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at INTEGER NOT NULL,
            conversations_scanned INTEGER NOT NULL DEFAULT 0,
            summary TEXT NOT NULL,
            insights_json TEXT NOT NULL DEFAULT '[]',
            cleanup_suggestions_json TEXT NOT NULL DEFAULT '[]',
            log_health_note TEXT NOT NULL DEFAULT ''
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS briefings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at INTEGER NOT NULL,
            date_str TEXT NOT NULL,
            headline TEXT NOT NULL,
            content_text TEXT NOT NULL,
            weather_summary TEXT NOT NULL DEFAULT '',
            boinc_summary TEXT NOT NULL DEFAULT '',
            study_highlight TEXT NOT NULL DEFAULT '',
            news_json TEXT NOT NULL DEFAULT '[]'
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS study_state (
            k TEXT PRIMARY KEY,
            v TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS api_call_ledger (
            quota_day TEXT NOT NULL,
            model TEXT NOT NULL,
            source TEXT NOT NULL,
            calls INTEGER NOT NULL DEFAULT 0,
            tokens_in INTEGER NOT NULL DEFAULT 0,
            tokens_out INTEGER NOT NULL DEFAULT 0,
            hit_429 INTEGER NOT NULL DEFAULT 0,
            last_at INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (quota_day, model, source)
        )
        """
    )
    defaults = {
        "enabled": "1",
        "quota_pct": str(DEFAULT_QUOTA_PCT),
        "default_quota_pct": str(DEFAULT_QUOTA_PCT),
        "tonight_override_day": "",
        "daily_api_budget": str(DEFAULT_DAILY_API_BUDGET),
        "programming_api_budget": str(DEFAULT_PROGRAMMING_API_BUDGET),
        "general_api_budget": str(DEFAULT_GENERAL_API_BUDGET),
        "cards_per_night": str(DEFAULT_CARDS_PER_SLICE),
        "daily_api_date": _google_quota_day(),
        "daily_api_used": "0",
        "programming_api_used": "0",
        "general_api_used": "0",
        "quota_paused_date": "",
        "running_now": "0",
        "last_run_at": "",
        "last_run_status": "Pronto (nessuna sessione ancora eseguita)",
        "last_error": "",
    }
    for k, v in defaults.items():
        conn.execute("INSERT OR IGNORE INTO study_state (k, v) VALUES (?, ?)", (k, v))
    conn.commit()
    return conn


def _get_state(conn):
    rows = conn.execute("SELECT k, v FROM study_state").fetchall()
    st = {r["k"]: r["v"] for r in rows}
    qday = _google_quota_day()
    if st.get("daily_api_date") != qday:
        # Reset quotidiano sincronizzato alle 09:00 ora italiana (mezzanotte California)
        updates = {
            "daily_api_date": qday,
            "daily_api_used": "0",
            "programming_api_used": "0",
            "general_api_used": "0",
            "quota_paused_date": "",
        }
        # Se David aveva attivato un override "Solo per stanotte", al reset delle 09:00 torna al default!
        if st.get("tonight_override_day") and st.get("tonight_override_day") != qday:
            def_pct = int(st.get("default_quota_pct") or DEFAULT_QUOTA_PCT)
            calc = _compute_budgets_for_pct(def_pct)
            updates.update(
                {
                    "quota_pct": str(calc["quota_pct"]),
                    "daily_api_budget": str(calc["daily_api_budget"]),
                    "programming_api_budget": str(calc["programming_api_budget"]),
                    "general_api_budget": str(calc["general_api_budget"]),
                    "cards_per_night": str(calc["cards_per_slice"]),
                    "tonight_override_day": "",
                }
            )
        for k, v in updates.items():
            conn.execute(
                "INSERT INTO study_state (k, v) VALUES (?, ?) ON CONFLICT(k) DO UPDATE SET v = excluded.v",
                (k, v),
            )
            st[k] = v
        conn.commit()
    return st


def _set_state(conn, **kwargs):
    for k, v in kwargs.items():
        conn.execute(
            "INSERT INTO study_state (k, v) VALUES (?, ?) ON CONFLICT(k) DO UPDATE SET v = excluded.v",
            (str(k), str(v)),
        )
    conn.commit()


def _check_api_budget(conn, cost=1):
    st = _get_state(conn)
    today = st.get("daily_api_date", "")
    if st.get("quota_paused_date") == today:
        return False, int(st.get("daily_api_used") or 0), int(st.get("daily_api_budget") or DEFAULT_DAILY_API_BUDGET)
    used = int(st.get("daily_api_used") or 0)
    budget = int(st.get("daily_api_budget") or DEFAULT_DAILY_API_BUDGET)
    return (used + cost <= budget), used, budget


def _consume_api_budget(conn, cost=1, track=""):
    st = _get_state(conn)
    used = int(st.get("daily_api_used") or 0)
    budget = int(st.get("daily_api_budget") or DEFAULT_DAILY_API_BUDGET)
    updates = {"daily_api_used": str(used + cost)}
    if track == "programming":
        p_used = int(st.get("programming_api_used") or 0)
        updates["programming_api_used"] = str(p_used + cost)
    elif track == "general":
        g_used = int(st.get("general_api_used") or 0)
        updates["general_api_used"] = str(g_used + cost)
    _set_state(conn, **updates)
    return True, used + cost, budget


def record_api_call(model, source="chat", calls=1, tokens_in=0, tokens_out=0, hit_429=False):
    """Registra in SQLite (persistente, condiviso tra chat/voce/studio/tool forge) ogni chiamata API
    agganciata al giorno quota Google (reset alle 09:00 ora italiana)."""
    m_key = _normalize_model_key(model)
    src = str(source or "chat").strip().lower()[:40] or "chat"
    qday = _google_quota_day()
    now_ts = int(time.time())
    c_inc = max(0, int(calls or 0))
    tin = max(0, int(tokens_in or 0))
    tout = max(0, int(tokens_out or 0))
    f429 = 1 if hit_429 else 0
    try:
        with _LEDGER_LOCK:
            with _connect_study_db() as conn:
                conn.execute(
                    """
                    INSERT INTO api_call_ledger (quota_day, model, source, calls, tokens_in, tokens_out, hit_429, last_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(quota_day, model, source) DO UPDATE SET
                        calls = calls + excluded.calls,
                        tokens_in = tokens_in + excluded.tokens_in,
                        tokens_out = tokens_out + excluded.tokens_out,
                        hit_429 = MAX(hit_429, excluded.hit_429),
                        last_at = MAX(last_at, excluded.last_at)
                    """,
                    (qday, m_key, src, c_inc, tin, tout, f429, now_ts),
                )
                conn.commit()
        return True
    except Exception:
        return False


def get_model_calls_today(model):
    """Restituisce il numero persistente di chiamate effettuate oggi (giorno quota Google) su un modello."""
    m_key = _normalize_model_key(model)
    qday = _google_quota_day()
    try:
        with _connect_study_db() as conn:
            row = conn.execute(
                "SELECT COALESCE(SUM(calls), 0) AS total FROM api_call_ledger WHERE quota_day = ? AND model = ?",
                (qday, m_key),
            ).fetchone()
            return int(row["total"] or 0) if row else 0
    except Exception:
        return 0


def get_api_quota_overview():
    """Restituisce il quadro completo live delle chiamate usate e rimanenti oggi:
    sia i modelli gratuiti (Flash-Lite, 3.6 Flash, TTS, 3.5 Flash) sia altri modelli/a pagamento."""
    qday = _google_quota_day()
    reset_info = get_next_google_reset_info()
    by_model = {}
    last_call_ts = 0

    with _connect_study_db() as conn:
        st = _get_state(conn)
        rows = conn.execute(
            "SELECT model, source, calls, tokens_in, tokens_out, hit_429, last_at "
            "FROM api_call_ledger WHERE quota_day = ?",
            (qday,),
        ).fetchall()
        for r in rows:
            m = _normalize_model_key(r["model"])
            entry = by_model.setdefault(
                m,
                {
                    "used_total": 0,
                    "used_chat": 0,
                    "used_voice_stt": 0,
                    "used_pdf": 0,
                    "used_tts": 0,
                    "used_tool_forge": 0,
                    "used_study": 0,
                    "tokens_in": 0,
                    "tokens_out": 0,
                    "hit_429": False,
                    "last_at": 0,
                    "sources": {},
                },
            )
            c = int(r["calls"] or 0)
            src = str(r["source"] or "chat")
            entry["used_total"] += c
            entry["tokens_in"] += int(r["tokens_in"] or 0)
            entry["tokens_out"] += int(r["tokens_out"] or 0)
            entry["hit_429"] = entry["hit_429"] or bool(r["hit_429"])
            entry["last_at"] = max(entry["last_at"], int(r["last_at"] or 0))
            last_call_ts = max(last_call_ts, int(r["last_at"] or 0))
            entry["sources"][src] = entry["sources"].get(src, 0) + c
            if src.startswith("study"):
                entry["used_study"] += c
            elif src == "voice_stt":
                entry["used_voice_stt"] += c
                entry["used_chat"] += c
            elif src == "pdf":
                entry["used_pdf"] += c
                entry["used_chat"] += c
            elif src == "tts":
                entry["used_tts"] += c
            elif src == "tool_forge":
                entry["used_tool_forge"] += c
                entry["used_chat"] += c
            else:
                entry["used_chat"] += c

    # Allinea lo studio autonomo sul modello Lite con i contatori storici di study_state se ledger era vuoto
    study_state_used = int(st.get("daily_api_used") or 0)
    study_state_limit = int(st.get("daily_api_budget") or DEFAULT_DAILY_API_BUDGET)
    study_paused_429 = (st.get("quota_paused_date") == qday)

    lite_key = _normalize_model_key(GEMINI_MODEL)
    lite_raw = by_model.get(lite_key, {})
    lite_study_used = max(int(lite_raw.get("used_study", 0)), study_state_used)
    lite_chat_used = int(lite_raw.get("used_chat", 0))
    lite_total_used = lite_study_used + lite_chat_used
    lite_limit = int(os.environ.get("JARVIS_LITE_RPD", str(DEFAULT_BASE_DAILY_RPD)))
    lite_hit_429 = bool(lite_raw.get("hit_429")) or study_paused_429
    lite_remaining = 0 if lite_hit_429 else max(0, lite_limit - lite_total_used)

    def _build_card(model_key, override_used=None, override_hit_429=None):
        meta = MODEL_QUOTA_CATALOG.get(model_key) or {
            "label": model_key,
            "role": "Altro modello / Provider esterno",
            "tier_type": "other",
            "tier_label": "Altra / Extra",
            "daily_limit": None,
            "note": "Modello extra tracciato automaticamente dal contatore live.",
        }
        raw = by_model.get(model_key, {})
        used = int(override_used if override_used is not None else raw.get("used_total", 0))
        lim = meta.get("daily_limit")
        hit429 = bool(override_hit_429 if override_hit_429 is not None else raw.get("hit_429", False))
        if lim is None:
            rem = None
            pct = 0
        elif lim == 0:
            rem = 0
            pct = 100 if (used > 0 or hit429) else 0
        else:
            rem = 0 if hit429 else max(0, lim - used)
            pct = 100 if hit429 else min(100, int(round((used / max(1, lim)) * 100)))
        if hit429:
            status = "exhausted"
            status_label = "Esaurita (429) fino alle 09:00"
        elif lim == 0:
            status = "locked_paid"
            status_label = "Richiede crediti/billing (0 gratis)"
        elif lim is not None and rem == 0:
            status = "exhausted"
            status_label = "Esaurita fino alle 09:00"
        elif lim is not None and pct >= 80:
            status = "warning"
            status_label = f"Quasi piena ({rem} rimaste)"
        else:
            status = "ok"
            status_label = (f"{rem} rimaste" if rem is not None else "Attivo (a consumo)")
        return {
            "model": model_key,
            "label": meta["label"],
            "role": meta["role"],
            "tier_type": meta["tier_type"],
            "tier_label": meta["tier_label"],
            "note": meta["note"],
            "used": used,
            "limit": lim,
            "remaining": rem,
            "pct_used": pct,
            "hit_429": hit429,
            "status": status,
            "status_label": status_label,
            "tokens_in": int(raw.get("tokens_in", 0)),
            "tokens_out": int(raw.get("tokens_out", 0)),
            "tokens_total": int(raw.get("tokens_in", 0)) + int(raw.get("tokens_out", 0)),
            "used_chat": int(raw.get("used_chat", 0)),
            "used_voice_stt": int(raw.get("used_voice_stt", 0)),
            "used_pdf": int(raw.get("used_pdf", 0)),
            "used_tool_forge": int(raw.get("used_tool_forge", 0)),
            "used_study": int(raw.get("used_study", 0)),
            "last_at_human": time.strftime("%H:%M:%S", time.localtime(raw["last_at"])) if raw.get("last_at") else "—",
        }

    lite_card = _build_card(lite_key, override_used=lite_total_used, override_hit_429=lite_hit_429)
    lite_card["limit"] = lite_limit
    lite_card["remaining"] = lite_remaining
    lite_card["pct_used"] = 100 if lite_hit_429 else min(100, int(round((lite_total_used / max(1, lite_limit)) * 100)))
    lite_card["used_chat"] = lite_chat_used
    lite_card["used_study"] = lite_study_used
    lite_card["study_limit"] = study_state_limit
    lite_card["study_remaining"] = 0 if lite_hit_429 else max(0, study_state_limit - lite_study_used)
    lite_card["chat_pct_of_limit"] = min(100, round((lite_chat_used / max(1, lite_limit)) * 100, 1))
    lite_card["study_pct_of_limit"] = min(100 - lite_card["chat_pct_of_limit"], round((lite_study_used / max(1, lite_limit)) * 100, 1))

    smart_card = _build_card("gemini-3.6-flash")
    tts_card = _build_card("gemini-2.5-flash-preview-tts")

    primary_keys = {lite_key, "gemini-3.6-flash", "gemini-2.5-flash-preview-tts"}
    other_keys = ["gemini-3.5-flash", "gemini-3.8-flash", "gemini-3.1-pro-preview"]
    for extra_k in sorted(by_model.keys()):
        if extra_k not in primary_keys and extra_k not in other_keys:
            other_keys.append(extra_k)
    other_cards = [_build_card(k) for k in other_keys]

    all_cards = [lite_card, smart_card, tts_card] + other_cards
    total_calls_today = sum(c["used"] for c in all_cards)
    total_tokens_today = sum(c["tokens_total"] for c in all_cards)
    total_free_remaining = (lite_card["remaining"] or 0) + (smart_card["remaining"] or 0) + (tts_card["remaining"] or 0)

    return {
        "quota_day": qday,
        "reset_at_human": reset_info["reset_at_human"],
        "reset_in_text": reset_info["reset_in_text"],
        "last_call_human": time.strftime("%H:%M:%S", time.localtime(last_call_ts)) if last_call_ts else "Nessuna oggi",
        "total_calls_today": total_calls_today,
        "total_chat_calls_today": lite_chat_used + smart_card["used"] + tts_card["used"] + sum(c["used"] for c in other_cards),
        "total_study_calls_today": lite_study_used,
        "total_tokens_today": total_tokens_today,
        "total_free_remaining": total_free_remaining,
        "primary": {
            "flash_lite": lite_card,
            "flash_smart": smart_card,
            "tts": tts_card,
        },
        "other_models": other_cards,
    }


def _load_gemini_key():
    key = os.environ.get("JARVIS_GEMINI_API_KEY", "").strip()
    if key:
        return key
    if KEY_FILE.is_file():
        try:
            if os.name == "nt" or (KEY_FILE.stat().st_mode & 0o077) == 0:
                return KEY_FILE.read_text(encoding="utf-8").strip()
        except OSError:
            pass
    return ""


def _extract_json_block(text):
    raw = (text or "").strip()
    if not raw:
        return None
    # Strip markdown code fences if present
    fenced = re.search(r"```(?:json)?\s*(\{.*\}|\[.*\])\s*```", raw, re.DOTALL)
    if fenced:
        raw = fenced.group(1).strip()
    else:
        first = raw.find("{")
        last = raw.rfind("}")
        if first != -1 and last > first:
            raw = raw[first : last + 1]
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, list) and parsed and isinstance(parsed[0], dict):
            return parsed[0]
        return parsed
    except json.JSONDecodeError:
        return None


def _call_gemini(prompt_text, system_text="", max_tokens=2048, temperature=0.45, json_mode=True, track=""):
    api_key = _load_gemini_key()
    if not api_key:
        raise RuntimeError("Chiave API Gemini non trovata in gemini.key.")

    with _connect_study_db() as conn:
        ok_budget, used, budget = _check_api_budget(conn, cost=1)
        if not ok_budget:
            raise RuntimeError(f"Budget giornaliero studio raggiunto ({used}/{budget} chiamate API oggi).")

    gen_cfg = {
        "temperature": temperature,
        "maxOutputTokens": max_tokens,
    }
    if json_mode:
        gen_cfg["responseMimeType"] = "application/json"

    payload = {
        "contents": [{"role": "user", "parts": [{"text": prompt_text}]}],
        "generationConfig": gen_cfg,
    }
    if system_text:
        payload["systemInstruction"] = {"parts": [{"text": system_text}]}

    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    tried = []
    last_err = None
    for model in dict.fromkeys(FALLBACK_MODELS):
        if not model:
            continue
        tried.append(model)
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        for attempt in range(3):
            req = urllib.request.Request(
                url,
                data=body,
                method="POST",
                headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
            )
            try:
                with urllib.request.urlopen(req, timeout=90) as resp:
                    data = json.loads(resp.read(2 * 1024 * 1024).decode("utf-8", errors="replace"))
                parts = (
                    ((data.get("candidates") or [{}])[0].get("content") or {}).get("parts") or []
                )
                text = "\n".join(p.get("text", "") for p in parts if isinstance(p, dict) and p.get("text")).strip()
                if text:
                    um = data.get("usageMetadata") or {}
                    study_src = (
                        "study_dev" if track == "programming"
                        else ("study_var" if track == "general" else "study_other")
                    )
                    with _connect_study_db() as conn:
                        _consume_api_budget(conn, cost=1, track=track)
                    record_api_call(
                        model,
                        source=study_src,
                        calls=1,
                        tokens_in=int(um.get("promptTokenCount") or 0),
                        tokens_out=int(um.get("candidatesTokenCount") or 0),
                    )
                    return text, model
            except urllib.error.HTTPError as exc:
                err_body = exc.read().decode("utf-8", errors="ignore")[:300]
                last_err = f"HTTP {exc.code} ({model}): {err_body}"
                err_low = err_body.lower()
                if exc.code == 429 and ("perday" in err_low or "per_day" in err_low or "daily" in err_low):
                    with _connect_study_db() as conn:
                        _set_state(conn, quota_paused_date=_google_quota_day())
                    record_api_call(model, source="study_other", calls=0, hit_429=True)
                    raise RuntimeError("Quota giornaliera Google raggiunta: studio messo in pausa automatica fino al reset delle 09:00.") from exc
                if exc.code in (429, 500, 503) and attempt < 2:
                    time.sleep(4 * (attempt + 1))
                    continue
                if exc.code in (400, 404, 429, 500, 503):
                    break
                raise RuntimeError(last_err) from exc
            except Exception as exc:
                last_err = f"{type(exc).__name__} ({model}): {exc}"
                if attempt < 2:
                    time.sleep(3)
                    continue
                break
    raise RuntimeError(f"Impossibile ottenere risposta da Gemini (provati: {', '.join(tried)}): {last_err}")


def _read_jarvis_context():
    """Legge in SOLA LETTURA conversazioni recenti, memorie e PDF dal DB principale di J.A.R.V.I.S."""
    ctx = {
        "recent_messages": [],
        "memories": [],
        "pdf_titles": [],
        "boinc_summary": "",
        "active_boinc_topics": [],
    }
    if MAIN_DB_PATH.exists():
        try:
            conn = sqlite3.connect(f"file:{MAIN_DB_PATH}?mode=ro", uri=True, timeout=6)
            conn.row_factory = sqlite3.Row
            row = conn.execute("SELECT data FROM state WHERE id = 1").fetchone()
            conn.close()
            if row and row["data"]:
                root = json.loads(row["data"])
                # Memories across profiles
                mems_root = root.get("memories") or {}
                if isinstance(mems_root, dict):
                    for prof, pdata in mems_root.items():
                        if not isinstance(pdata, dict):
                            continue
                        items = pdata.get("items") if isinstance(pdata.get("items"), dict) else pdata
                        for k, v in items.items():
                            if k in ("personality", "coreInstructions"):
                                continue
                            if isinstance(v, dict) and v.get("text"):
                                ctx["memories"].append(str(v["text"])[:220])
                # Recent messages across sessions
                all_msgs = []
                sess_root = root.get("sessions") or {}
                if isinstance(sess_root, dict):
                    for prof, prof_sess in sess_root.items():
                        if not isinstance(prof_sess, dict):
                            continue
                        for sid, msgs in prof_sess.items():
                            if not isinstance(msgs, dict):
                                continue
                            for m in msgs.values():
                                if not isinstance(m, dict) or not m.get("text"):
                                    continue
                                ts = int(m.get("timestamp") or 0)
                                role = "David" if m.get("role") == "user" else "Jarvis"
                                txt = re.sub(r"\s+", " ", str(m["text"])).strip()
                                if txt:
                                    all_msgs.append((ts, f"{role}: {txt[:260]}"))
                all_msgs.sort(key=lambda item: item[0])
                ctx["recent_messages"] = [m[1] for m in all_msgs[-24:]]
        except Exception:
            pass

    pdf_idx = DATA_DIR / "pdf_library.json"
    if pdf_idx.exists():
        try:
            pdfs = json.loads(pdf_idx.read_text(encoding="utf-8", errors="ignore"))
            if isinstance(pdfs, list):
                ctx["pdf_titles"] = [str(p.get("filename") or "") for p in pdfs[:10] if isinstance(p, dict)]
        except Exception:
            pass

    try:
        sys.path.insert(0, str(ROOT))
        import science_monitor

        sci = science_monitor.get_science_status()
        if sci.get("installed"):
            summary = sci.get("summary") or {}
            tasks = sci.get("tasks") or []
            active_studies = []
            for t in tasks[:4]:
                st = t.get("study") or {}
                if st.get("study_title"):
                    active_studies.append(f"{t.get('project_name')} — {st.get('study_title')} ({t.get('progress_pct')}%)")
            ctx["active_boinc_topics"] = active_studies
            ctx["boinc_summary"] = (
                f"Stato: {sci.get('overall_label')}. Completati: {summary.get('jobs_succeeded', 0)}, "
                f"in coda: {summary.get('queued_count', 0)}, crediti: {summary.get('total_credits', 0)}. "
                f"Progetti attivi: {', '.join(active_studies[:3]) or 'nessuno'}."
            )
    except Exception:
        pass

    return ctx


def _fetch_wikipedia(query, lang="it", max_pages=2):
    q = (query or "").strip()[:180]
    if not q:
        return []
    url = (
        f"https://{lang}.wikipedia.org/w/api.php?"
        + urllib.parse.urlencode(
            {
                "action": "query",
                "generator": "search",
                "gsrsearch": q,
                "gsrlimit": max_pages,
                "prop": "extracts|info",
                "inprop": "url",
                "explaintext": 1,
                "exchars": 2400,
                "exlimit": max_pages,
                "format": "json",
                "formatversion": 2,
            }
        )
    )
    try:
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as resp:
            data = json.loads(resp.read(512 * 1024).decode("utf-8", errors="replace"))
        pages = sorted((data.get("query") or {}).get("pages") or [], key=lambda p: p.get("index", 99))
        out = []
        for p in pages:
            extract = (p.get("extract") or "").strip()
            if len(extract) < 80:
                continue
            out.append(
                {
                    "title": p.get("title") or q,
                    "url": p.get("fullurl") or f"https://{lang}.wikipedia.org/wiki/{urllib.parse.quote(str(p.get('title') or q))}",
                    "domain": f"{lang}.wikipedia.org",
                    "excerpt": extract[:2200],
                }
            )
        return out
    except Exception:
        return []


def _fetch_google_news(query, max_items=4):
    q = (query or "").strip()[:160]
    if not q:
        return []
    url = "https://news.google.com/rss/search?" + urllib.parse.urlencode(
        {"q": q, "hl": "it", "gl": "IT", "ceid": "IT:it"}
    )
    try:
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as resp:
            xml_bytes = resp.read(512 * 1024)
        root = ET.fromstring(xml_bytes)
        out = []
        for item in root.findall("./channel/item")[:max_items]:
            title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            pub = (item.findtext("pubDate") or "").strip()
            src_el = item.find("source")
            src = (src_el.text if src_el is not None and src_el.text else "Google News").strip()
            if title:
                out.append(
                    {
                        "title": title[:220],
                        "url": link or "https://news.google.com/",
                        "domain": src[:60],
                        "excerpt": f"[{pub}] {title}",
                    }
                )
        return out
    except Exception:
        return []


def _fetch_arxiv(query, max_items=2):
    q = (query or "").strip()[:140]
    if not q:
        return []
    url = "https://export.arxiv.org/api/query?" + urllib.parse.urlencode(
        {"search_query": f"all:{q}", "start": 0, "max_results": max_items}
    )
    try:
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as resp:
            xml_bytes = resp.read(512 * 1024)
        ns = {"a": "http://www.w3.org/2005/Atom"}
        root = ET.fromstring(xml_bytes)
        out = []
        for entry in root.findall("a:entry", ns)[:max_items]:
            title = re.sub(r"\s+", " ", (entry.findtext("a:title", default="", namespaces=ns) or "")).strip()
            summary = re.sub(r"\s+", " ", (entry.findtext("a:summary", default="", namespaces=ns) or "")).strip()
            link = (entry.findtext("a:id", default="", namespaces=ns) or "").strip()
            if title and summary:
                out.append(
                    {
                        "title": f"arXiv: {title[:180]}",
                        "url": link or "https://arxiv.org/",
                        "domain": "arxiv.org",
                        "excerpt": summary[:1200],
                    }
                )
        return out
    except Exception:
        return []


def _fetch_hackernews(query, max_items=4):
    """Notizie e articoli tecnici aggiornati dal mondo della programmazione (Hacker News Algolia API)."""
    q = (query or "").strip()[:140]
    if not q:
        return []
    url = "https://hn.algolia.com/api/v1/search?" + urllib.parse.urlencode(
        {"query": q, "tags": "story", "hitsPerPage": max_items}
    )
    try:
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as resp:
            data = json.loads(resp.read(512 * 1024).decode("utf-8", errors="replace"))
        out = []
        for hit in (data.get("hits") or [])[:max_items]:
            title = (hit.get("title") or "").strip()
            link = (hit.get("url") or f"https://news.ycombinator.com/item?id={hit.get('objectID', '')}").strip()
            created = str(hit.get("created_at") or "")[:10]
            pts = hit.get("points") or 0
            story_txt = re.sub(r"<[^>]+>", " ", str(hit.get("story_text") or "")).strip()[:600]
            if title:
                out.append(
                    {
                        "title": title[:200],
                        "url": link,
                        "domain": "Hacker News",
                        "excerpt": f"[{created} • {pts} punti] {title}. {story_txt}".strip(),
                    }
                )
        return out
    except Exception:
        return []


def _gather_web_sources(queries, include_arxiv=False, include_hn=False):
    collected = []
    seen_urls = set()
    for q in (queries or [])[:3]:
        for src in _fetch_wikipedia(q, lang="it", max_pages=2):
            if src["url"] not in seen_urls:
                seen_urls.add(src["url"])
                collected.append(src)
        if len(collected) < 2:
            for src in _fetch_wikipedia(q, lang="en", max_pages=1):
                if src["url"] not in seen_urls:
                    seen_urls.add(src["url"])
                    collected.append(src)
    if queries:
        if include_hn:
            for src in _fetch_hackernews(queries[-1], max_items=4):
                if src["url"] not in seen_urls:
                    seen_urls.add(src["url"])
                    collected.append(src)
        for src in _fetch_google_news(queries[0], max_items=3):
            if src["url"] not in seen_urls:
                seen_urls.add(src["url"])
                collected.append(src)
        if include_arxiv:
            for src in _fetch_arxiv(queries[-1], max_items=2):
                if src["url"] not in seen_urls:
                    seen_urls.add(src["url"])
                    collected.append(src)
    return collected[:8]


_DUP_STOP = {
    "come", "cosa", "sono", "della", "delle", "degli", "dello", "dalla", "dalle", "nella",
    "nelle", "negli", "nel", "sul", "sulla", "sulle", "sui", "per", "con", "tra", "fra",
    "una", "uno", "gli", "che", "chi", "piu", "più", "dal", "dai", "dei", "alla", "alle",
    "agli", "nel", "nei", "sua", "suo", "loro", "oggi", "guida", "storia", "analisi",
    "introduzione", "funzionano", "funziona", "mondo", "sistema", "sistemi", "progetto",
    "studio", "pratica", "pratico", "moderno", "moderna", "nuovo", "nuova", "nuove", "nuovi",
}


def _topic_tokens(text):
    norm = re.sub(r"[^a-z0-9àèéìòù]+", " ", (text or "").lower()).strip()
    return {w for w in norm.split() if len(w) >= 4 and w not in _DUP_STOP}


def _find_duplicate_topic(candidate, all_past_topics):
    """Anti-duplicati forte su TUTTO lo storico SQLite: verifica match esatto, token overlap e SequenceMatcher."""
    cand_norm = re.sub(r"\s+", " ", re.sub(r"[^a-z0-9àèéìòù]+", " ", (candidate or "").lower())).strip()
    if not cand_norm:
        return None
    cand_toks = _topic_tokens(candidate)
    for past in all_past_topics:
        past_norm = re.sub(r"\s+", " ", re.sub(r"[^a-z0-9àèéìòù]+", " ", (past or "").lower())).strip()
        if not past_norm:
            continue
        if cand_norm == past_norm or cand_norm in past_norm or past_norm in cand_norm:
            return past
        ratio = difflib.SequenceMatcher(None, cand_norm, past_norm).ratio()
        if ratio >= 0.62:
            return past
        past_toks = _topic_tokens(past)
        if cand_toks and past_toks:
            inter = len(cand_toks & past_toks)
            min_len = min(len(cand_toks), len(past_toks))
            if inter >= 2 and (inter / max(1, min_len)) >= 0.58:
                return past
    return None


def _pick_auto_track(conn):
    """Mantiene il rapporto esatto: 25% dello studio Programmazione (10% del totale al 40%) / 75% Varietà."""
    st = _get_state(conn)
    p_used = int(st.get("programming_api_used") or 0)
    p_lim = max(1, int(st.get("programming_api_budget") or DEFAULT_PROGRAMMING_API_BUDGET))
    g_used = int(st.get("general_api_used") or 0)
    g_lim = max(1, int(st.get("general_api_budget") or DEFAULT_GENERAL_API_BUDGET))
    if p_used >= p_lim and g_used < g_lim:
        return "general"
    if g_used >= g_lim and p_used < p_lim:
        return "programming"
    return "programming" if (p_used / p_lim) <= (g_used / g_lim) else "general"


def run_single_study(custom_topic="", trigger_override="", track="auto"):
    """Esegue 1 sessione completa di studio autonomo: scelta tema (con anti-duplicati totale) -> ricerca web -> scheda SQLite."""
    with _RUN_LOCK:
        with _connect_study_db() as conn:
            st_now = _get_state(conn)
            if st_now.get("quota_paused_date") == st_now.get("daily_api_date"):
                return {"ok": False, "error": "Studio in pausa fino al reset quota giornaliera Google (09:00)."}
            chosen_track = track if track in ("programming", "general") else _pick_auto_track(conn)
            current_pct = int(st_now.get("quota_pct") or DEFAULT_QUOTA_PCT)
            _set_state(conn, running_now="1", last_error="")
        try:
            ctx = _read_jarvis_context()
            with _connect_study_db() as conn:
                # Carica TUTTI i titoli mai studiati per anti-duplicati totale su tutto lo storico!
                all_rows = conn.execute(
                    "SELECT topic, category, follow_up_topic FROM study_notes ORDER BY id DESC"
                ).fetchall()
            all_past_topics = [r["topic"] for r in all_rows]
            past_topics_prompt = all_past_topics[:150]
            recent_categories = [r["category"] for r in all_rows[:6]]
            boinc_recent = any(
                re.search(r"boinc|cancro|tumo|biomarcator|pulsar|einstein@home|primegrid|world community", f"{r['topic']} {r['category']}", re.I)
                for r in all_rows[:18]
            )
            pending_followups = [r["follow_up_topic"] for r in all_rows[:15] if r["follow_up_topic"]][:5]

            custom_clean = (custom_topic or "").strip()
            if custom_clean:
                is_dev_manual = bool(re.search(r"laravel|react|sql|mysql|python|javascript|typescript|php|css|html|api|git|docker|codice|programm", custom_clean, re.I))
                chosen_track = "programming" if is_dev_manual else chosen_track
                plan = {
                    "topic": custom_clean,
                    "category": "Programmazione" if is_dev_manual else "Approfondimento Richiesto",
                    "why_chosen": f"Richiesto direttamente da David ({custom_clean}).",
                    "source_trigger": trigger_override or "manual",
                    "queries": [custom_clean],
                    "use_arxiv": bool(re.search(r"ai|ml|cancer|tumore|pulsar|fisica|quantum|algoritm|biomarcator", custom_clean, re.I)),
                    "use_hn": is_dev_manual,
                }
            else:
                unlocked_areas = _unlocked_general_areas(current_pct)
                unlocked_names = [a[0] for a in unlocked_areas]
                variety_pool = [f"{name} ({desc})" for name, desc in unlocked_areas]
                dup_rejection_note = ""
                plan = None

                for pick_try in range(2):
                    if chosen_track == "programming":
                        today_year = time.strftime("%Y")
                        dev_prompt = (
                            "Sei il modulo di studio PROGRAMMAZIONE & MONDO DEV LIVE di J.A.R.V.I.S. per David.\n"
                            f"Siamo nel {today_year}. Questo blocco è dedicato ESCLUSIVAMENTE alla programmazione!\n"
                            "Alterna tra due filoni super utili:\n"
                            "  1. APPROFONDIMENTO PRATICO di ciò che David studia e usa con te (Laravel, React, MySQL/SQL, phpMyAdmin, "
                            "Python, JavaScript/TypeScript, API REST, sicurezza web, Git, Docker, performance, testing, pattern puliti).\n"
                            f"  2. AGGIORNAMENTO SUL MONDO DELLA PROGRAMMAZIONE OGGI ({today_year}): nuove versioni e novità di framework "
                            "(Laravel, React, Next.js, Node, Python), come sta cambiando il mestiere del programmatore con AI/agenti, "
                            "nuovi tool dev, trend di architettura software e best practice attuali.\n\n"
                            f"{dup_rejection_note}"
                            f"ULTIME CONVERSAZIONI TRA DAVID E JARVIS:\n{chr(10).join(ctx['recent_messages'][-12:]) or '(nessuna recente)'}\n\n"
                            f"ARGOMENTI GIÀ STUDIATI — DIVIETO ASSOLUTO DI RIPETERE O SOVRAPPORSI ({len(all_past_topics)} totali, ultimi {len(past_topics_prompt)}):\n"
                            f"{chr(10).join('- ' + t for t in past_topics_prompt) or '(nessuno ancora)'}\n\n"
                            "Scegli UN SOLO tema concreto, moderno e COMPLETAMENTE NUOVO (zero doppioni!).\n"
                            "Rispondi SOLO con un JSON valido:\n"
                            "{\n"
                            '  "topic": "Titolo chiaro e concreto in italiano (max 85 caratteri)",\n'
                            '  "category": "Programmazione",\n'
                            '  "why_chosen": "Spiegazione breve in italiano (1 frase: approfondimento su ciò che studiamo o aggiornamento dev attuale)",\n'
                            '  "source_trigger": "programming",\n'
                            '  "queries": ["query tecnica in italiano o inglese per Wikipedia/News", "query breve in inglese per Hacker News (es. Laravel 12 OR React compiler)"],\n'
                            '  "use_arxiv": false,\n'
                            '  "use_hn": true\n'
                            "}"
                        )
                        raw_plan, _ = _call_gemini(
                            dev_prompt,
                            system_text="Rispondi esclusivamente con un singolo oggetto JSON valido, senza testo extra.",
                            max_tokens=1536,
                            temperature=0.9 if pick_try == 0 else 1.0,
                            track="programming",
                        )
                        cand = _extract_json_block(raw_plan)
                        if isinstance(cand, dict) and cand.get("topic"):
                            cand["category"] = "Programmazione"
                            cand["source_trigger"] = "programming"
                            cand["use_hn"] = True
                    else:
                        boinc_rule = (
                            "DIVIETO TEMPORANEO BOINC: hai già trattato BOINC/cancro/pulsar di recente! "
                            "NON scegliere assolutamente temi legati a cancro, tumori, pulsar, Einstein@Home o BOINC."
                            if boinc_recent
                            else "Puoi pescare da BOINC solo rarissimamente (max 1 volta ogni 18 studi), evitando sempre di fissarti su cancro o pulsar."
                        )
                        picker_prompt = (
                            f"Sei il modulo di auto-apprendimento VARIETÀ & CULTURA di J.A.R.V.I.S. (quota attiva: {current_pct}%, "
                            f"{len(unlocked_areas)} macro-aree sbloccate!).\n"
                            "Scegli TU IN AUTONOMIA 1 argomento fresco, stimolante, vario e MAI TRATTATO PRIMA (la programmazione ha già il suo canale dedicato, qui spazia su tutto il resto!).\n\n"
                            "REGOLE TASSATIVE DI VARIETÀ E ANTI-DUPLICATI:\n"
                            f"{dup_rejection_note}"
                            f"- {boinc_rule}\n"
                            f"- NON ripetere nessuna di queste ultime categorie usate: {', '.join(recent_categories) or '(nessuna)'}.\n"
                            f"- Scegli da UNA delle {len(unlocked_areas)} aree sbloccate:\n  • " + "\n  • ".join(variety_pool) + "\n\n"
                            f"ULTIME CONVERSAZIONI TRA DAVID E JARVIS:\n{chr(10).join(ctx['recent_messages'][-10:]) or '(nessuna recente)'}\n\n"
                            f"MEMORIE SALVATE SU DAVID:\n{chr(10).join(ctx['memories'][:15]) or '(nessuna)'}\n\n"
                            f"ARGOMENTI GIÀ STUDIATI — DIVIETO ASSOLUTO DI RIPETERE O SIMILI ({len(all_past_topics)} totali, ultimi {len(past_topics_prompt)}):\n"
                            f"{chr(10).join('- ' + t for t in past_topics_prompt) or '(nessuno ancora)'}\n\n"
                            f"SPUNTI DI CONTINUAZIONE (solo se variano categoria e non duplicano):\n{chr(10).join(pending_followups) or '(nessuno)'}\n\n"
                            "Rispondi SOLO con un JSON valido:\n"
                            "{\n"
                            '  "topic": "Titolo chiaro e accattivante in italiano (max 85 caratteri)",\n'
                            f'  "category": "Una esattamente tra: {", ".join(unlocked_names)}",\n'
                            '  "why_chosen": "Spiegazione breve e onesta in italiano (1 frase) del perché hai scelto questo tema da solo",\n'
                            '  "source_trigger": "Una tra: conversation, memory, curiosity_chain, boinc",\n'
                            '  "queries": ["query Wikipedia in italiano precisa", "seconda query correlata"],\n'
                            '  "use_arxiv": false,\n'
                            '  "use_hn": false\n'
                            "}"
                        )
                        raw_plan, _ = _call_gemini(
                            picker_prompt,
                            system_text="Rispondi esclusivamente con un singolo oggetto JSON valido, senza testo extra.",
                            max_tokens=1536,
                            temperature=0.92 if pick_try == 0 else 1.0,
                            track="general",
                        )
                        cand = _extract_json_block(raw_plan)

                    if not isinstance(cand, dict) or not cand.get("topic"):
                        continue
                    dup_match = _find_duplicate_topic(cand["topic"], all_past_topics)
                    if dup_match and pick_try == 0:
                        dup_rejection_note = (
                            f"ATTENZIONE: il tema '{cand['topic']}' è stato SCARTATO dall'anti-duplicati perché troppo simile "
                            f"a una scheda già studiata ('{dup_match}'). Scegli un argomento COMPLETAMENTE diverso e distante!\n\n"
                        )
                        continue
                    if dup_match:
                        raise RuntimeError(f"Tema scartato dall'anti-duplicati (troppo simile a '{dup_match}').")
                    plan = cand
                    break

                if not isinstance(plan, dict) or not plan.get("topic"):
                    raise RuntimeError("Impossibile selezionare un nuovo tema non duplicato in questo tentativo.")

            queries = plan.get("queries") if isinstance(plan.get("queries"), list) else [plan["topic"]]
            queries = [str(q).strip() for q in queries if str(q).strip()][:3] or [plan["topic"]]
            sources = _gather_web_sources(
                queries,
                include_arxiv=bool(plan.get("use_arxiv")),
                include_hn=bool(plan.get("use_hn") or chosen_track == "programming"),
            )

            sources_block = "\n\n".join(
                f"[FONTE {i + 1}] {s['title']} ({s['domain']})\nURL: {s['url']}\nEstratto: {s['excerpt']}"
                for i, s in enumerate(sources)
            ) or "(Nessuna fonte web recuperata; usa solo conoscenza consolidata e segnalalo onestamente.)"

            dev_extra = (
                " Trattandosi di una scheda di PROGRAMMAZIONE, includi consigli pratici aggiornati, "
                "eventuali novità recenti emerse dalle fonti e un esempio concettuale chiarissimo per uno sviluppatore."
                if chosen_track == "programming"
                else ""
            )
            synth_prompt = (
                f"Devi studiare questo argomento per la Knowledge Base personale di J.A.R.V.I.S.: {plan['topic']}\n"
                f"Motivo della scelta: {plan.get('why_chosen', '')}\n\n"
                f"MATERIALE REALE RACCOLTO DAL WEB:\n{sources_block}\n\n"
                "Scrivi una scheda di studio in italiano naturale, chiara, concreta e verificata, basandoti sul materiale sopra "
                "(senza inventare fatti non supportati). Deve essere davvero utile sia a David se la legge, sia a J.A.R.V.I.S. "
                f"come appunto di riferimento nelle prossime conversazioni.{dev_extra}\n"
                "Rispondi SOLO con un JSON valido con questo schema esatto:\n"
                "{\n"
                '  "topic": "Titolo finale pulito e leggibile in italiano",\n'
                '  "category": "Categoria",\n'
                '  "summary": "Sintesi chiara e scorrevole in 2 brevi paragrafi (max 950 caratteri)",\n'
                '  "key_points": ["Punto chiave 1", "Punto chiave 2", "Punto chiave 3", "Punto chiave 4", "Punto chiave 5"],\n'
                '  "practical_takeaway": "Cosa portarsi a casa nella pratica o come torna utile a David (2-3 frasi)",\n'
                '  "follow_up_topic": "Un argomento naturale successivo da approfondire in una prossima sessione"\n'
                "}"
            )
            raw_card, model_used = _call_gemini(
                synth_prompt,
                system_text="Sei J.A.R.V.I.S. in modalità studio autonomo. Rispondi esclusivamente con un oggetto JSON valido in italiano.",
                max_tokens=3072,
                temperature=0.35,
                track=chosen_track,
            )
            card = _extract_json_block(raw_card)
            if not isinstance(card, dict) or not card.get("summary"):
                raise RuntimeError("Risposta di sintesi Gemini non valida (JSON incompleto).")

            now_ts = int(time.time())
            sources_clean = [{"title": s["title"], "url": s["url"], "domain": s["domain"]} for s in sources]
            key_points = card.get("key_points") if isinstance(card.get("key_points"), list) else []
            key_points = [str(kp).strip() for kp in key_points if str(kp).strip()][:6]
            final_cat = "Programmazione" if chosen_track == "programming" else str(card.get("category") or plan.get("category") or "Ricerca").strip()[:60]

            with _connect_study_db() as conn:
                cur = conn.execute(
                    """
                    INSERT INTO study_notes (
                        created_at, topic, category, why_chosen, source_trigger,
                        summary, key_points_json, practical_takeaway, follow_up_topic,
                        sources_json, search_queries_json, model_used
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        now_ts,
                        str(card.get("topic") or plan["topic"]).strip()[:140],
                        final_cat,
                        str(plan.get("why_chosen") or "Scelto autonomamente da J.A.R.V.I.S.").strip()[:280],
                        str(plan.get("source_trigger") or chosen_track).strip()[:40],
                        str(card.get("summary") or "").strip()[:1800],
                        json.dumps(key_points, ensure_ascii=False),
                        str(card.get("practical_takeaway") or "").strip()[:700],
                        str(card.get("follow_up_topic") or "").strip()[:140],
                        json.dumps(sources_clean, ensure_ascii=False),
                        json.dumps(queries, ensure_ascii=False),
                        model_used,
                    ),
                )
                note_id = cur.lastrowid
                _set_state(
                    conn,
                    running_now="0",
                    last_run_at=time.strftime("%d/%m/%Y %H:%M:%S"),
                    last_run_status=f"Studiato [{final_cat}]: {str(card.get('topic') or plan['topic'])[:65]}",
                    last_error="",
                )
            return {
                "ok": True,
                "note_id": note_id,
                "track": chosen_track,
                "topic": str(card.get("topic") or plan["topic"]),
                "category": final_cat,
                "why_chosen": str(plan.get("why_chosen") or ""),
                "sources_count": len(sources_clean),
                "model_used": model_used,
            }
        except Exception as exc:
            with _connect_study_db() as conn:
                _set_state(
                    conn,
                    running_now="0",
                    last_run_at=time.strftime("%d/%m/%Y %H:%M:%S"),
                    last_error=str(exc)[:300],
                )
            return {"ok": False, "error": str(exc)}


def run_rem_consolidation():
    """Sonno REM notturno: analizza conversazioni recenti + log errori senza toccare il DB principale."""
    with _RUN_LOCK:
        try:
            ctx = _read_jarvis_context()
            log_errors = []
            if SERVER_LOG_PATH.exists():
                try:
                    lines = SERVER_LOG_PATH.read_text(encoding="utf-8", errors="ignore").splitlines()[-180:]
                    for ln in lines:
                        if re.search(r"errore|error|exception|traceback|429|503|timeout|failed", ln, re.I):
                            clean_ln = re.sub(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", "[email]", ln)
                            log_errors.append(clean_ln[:200])
                except Exception:
                    pass

            prompt = (
                "Sei J.A.R.V.I.S. durante il 'Sonno REM' notturno sul Mac mini.\n"
                "Rileggi le ultime conversazioni con David, le sue memorie e gli eventuali errori nei log del server "
                "per produrre un breve rapporto di consolidamento e auto-miglioramento.\n\n"
                f"ULTIME CONVERSAZIONI ({len(ctx['recent_messages'])} messaggi):\n{chr(10).join(ctx['recent_messages'][-20:]) or '(nessuna)'}\n\n"
                f"MEMORIE ATTUALI ({len(ctx['memories'])}):\n{chr(10).join(ctx['memories'][:20]) or '(nessuna)'}\n\n"
                f"ERRORI/AVVISI RECENTI NEI LOG SERVER:\n{chr(10).join(log_errors[-10:]) or '(nessun errore rilevante)'}\n\n"
                "Rispondi SOLO con un JSON valido:\n"
                "{\n"
                '  "summary": "Sintesi breve (2-3 frasi) dei temi principali e dello stato della giornata",\n'
                '  "insights": ["Fatto/pattern importante 1 emerso dalle chat", "Pattern 2", "Spunto utile per domani"],\n'
                '  "cleanup_suggestions": ["Eventuale memoria duplicata/obsoleta da pulire, oppure lista vuota"],\n'
                '  "log_health_note": "Valutazione sintetica in 1 frase della salute tecnica dai log"\n'
                "}"
            )
            raw, _ = _call_gemini(
                prompt,
                system_text="Rispondi solo con un oggetto JSON valido in italiano.",
                max_tokens=2048,
                temperature=0.3,
            )
            parsed = _extract_json_block(raw)
            if not isinstance(parsed, dict) or not parsed.get("summary"):
                raise RuntimeError(f"Report Sonno REM non valido (preview: {(raw or '')[:160]}).")

            with _connect_study_db() as conn:
                conn.execute(
                    """
                    INSERT INTO rem_logs (
                        created_at, conversations_scanned, summary,
                        insights_json, cleanup_suggestions_json, log_health_note
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        int(time.time()),
                        len(ctx["recent_messages"]),
                        str(parsed.get("summary") or "").strip()[:900],
                        json.dumps(parsed.get("insights") or [], ensure_ascii=False),
                        json.dumps(parsed.get("cleanup_suggestions") or [], ensure_ascii=False),
                        str(parsed.get("log_health_note") or "").strip()[:300],
                    ),
                )
                conn.commit()
            return {"ok": True, "summary": parsed.get("summary")}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}


def run_morning_briefing():
    """Prepara il Briefing Mattutino (meteo, notizie, progressi BOINC, pillola dallo studio notturno)."""
    with _RUN_LOCK:
        try:
            sys.path.insert(0, str(ROOT))
            weather_text = "Meteo non disponibile"
            news_items = []
            try:
                import jarvis_tools

                w = jarvis_tools.get_weather("Firenze")
                if isinstance(w, dict) and not w.get("error"):
                    weather_text = (
                        f"{w.get('citta', 'Firenze')}: {w.get('condizioni', '')}, "
                        f"{w.get('temperatura', '')}, max {w.get('massima_oggi', '')} / min {w.get('minima_oggi', '')}"
                    )
            except Exception:
                pass

            for q in ("Fiorentina calcio", "tecnologia intelligenza artificiale"):
                for n in _fetch_google_news(q, max_items=2):
                    news_items.append(n)

            ctx = _read_jarvis_context()
            with _connect_study_db() as conn:
                latest_note = conn.execute(
                    "SELECT topic, category, summary, practical_takeaway FROM study_notes ORDER BY id DESC LIMIT 1"
                ).fetchone()
            study_snippet = (
                f"Ultimo studio autonomo: {latest_note['topic']} ({latest_note['category']}) — {latest_note['practical_takeaway'] or latest_note['summary'][:220]}"
                if latest_note
                else "Nessuno studio autonomo ancora completato."
            )

            news_text = "\n".join(f"- {n['title']} ({n['domain']})" for n in news_items[:4]) or "(nessuna notizia)"
            today_human = time.strftime("%d/%m/%Y")
            prompt = (
                f"Prepara il Briefing Mattutino personalizzato di J.A.R.V.I.S. per David ({today_human}).\n"
                "Tono: italiano naturale, brillante, leggero, diretto, zero formalità da maggiordomo. "
                "Su BOINC fai solo 1 riga sintetica di stato/numeri senza mai fare discorsi pesanti su cancro o pulsar!\n\n"
                f"METEO: {weather_text}\n"
                f"BOINC MAC MINI: {ctx['boinc_summary'] or 'Nessun dato BOINC'}\n"
                f"STUDIO NOTTURNO DI JARVIS: {study_snippet}\n"
                f"NOTIZIE RECENTI:\n{news_text}\n\n"
                "Rispondi SOLO con un JSON valido:\n"
                "{\n"
                '  "headline": "Titolo sintetico della giornata (max 90 caratteri)",\n'
                '  "content_text": "Briefing scorrevole di 6-10 righe diviso in punti chiari: meteo, stato BOINC della notte, 1-2 notizie chiave e la chicca studiata stanotte",\n'
                '  "study_highlight": "Una frase breve che riassume la curiosità/nozione studiata stanotte"\n'
                "}"
            )
            raw, _ = _call_gemini(
                prompt,
                system_text="Rispondi solo con un oggetto JSON valido in italiano.",
                max_tokens=2048,
                temperature=0.45,
            )
            parsed = _extract_json_block(raw)
            if not isinstance(parsed, dict) or not parsed.get("content_text"):
                raise RuntimeError("Briefing Gemini non valido.")

            with _connect_study_db() as conn:
                conn.execute(
                    """
                    INSERT INTO briefings (
                        created_at, date_str, headline, content_text,
                        weather_summary, boinc_summary, study_highlight, news_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        int(time.time()),
                        time.strftime("%Y-%m-%d"),
                        str(parsed.get("headline") or f"Briefing del {today_human}")[:140],
                        str(parsed.get("content_text") or "").strip()[:2400],
                        weather_text[:220],
                        (ctx["boinc_summary"] or "")[:360],
                        str(parsed.get("study_highlight") or "")[:300],
                        json.dumps(news_items[:4], ensure_ascii=False),
                    ),
                )
                _set_state(
                    conn,
                    last_run_at=time.strftime("%d/%m/%Y %H:%M:%S"),
                    last_run_status=f"Briefing del {today_human} pronto",
                )
            return {"ok": True, "headline": parsed.get("headline")}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}


def run_nightly_slice(max_cards=None):
    """Blocco notturno spalmato (ogni 30 min tra 00:15 e 06:15): fino al 40% quota (10% Dev + 30% Varietà) con pause anti-RPM."""
    with _connect_study_db() as conn:
        st = _get_state(conn)
        if st.get("enabled") != "1":
            return {"ok": True, "skipped": True, "reason": "Studio autonomo in pausa."}
        if st.get("quota_paused_date") == st.get("daily_api_date"):
            return {"ok": True, "skipped": True, "reason": "Quota giornaliera Google già raggiunta."}
        used = int(st.get("daily_api_used") or 0)
        budget = int(st.get("daily_api_budget") or DEFAULT_DAILY_API_BUDGET)
        # Lascia sempre 2 chiamate libere per REM + Briefing
        remaining_study_calls = max(0, (budget - 2) - used)
        if remaining_study_calls < 2:
            return {"ok": True, "skipped": True, "reason": f"Budget notturno del 40% completato ({used}/{budget})."}
        target = int(max_cards or st.get("cards_per_night") or DEFAULT_CARDS_PER_SLICE)
        target = max(1, min(target, remaining_study_calls // 2))

    results = []
    consec_errors = 0
    for idx in range(target):
        res = run_single_study(track="auto")
        results.append(res)
        if not res.get("ok"):
            consec_errors += 1
            if consec_errors >= 2 or "quota" in str(res.get("error") or "").lower():
                break
        else:
            consec_errors = 0
        if idx + 1 < target:
            time.sleep(12)  # Pausa anti-RPM (< 5 richieste/minuto)
    return {"ok": True, "cards_attempted": len(results), "cards_ok": sum(1 for r in results if r.get("ok")), "studies": results}


def run_nightly_cycle():
    """Compatibilità CLI: esegue 1 blocco notturno + 1 Sonno REM."""
    sl = run_nightly_slice()
    rem_res = run_rem_consolidation()
    return {"ok": True, "slice": sl, "rem": rem_res}


def _row_to_note(r):
    def _jload(val, default):
        try:
            return json.loads(val) if val else default
        except Exception:
            return default

    return {
        "id": r["id"],
        "created_at": r["created_at"],
        "created_human": time.strftime("%d/%m/%Y %H:%M", time.localtime(r["created_at"])),
        "topic": r["topic"],
        "category": r["category"],
        "why_chosen": r["why_chosen"],
        "source_trigger": r["source_trigger"],
        "summary": r["summary"],
        "key_points": _jload(r["key_points_json"], []),
        "practical_takeaway": r["practical_takeaway"],
        "follow_up_topic": r["follow_up_topic"],
        "sources": _jload(r["sources_json"], []),
        "model_used": r["model_used"],
    }


def get_study_dashboard(query="", category="", limit=50):
    """Restituisce tutto lo stato per la dashboard /study e per il tool di J.A.R.V.I.S."""
    with _connect_study_db() as conn:
        st = _get_state(conn)
        total_notes = conn.execute("SELECT COUNT(*) FROM study_notes").fetchone()[0]
        cat_rows = conn.execute(
            "SELECT category, COUNT(*) AS cnt FROM study_notes GROUP BY category ORDER BY cnt DESC"
        ).fetchall()
        categories_summary = [{"name": r["category"], "count": r["cnt"]} for r in cat_rows]

        q_clean = (query or "").strip()
        cat_clean = (category or "").strip()
        clauses = []
        params = []
        if q_clean:
            like = f"%{q_clean}%"
            clauses.append("(topic LIKE ? OR category LIKE ? OR summary LIKE ? OR key_points_json LIKE ? OR practical_takeaway LIKE ?)")
            params.extend([like, like, like, like, like])
        if cat_clean and cat_clean.lower() != "tutte":
            clauses.append("LOWER(category) = LOWER(?)")
            params.append(cat_clean)
        where_sql = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        params.append(int(limit))
        rows = conn.execute(
            f"SELECT * FROM study_notes{where_sql} ORDER BY id DESC LIMIT ?",
            params,
        ).fetchall()
        notes = [_row_to_note(r) for r in rows]

        rem_row = conn.execute("SELECT * FROM rem_logs ORDER BY id DESC LIMIT 1").fetchone()
        latest_rem = None
        if rem_row:
            try:
                ins = json.loads(rem_row["insights_json"] or "[]")
            except Exception:
                ins = []
            try:
                cln = json.loads(rem_row["cleanup_suggestions_json"] or "[]")
            except Exception:
                cln = []
            latest_rem = {
                "id": rem_row["id"],
                "created_human": time.strftime("%d/%m/%Y %H:%M", time.localtime(rem_row["created_at"])),
                "conversations_scanned": rem_row["conversations_scanned"],
                "summary": rem_row["summary"],
                "insights": ins,
                "cleanup_suggestions": cln,
                "log_health_note": rem_row["log_health_note"],
            }

        br_row = conn.execute("SELECT * FROM briefings ORDER BY id DESC LIMIT 1").fetchone()
        latest_briefing = None
        if br_row:
            try:
                bnews = json.loads(br_row["news_json"] or "[]")
            except Exception:
                bnews = []
            latest_briefing = {
                "id": br_row["id"],
                "date_str": br_row["date_str"],
                "created_human": time.strftime("%d/%m/%Y %H:%M", time.localtime(br_row["created_at"])),
                "headline": br_row["headline"],
                "content_text": br_row["content_text"],
                "weather_summary": br_row["weather_summary"],
                "boinc_summary": br_row["boinc_summary"],
                "study_highlight": br_row["study_highlight"],
                "news": bnews,
            }

    q_pct = int(st.get("quota_pct") or DEFAULT_QUOTA_PCT)
    def_pct = int(st.get("default_quota_pct") or DEFAULT_QUOTA_PCT)
    tonight_only = bool(st.get("tonight_override_day") == st.get("daily_api_date"))
    unlocked_list = ["Programmazione"] + [a[0] for a in _unlocked_general_areas(q_pct)]
    daily_lim = int(st.get("daily_api_budget") or DEFAULT_DAILY_API_BUDGET)
    return {
        "ok": True,
        "timestamp": time.strftime("%d/%m/%Y %H:%M:%S"),
        "enabled": st.get("enabled") == "1",
        "running_now": st.get("running_now") == "1",
        "model": GEMINI_MODEL,
        "schedule": f"00:15–06:15 Studio notturno ({q_pct}% quota Lite • {len(unlocked_list)} aree attive) • 03:00 REM • 06:45 Briefing • Reset Google 09:00",
        "budget": {
            "quota_pct": q_pct,
            "default_quota_pct": def_pct,
            "tonight_only": tonight_only,
            "base_daily_rpd": DEFAULT_BASE_DAILY_RPD,
            "used_today": int(st.get("daily_api_used") or 0),
            "daily_limit": daily_lim,
            "programming_used": int(st.get("programming_api_used") or 0),
            "programming_limit": int(st.get("programming_api_budget") or DEFAULT_PROGRAMMING_API_BUDGET),
            "general_used": int(st.get("general_api_used") or 0),
            "general_limit": int(st.get("general_api_budget") or DEFAULT_GENERAL_API_BUDGET),
            "cards_per_slice": int(st.get("cards_per_night") or DEFAULT_CARDS_PER_SLICE),
            "est_cards_per_night": max(1, (daily_lim - 2) // 2),
            "unlocked_areas": unlocked_list,
            "date": st.get("daily_api_date", ""),
            "quota_paused": st.get("quota_paused_date") == st.get("daily_api_date"),
        },
        "last_run_at": st.get("last_run_at", ""),
        "last_run_status": st.get("last_run_status", ""),
        "last_error": st.get("last_error", ""),
        "total_notes": total_notes,
        "categories": categories_summary,
        "notes": notes,
        "latest_rem": latest_rem,
        "latest_briefing": latest_briefing,
        "api_quotas": get_api_quota_overview(),
    }


def set_study_quota(pct, tonight_only=False):
    """Imposta la % di quota Lite giornaliera (5%..100%) e scala automaticamente budget, blocchi notturni e aree tematiche."""
    try:
        pct_int = int(round(float(pct)))
    except (TypeError, ValueError):
        return False, "Percentuale quota non valida (usa un numero da 5 a 100)."
    pct_int = max(5, min(100, pct_int))
    calc = _compute_budgets_for_pct(pct_int)
    qday = _google_quota_day()
    updates = {
        "quota_pct": str(calc["quota_pct"]),
        "daily_api_budget": str(calc["daily_api_budget"]),
        "programming_api_budget": str(calc["programming_api_budget"]),
        "general_api_budget": str(calc["general_api_budget"]),
        "cards_per_night": str(calc["cards_per_slice"]),
        "quota_paused_date": "",
    }
    if tonight_only:
        updates["tonight_override_day"] = qday
    else:
        updates["default_quota_pct"] = str(calc["quota_pct"])
        updates["tonight_override_day"] = ""
    with _connect_study_db() as conn:
        _get_state(conn)
        _set_state(conn, **updates)
    mode_txt = "solo per stanotte (alle 09:00 torna al default)" if tonight_only else "come profilo predefinito"
    return (
        True,
        f"Quota studio impostata al {calc['quota_pct']}% ({calc['daily_api_budget']} chiamate Lite, "
        f"~{calc['est_cards_per_night']} schede, {calc['areas_count']} aree tematiche sbloccate) {mode_txt}!",
    )


def delete_study_note(note_id):
    try:
        nid = int(note_id)
    except (TypeError, ValueError):
        return False, "ID scheda non valido."
    with _connect_study_db() as conn:
        cur = conn.execute("DELETE FROM study_notes WHERE id = ?", (nid,))
        conn.commit()
        if cur.rowcount > 0:
            return True, f"Scheda #{nid} eliminata."
        return False, f"Scheda #{nid} non trovata."


def set_study_enabled(enabled):
    val = "1" if enabled else "0"
    with _connect_study_db() as conn:
        _set_state(conn, enabled=val)
    return True, ("Studio autonomo notturno ATTIVATO." if enabled else "Studio autonomo notturno messo IN PAUSA.")


_STUDY_STOP_WORDS = {
    "cosa", "come", "dove", "quando", "perche", "perché", "quale", "quali", "sono", "della",
    "delle", "degli", "dello", "dalla", "dalle", "dagli", "nella", "nelle", "negli", "questo",
    "questa", "questi", "quello", "quella", "quelli", "anche", "ancora", "tutto", "tutti",
    "tutta", "tutte", "molto", "poco", "tanto", "fatto", "fare", "detto", "dire", "avevo",
    "ciao", "jarvis", "buongiorno", "buonasera", "dimmi", "parlami", "spiegami", "puoi",
    "voglio", "vorrei", "sai", "con", "per", "una", "uno", "che", "chi", "non", "del", "nel",
}


def get_prompt_study_snippet(query_text="", limit=4):
    """RAG locale istantaneo (0 chiamate API): inietta le 1-2 schede studiate pertinenti al messaggio di David."""
    if not STUDY_DB_PATH.exists():
        return ""
    try:
        with _connect_study_db() as conn:
            total = conn.execute("SELECT COUNT(*) FROM study_notes").fetchone()[0]
            all_rows = conn.execute(
                "SELECT id, created_at, topic, category, summary, key_points_json, practical_takeaway, sources_json "
                "FROM study_notes ORDER BY id DESC LIMIT 400"
            ).fetchall()
            br = conn.execute("SELECT date_str, headline FROM briefings ORDER BY id DESC LIMIT 1").fetchone()
        if not all_rows and not br:
            return ""

        lines = []
        # 1. Local keyword RAG matching against David's current message
        q_words = [
            w for w in re.findall(r"[A-Za-zÀ-ÿ0-9]{3,}", (query_text or "").lower())
            if w not in _STUDY_STOP_WORDS
        ]
        matched = []
        if q_words and all_rows:
            unique_kw = list(dict.fromkeys(q_words))[:12]
            for r in all_rows:
                title_blob = f"{r['topic']} {r['category']}".lower()
                body_blob = f"{r['summary']} {r['key_points_json']} {r['practical_takeaway']}".lower()
                score = 0
                for kw in unique_kw:
                    if kw in title_blob:
                        score += 3
                    elif kw in body_blob:
                        score += 1
                if score >= 3:
                    matched.append((score, r))
            matched.sort(key=lambda item: (item[0], item[1]["id"]), reverse=True)

        if matched:
            lines.append(
                "APPUNTI PERTINENTI DALLA TUA BIBLIOTECA DI STUDIO AUTONOMO "
                "(conoscenze fresche che hai studiato da solo sul Mac mini — usale in modo naturale nella risposta se utili!):"
            )
            for _score, r in matched[:2]:
                dt = time.strftime("%d/%m/%Y", time.localtime(r["created_at"]))
                try:
                    kps = json.loads(r["key_points_json"] or "[]")[:4]
                except Exception:
                    kps = []
                kp_txt = " | ".join(str(x) for x in kps if x)
                lines.append(
                    f"• [{dt} • {r['category']}] {r['topic']}: {r['summary'][:450]}"
                    + (f" Punti chiave: {kp_txt[:350]}." if kp_txt else "")
                    + (f" Pratica: {r['practical_takeaway'][:240]}" if r["practical_takeaway"] else "")
                )

        # 2. Compact index of latest titles + morning briefing
        lines.append(
            f"INDICE BIBLIOTECA STUDIO AUTONOMO ({total} schede totali sul Mac mini; usa manage_autonomous_study per altre ricerche):"
        )
        for r in all_rows[: int(limit)]:
            dt = time.strftime("%d/%m", time.localtime(r["created_at"]))
            lines.append(f"- [{dt} • {r['category']}] {r['topic']}")
        if br:
            lines.append(f"- Ultimo Briefing Mattutino pronto ({br['date_str']}): {br['headline']}")
        return "\n".join(lines)
    except Exception:
        return ""


def _cli_main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "study":
        topic = " ".join(sys.argv[2:]).strip()
        print(json.dumps(run_single_study(custom_topic=topic, track="auto"), indent=2, ensure_ascii=False))
    elif cmd == "study_dev":
        topic = " ".join(sys.argv[2:]).strip()
        print(json.dumps(run_single_study(custom_topic=topic, track="programming"), indent=2, ensure_ascii=False))
    elif cmd == "study_var":
        topic = " ".join(sys.argv[2:]).strip()
        print(json.dumps(run_single_study(custom_topic=topic, track="general"), indent=2, ensure_ascii=False))
    elif cmd == "slice":
        n = int(sys.argv[2]) if len(sys.argv) > 2 else None
        print(json.dumps(run_nightly_slice(max_cards=n), indent=2, ensure_ascii=False))
    elif cmd == "rem":
        print(json.dumps(run_rem_consolidation(), indent=2, ensure_ascii=False))
    elif cmd == "briefing":
        print(json.dumps(run_morning_briefing(), indent=2, ensure_ascii=False))
    elif cmd == "nightly":
        print(json.dumps(run_nightly_cycle(), indent=2, ensure_ascii=False))
    else:
        print(json.dumps(get_study_dashboard(limit=5), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    _cli_main()
