"""Strumenti di J.A.R.V.I.S. (sola lettura) e utilità audio.

Tutte le funzioni usano solo la libreria standard (Python 3.9 sul Mac mini),
non modificano dati locali e hanno timeout e limiti di dimensione.
I risultati provenienti da Internet sono dati NON fidati: vengono restituiti
al modello come semplice testo, mai eseguiti.
"""

import array
import base64
import ctypes
import email
import email.header
import email.policy
import email.utils
import hashlib
import hmac
import html as html_lib
import io
import json
import math
import os
import plistlib
import re
import shlex
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import wave
import xml.etree.ElementTree as ET
import zlib
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path

try:
    import jarvis_tool_forge as _tool_forge
except Exception:
    _tool_forge = None

USER_AGENT = "JarvisLocal/2.0 (assistente personale; contatto locale)"
HTTP_TIMEOUT = 10
MAX_TOOL_TEXT = 2500
STARTED_AT = time.time()

# ==============================================================================
# GUARDRAIL DI SICUREZZA "ZONA ROSSA" (Hard-Coded — Non scavalcabile dall'AI)
# ==============================================================================
RED_ZONE_KEYWORDS = [
    "paga", "paga ora", "paga adesso", "pagamento", "completa acquisto", "acquista ora",
    "acquista subito", "conferma ordine", "conferma e paga", "procedi all'acquisto",
    "procedi al pagamento", "invia ordine", "effettua ordine", "checkout", "buy now",
    "place order", "pay now", "complete purchase", "confirm payment", "carta di credito",
    "credit card", "debit card", "cvv", "cvc", "iban", "bonifico", "paypal", "stripe",
    "apple pay", "google pay", "klarna", "satispay", "abbonati e paga", "subscribe and pay",
    "conferma bonifico", "autorizza pagamento", "ricarica saldo", "add funds", "top up",
]

RED_ZONE_URL_FRAGMENTS = [
    "/checkout", "/payment", "/pay/", "checkout.stripe.com", "paypal.com/checkout",
    "paypal.com/webapps", "/gp/buy/", "/order/confirm", "billing/pay", "homebanking",
    "unicredit", "intesasanpaolo", "fineco", "poste.it/banca", "revolut", "hype.it",
]

PROTECTED_PATHS = [
    str(Path.home() / "Jarvis"),
    str(Path.home() / "jarvis"),
    str(Path.home() / "Desktop" / "jarvis copia"),
    str(Path.home() / "Library" / "Application Support" / "Jarvis"),
    "/System",
    "/Library",
    "/Applications",
    "/usr",
    "/bin",
    "/sbin",
    "/etc",
    "/var",
]

APP_ALIASES = {
    "chrome": "Google Chrome",
    "google chrome": "Google Chrome",
    "safari": "Safari",
    "spotify": "Spotify",
    "musica": "Music",
    "apple music": "Music",
    "music": "Music",
    "note": "Notes",
    "notes": "Notes",
    "appunti": "Notes",
    "calendario": "Calendar",
    "calendar": "Calendar",
    "promemoria": "Reminders",
    "reminders": "Reminders",
    "finder": "Finder",
    "calcolatrice": "Calculator",
    "calculator": "Calculator",
    "terminale": "Terminal",
    "terminal": "Terminal",
    "mail": "Mail",
    "posta": "Mail",
    "messaggi": "Messages",
    "messages": "Messages",
    "impostazioni": "System Settings",
    "preferenze": "System Settings",
    "foto": "Photos",
    "photos": "Photos",
    "anteprima": "Preview",
    "preview": "Preview",
    "whatsapp": "WhatsApp",
    "telegram": "Telegram",
    "vscode": "Visual Studio Code",
    "visual studio code": "Visual Studio Code",
}

JARVIS_SELF_TAB_MARKERS = (
    "localhost:8767",
    "127.0.0.1:8767",
    ":8768",
    "localhost:8770",
    "127.0.0.1:8770",
    "localhost:8771",
    "127.0.0.1:8771",
    "provaprimoassistente1.pagekite.me",
)

OPERATIONAL_AGENT_TOOLS = (
    "manage_app",
    "manage_browser",
    "see_screen",
    "manage_productivity",
    "control_system_and_media",
    "manage_files",
    "manage_mail",
    "manage_custom_tools",
    "control_app_ui",
    "control_mouse",
    "run_dev_command",
    "trigger_jarvis_backup",
)

# Strumenti che devono agire SOLO sul MacBook Pro di David (mai aprire finestre sul Mac mini senza schermo)
MACBOOK_ONLY_TOOLS = (
    "manage_app",
    "manage_browser",
    "see_screen",
    "control_mouse",
    "control_app_ui",
    "manage_files",
    "manage_mail",
    "manage_custom_tools",
    "run_dev_command",
    "control_system_and_media",
)


def check_red_zone(text="", url=""):
    """Restituisce il motivo del blocco se testo o URL appartengono alla Zona Rossa pagamenti/acquisti."""
    low_t = (text or "").lower().strip()
    low_u = (url or "").lower().strip()
    for kw in RED_ZONE_KEYWORDS:
        if re.search(rf"(?:^|\b){re.escape(kw)}(?:\b|$)", low_t):
            return (
                f"Blocco Zona Rossa: rilevata azione di pagamento/acquisto ('{kw}'). "
                "Per sicurezza solo tu puoi completarla."
            )
    for frag in RED_ZONE_URL_FRAGMENTS:
        if frag in low_u:
            return (
                f"Blocco Zona Rossa: la pagina ({frag}) è una schermata di pagamento o home banking. "
                "L'agente si ferma qui."
            )
    return None


def _is_protected_path(p):
    rp = os.path.abspath(os.path.expanduser(str(p)))
    for tmp_prefix in ("/tmp/", "/private/tmp/", "/var/folders/", "/private/var/folders/"):
        if rp.startswith(tmp_prefix):
            return False
    for prot in PROTECTED_PATHS:
        prot_abs = os.path.abspath(prot)
        if rp == prot_abs or rp.startswith(prot_abs + os.sep):
            return True
    return False

WEATHER_CODES = {
    0: "sereno", 1: "prevalentemente sereno", 2: "parzialmente nuvoloso", 3: "coperto",
    45: "nebbia", 48: "nebbia con brina", 51: "pioggerella leggera", 53: "pioggerella",
    55: "pioggerella intensa", 56: "pioggerella gelata", 57: "pioggerella gelata intensa",
    61: "pioggia debole", 63: "pioggia", 65: "pioggia forte", 66: "pioggia gelata",
    67: "pioggia gelata forte", 71: "neve debole", 73: "neve", 75: "neve forte",
    77: "granelli di neve", 80: "rovesci deboli", 81: "rovesci", 82: "rovesci violenti",
    85: "rovesci di neve", 86: "rovesci di neve forti", 95: "temporale",
    96: "temporale con grandine", 99: "temporale con forte grandine",
}

TOOL_DECLARATIONS = [
    {
        "name": "get_weather",
        "description": (
            "Restituisce meteo attuale e previsioni dei prossimi 3 giorni per una città. "
            "Usala quando l'utente chiede tempo, temperatura, pioggia o previsioni."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "city": {
                    "type": "STRING",
                    "description": "Nome della città, ad esempio 'Terranuova Bracciolini', 'Arezzo' o 'Firenze'.",
                }
            },
            "required": ["city"],
        },
    },
    {
        "name": "search_wikipedia",
        "description": (
            "Cerca su Wikipedia in italiano e restituisce brevi estratti. Usala per fatti, "
            "persone, luoghi, definizioni o argomenti enciclopedici. Non è una ricerca web "
            "generale e non contiene notizie dell'ultima ora."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "query": {"type": "STRING", "description": "Termini di ricerca."}
            },
            "required": ["query"],
        },
    },
    {
        "name": "get_news_and_sports",
        "description": (
            "Cerca notizie aggiornate in tempo reale, risultati sportivi, prossime partite "
            "(es. Fiorentina, Serie A) o novità sugli interessi dell'utente. Usala quando "
            "l'utente chiede notizie, attualità, quando gioca una squadra o aggiornamenti."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "query": {
                    "type": "STRING",
                    "description": "Argomento sintetico e mirato da cercare, ad esempio 'Fiorentina', 'Serie A' o 'notizie Italia'. Usa parole chiave brevi ed evita frasi lunghe o date per non disperdere i risultati.",
                }
            },
            "required": ["query"],
        },
    },
    {
        "name": "search_pdf_library",
        "description": (
            "Cerca e legge il contenuto dei documenti PDF salvati nella cassaforte locale sul Mac mini "
            "(manuali, schede tecniche, compiti, preventivi, appunti). Usala ogni volta che l'utente "
            "chiede informazioni contenute in un PDF o in un documento caricato."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "query": {
                    "type": "STRING",
                    "description": "Nome del file PDF, parola chiave o argomento da cercare nei PDF salvati (lascia vuoto per leggere l'elenco o il PDF attivo).",
                }
            },
        },
    },
    {
        "name": "get_system_health",
        "description": (
            "Restituisce lo stato del computer su cui gira J.A.R.V.I.S.: carico, disco libero, "
            "uptime, dimensione del database. Usala se l'utente chiede come sta il sistema/server."
        ),
        "parameters": {"type": "OBJECT", "properties": {}},
    },
    {
        "name": "control_smart_light",
        "description": (
            "Accende, spegne o regola la luce o lampadina smart di casa (es. luce '1'). "
            "Usala quando l'utente chiede di accendere, spegnere o regolare una luce "
            "(es. 'accendi la luce 1', 'spegni 1', 'imposta la luce al 50%', 'accendi le luci')."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "device": {
                    "type": "STRING",
                    "description": "Nome o identificativo della luce (es. '1', 'luce 1'). Default '1'.",
                },
                "action": {
                    "type": "STRING",
                    "description": "Azione da eseguire: 'on' (accendi), 'off' (spegni), 'status' (stato attuale).",
                },
                "brightness": {
                    "type": "INTEGER",
                    "description": "Percentuale di luminosità da 1 a 100 (opzionale).",
                },
            },
            "required": ["action"],
        },
    },
    {
        "name": "manage_app",
        "description": (
            "Apre, chiude, mette in primo piano o elenca le applicazioni sul Mac dell'utente "
            "(es. Google Chrome, Safari, Spotify, Note, Calendario, Promemoria, Finder, Calcolatrice, Terminale, VS Code)."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {
                    "type": "STRING",
                    "description": "Azione: 'open', 'close', 'focus', oppure 'list_open'.",
                },
                "app_name": {
                    "type": "STRING",
                    "description": "Nome dell'applicazione (es. 'Spotify', 'Safari', 'Google Chrome', 'Note', 'Calcolatrice'). Non richiesto per 'list_open'.",
                },
            },
            "required": ["action"],
        },
    },
    {
        "name": "manage_browser",
        "description": (
            "Controlla in tempo reale Google Chrome o Safari sul Mac dell'utente: apre siti o ricerche, "
            "cerca e avvia direttamente il primo video su YouTube ('play_youtube'), torna indietro o avanti "
            "nella cronologia ('go_back', 'go_forward'), elenca le schede aperte, cambia scheda, chiude schede, "
            "legge e analizza il testo e i link della pagina aperta davanti all'utente, scorre la pagina, "
            "scrive dentro caselle di ricerca/input ('type_in_page'), evidenzia elementi visivamente in ciano "
            "o clicca su un link/pulsante sicuro (MAI su pagamenti o acquisti)."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {
                    "type": "STRING",
                    "description": (
                        "Una tra: 'open_url', 'search_web', 'play_youtube', 'go_back', 'go_forward', "
                        "'list_tabs', 'switch_tab', 'close_tab', 'read_active_tab', 'scroll_page', "
                        "'find_and_highlight', 'click_on_page', 'type_in_page'."
                    ),
                },
                "browser": {
                    "type": "STRING",
                    "description": "Opzionale: 'Google Chrome' oppure 'Safari'. Se omesso, rileva automaticamente il browser attivo.",
                },
                "url": {
                    "type": "STRING",
                    "description": "URL da aprire (per 'open_url').",
                },
                "query": {
                    "type": "STRING",
                    "description": "Testo da cercare sul web/YouTube, parola chiave della scheda (per 'switch_tab'/'close_tab'), testo da trovare/evidenziare/cliccare, o nome del campo input (per 'type_in_page').",
                },
                "text": {
                    "type": "STRING",
                    "description": "Testo da digitare dentro il campo di input della pagina (per 'type_in_page').",
                },
                "direction": {
                    "type": "STRING",
                    "description": "Per 'scroll_page': 'down', 'up', 'top', oppure 'bottom'.",
                },
                "new_tab": {
                    "type": "BOOLEAN",
                    "description": "Per 'open_url'/'search_web': false (default) riusa la scheda attiva senza aprire mille tab; true solo se l'utente chiede esplicitamente una nuova scheda.",
                },
            },
            "required": ["action"],
        },
    },
    {
        "name": "see_screen",
        "description": (
            "Cattura uno screenshot istantaneo dello schermo del Mac dell'utente per vedere esattamente "
            "cosa ha davanti agli occhi (finestre, siti, errori, pulsanti, immagini). "
            "Usala quando l'utente dice 'guarda lo schermo', 'cosa vedi', 'non trovo dove cliccare qui' "
            "oppure quando la lettura testuale del browser non basta."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "reason": {
                    "type": "STRING",
                    "description": "Breve motivo per cui guardi lo schermo (es. 'trovare pulsante download').",
                }
            },
        },
    },
    {
        "name": "manage_productivity",
        "description": (
            "Gestisce Promemoria, Calendario e Note nativi di macOS: crea o legge promemoria, "
            "crea o legge appuntamenti in Calendario, crea o cerca note nell'app Note."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {
                    "type": "STRING",
                    "description": (
                        "Una tra: 'add_reminder', 'list_reminders', 'add_calendar_event', "
                        "'list_calendar_events', 'create_note', 'search_notes'."
                    ),
                },
                "title": {
                    "type": "STRING",
                    "description": "Titolo del promemoria, evento calendario o nota.",
                },
                "body": {
                    "type": "STRING",
                    "description": "Testo/dettagli aggiuntivi della nota o del promemoria.",
                },
                "datetime_iso": {
                    "type": "STRING",
                    "description": "Data e ora opzionale in formato 'YYYY-MM-DD HH:MM' (es. '2026-11-22 16:00').",
                },
                "query": {
                    "type": "STRING",
                    "description": "Parola chiave per cercare nelle note (per 'search_notes').",
                },
            },
            "required": ["action"],
        },
    },
    {
        "name": "control_system_and_media",
        "description": (
            "Controlla il Mac: volume, musica (Spotify/Apple Music), batteria/disco ('system_info'), "
            "elenca tutti i microfoni e altoparlanti attivi/collegati ('audio_devices'), e APRE DIRETTAMENTE "
            "qualsiasi sezione specifica delle Impostazioni di Sistema di macOS ('open_settings' con section='audio', "
            "'microfono', 'privacy_microfono', 'accessibilita', 'registrazione_schermo', 'accesso_disco', "
            "'bluetooth', 'wifi', 'rete', 'schermo', 'batteria', 'tastiera', 'mouse', 'notifiche', 'account', 'generali'). "
            "USALO SEMPRE quando l'utente chiede del microfono, dell'audio o di andare in una sezione delle Impostazioni di Sistema!"
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {
                    "type": "STRING",
                    "description": (
                        "Una tra: 'set_volume', 'get_volume', 'mute', 'unmute', "
                        "'media_play_pause', 'media_next', 'media_previous', 'media_info', "
                        "'system_info', 'audio_devices', 'open_settings'."
                    ),
                },
                "level": {
                    "type": "INTEGER",
                    "description": "Livello volume da 0 a 100 (solo per 'set_volume').",
                },
                "section": {
                    "type": "STRING",
                    "description": (
                        "Per 'open_settings': sezione esatta da aprire (es. 'audio', 'suono', 'microfono', "
                        "'privacy_microfono', 'accessibilita', 'registrazione_schermo', 'accesso_disco', "
                        "'bluetooth', 'wifi', 'rete', 'schermo', 'batteria', 'tastiera', 'mouse', 'notifiche', 'generali')."
                    ),
                },
            },
            "required": ["action"],
        },
    },
    {
        "name": "manage_files",
        "description": (
            "Gestisce completamente file, cartelle e sessioni di LIVE CODING / STUDIO sul Mac dell'utente (Desktop, Laboratorio_Codice, Documenti, Download e sottocartelle): "
            "scrive codice completo, lo apre istantaneamente in Visual Studio Code e lo esegue in un colpo solo restituendo l'output reale del terminale ('code_and_run', ideale per studiare e programmare in live con David!), "
            "cerca file ('find_files'), elenca cartelle ('list_folder'), apre file/cartelle nel Finder o in VS Code ('open_path'), "
            "crea nuove cartelle ('create_folder'), legge il contenuto di un file ('read_file'), crea o scrive un file ('create_file', 'write_file'), "
            "modifica o aggiunge testo a un file esistente ('edit_file', 'append_file'), sposta o rinomina ('move_or_rename'), "
            "elimina nel Cestino PREVIA CONFERMA OBBLIGATORIA DELL'UTENTE ('delete_path'), e ANNULLA/TORNA INDIETRO sull'ultima "
            "creazione, modifica, spostamento o cancellazione ripristinando lo stato precedente ('undo')."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {
                    "type": "STRING",
                    "description": (
                        "Una tra: 'code_and_run', 'find_files', 'list_folder', 'open_path', 'create_folder', "
                        "'read_file', 'create_file', 'write_file', 'edit_file', 'append_file', "
                        "'move_or_rename', 'delete_path', 'undo'."
                    ),
                },
                "query": {
                    "type": "STRING",
                    "description": "Nome del file/cartella da cercare, creare, leggere, modificare, rinominare o eliminare (es. 'lezione_01.py').",
                },
                "folder": {
                    "type": "STRING",
                    "description": "Cartella base: 'Laboratorio_Codice' (default per code_and_run / studio codice), 'Desktop', 'Downloads', 'Documents', 'Google Drive' (o nome cartella Drive come 'Archivio Ricevute' / '2026_ARCHIVIO_RICEVUTE'), oppure percorso relativo/completo.",
                },
                "content": {
                    "type": "STRING",
                    "description": "Contenuto testuale o codice sorgente completo da scrivere nel file (per 'code_and_run', 'create_file', 'write_file', 'append_file').",
                },
                "old_text": {
                    "type": "STRING",
                    "description": "Testo originale da cercare e sostituire nel file (per 'edit_file').",
                },
                "new_text": {
                    "type": "STRING",
                    "description": "Nuovo testo sostitutivo (per 'edit_file') oppure nuovo nome/percorso di destinazione (per 'move_or_rename').",
                },
                "open_in_editor": {
                    "type": "BOOLEAN",
                    "description": "Se true, apre subito il file o la cartella creata/modificata in Visual Studio Code (o TextEdit).",
                },
                "confirmed": {
                    "type": "BOOLEAN",
                    "description": (
                        "OBBLIGATORIO per 'delete_path': passa false (o ometti) alla prima richiesta così Jarvis chiede conferma all'utente; "
                        "passa true SOLO DOPO che l'utente ha risposto esplicitamente 'sì / confermo / cancella'."
                    ),
                },
            },
            "required": ["action"],
        },
    },
    {
        "name": "manage_mail",
        "description": (
            "Agente approfondito e completo per Apple Mail sul MacBook Pro (copre TUTTI gli account configurati: "
            "iCloud, Google/Gmail, Outlook, ecc. e QUALSIASI anno, anche vecchio). "
            "USALO SEMPRE per qualsiasi richiesta sulle email invece di limitarti ad aprire l'app Mail! "
            "Azioni disponibili: "
            "'list_accounts' (elenca gli account mail, le caselle, il numero di email e l'intervallo di anni disponibili), "
            "'search_emails' (ricerca approfondita per parola chiave in oggetto/mittente/destinatari/allegati/anteprima E corpo completo del messaggio, filtrabile per anno, intervallo date, mittente, account o presenza allegati — supporta anche ricerche OR con '|' come 'ricevuta|fattura|receipt|invoice|bolletta'), "
            "'read_email' (legge intestazioni, corpo completo e allegati di una mail specifica tramite message_id), "
            "'export_emails' (scarica gli allegati e/o salva le email in PDF/HTML direttamente dentro una cartella su Google Drive es. 'Archivio Ricevute' / '2026_ARCHIVIO_RICEVUTE' o Desktop/Downloads, lavorando anche in background se i file sono tanti), "
            "'export_status' (controlla l'avanzamento di un salvataggio in corso in background), "
            "'check_access' (verifica in tempo reale se i permessi di accesso a Mail e Google Drive sono attivi)."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {
                    "type": "STRING",
                    "description": (
                        "Una tra: 'list_accounts', 'search_emails', 'read_email', "
                        "'export_emails', 'export_status', 'check_access'."
                    ),
                },
                "query": {
                    "type": "STRING",
                    "description": (
                        "Parola o frase da cercare in oggetto, mittente, allegati e corpo della mail. "
                        "Supporta alternative con '|' (es. 'ricevuta|fattura|receipt|invoice|ordine|bolletta|bonifico' "
                        "oppure una parola qualsiasi come 'caldaia', 'assicurazione', 'treno', 'contratto')."
                    ),
                },
                "sender": {
                    "type": "STRING",
                    "description": "Opzionale: filtro sul mittente (nome, email o dominio, es. 'amazon', 'paypal', 'enel', 'mario').",
                },
                "year": {
                    "type": "STRING",
                    "description": "Opzionale: anno esatto (es. '2026', '2024', '2021') o intervallo (es. '2024-2026').",
                },
                "date_from": {
                    "type": "STRING",
                    "description": "Opzionale: data iniziale 'YYYY-MM-DD'.",
                },
                "date_to": {
                    "type": "STRING",
                    "description": "Opzionale: data finale 'YYYY-MM-DD'.",
                },
                "account": {
                    "type": "STRING",
                    "description": (
                        "Opzionale: uno o più account separati da virgola (es. 'icloud', 'google', 'outlook', "
                        "oppure 'icloud,google,outlook'). Se omesso o 'all', cerca su TUTTI gli account configurati."
                    ),
                },
                "mailbox": {
                    "type": "STRING",
                    "description": (
                        "Opzionale: 'all' (default, tutte le caselle utili esclusi Spam e Cestino), "
                        "'inbox', 'sent', 'flagged', 'archive', 'trash', 'junk', oppure nome cartella."
                    ),
                },
                "has_attachments": {
                    "type": "BOOLEAN",
                    "description": "Se true, filtra solo le email che hanno almeno un allegato.",
                },
                "deep_body_search": {
                    "type": "BOOLEAN",
                    "description": (
                        "Se true, scansiona anche il corpo completo dei file .emlx oltre all'indice (si attiva comunque "
                        "in automatico se la ricerca sull'indice trova pochi risultati)."
                    ),
                },
                "message_id": {
                    "type": "INTEGER",
                    "description": "ID numerico della mail restituito da search_emails (richiesto per 'read_email').",
                },
                "message_ids": {
                    "type": "ARRAY",
                    "description": "Opzionale per 'export_emails': lista di message_id specifici da esportare.",
                    "items": {"type": "INTEGER"},
                },
                "destination_folder": {
                    "type": "STRING",
                    "description": (
                        "Per 'export_emails': cartella di destinazione, es. 'Archivio Ricevute', "
                        "'Google Drive/Archivio Ricevute', '2026_ARCHIVIO_RICEVUTE', 'Desktop/Ricevute' o percorso completo."
                    ),
                },
                "save_attachments": {
                    "type": "BOOLEAN",
                    "description": "Per 'export_emails': se true (default) estrae e salva gli allegati reali delle email.",
                },
                "save_email_if_no_attachment": {
                    "type": "BOOLEAN",
                    "description": (
                        "Per 'export_emails': se true (default), per le email senza allegati documento "
                        "(es. ricevute HTML nel testo) salva l'email stessa come PDF o HTML leggibile."
                    ),
                },
                "body_format": {
                    "type": "STRING",
                    "description": "Per 'export_emails': 'pdf' (default) oppure 'html' per le email salvate senza allegato.",
                },
                "limit": {
                    "type": "INTEGER",
                    "description": "Numero massimo di email da restituire in search_emails (default 25, max 100).",
                },
                "max_emails": {
                    "type": "INTEGER",
                    "description": "Numero massimo di email da esportare in export_emails (default 150, max 500).",
                },
                "dry_run": {
                    "type": "BOOLEAN",
                    "description": "Per 'export_emails': se true simula l'esportazione e conta quanti file verrebbero salvati senza scrivere nulla.",
                },
                "job_id": {
                    "type": "STRING",
                    "description": "Opzionale per 'export_status': ID del job in background.",
                },
            },
            "required": ["action"],
        },
    },
    {
        "name": "control_app_ui",
        "description": (
            "Naviga e interagisce autonomamente dentro qualsiasi applicazione del Mac e del sistema operativo: "
            "cerca un contatto su WhatsApp Desktop in modo SICURO fermandosi sulla lista risultati se possono esserci omonimi ('whatsapp_search'), "
            "prepara un messaggio nella chat esatta di WhatsApp SENZA inviarlo finché l'utente non conferma ('whatsapp_chat' con confirmed=false), "
            "invia il messaggio già preparato su WhatsApp SOLO dopo conferma esplicita dell'utente ('whatsapp_send' con confirmed=true), "
            "apre file o progetti in VS Code ('open_in_vscode'), LEGGE IN TEMPO REALE il file aperto davanti a David su VS Code salvando eventuali modifiche non salvate, controllando la sintassi SQL/PHP/Laravel/React/JS/Python e confrontandolo con l'eventuale lavagna affiancata ('read_vscode_active'), "
            "SCRIVE UN ESEMPIO VERIFICATO SU UNA FINESTRA VS CODE AFFIANCATA (destra = lavagna di Jarvis '_jarvis', sinistra = file di David MAI sovrascritto, con blocco automatico anti-errori prima di mostrarlo: 'vscode_side_board'), "
            "apre il confronto visivo rosso/verde tra il file di David e la lavagna di Jarvis ('vscode_diff_board'), "
            "scrive testo nella finestra attiva ('type_text'), preme scorciatoie da tastiera universali "
            "come Cmd+Z per annullare/tornare indietro, Cmd+S per salvare, Cmd+F per cercare, Cmd+W per chiudere finestra ('press_shortcut'), "
            "ispeziona i menu e i pulsanti della finestra attiva ('inspect_app_window') o clicca una voce di menu o pulsante di un'app ('click_menu', 'click_button')."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {
                    "type": "STRING",
                    "description": (
                        "Una tra: 'read_vscode_active', 'vscode_side_board', 'vscode_diff_board', 'open_in_vscode', "
                        "'whatsapp_search', 'whatsapp_chat', 'whatsapp_send', "
                        "'type_text', 'press_shortcut', 'inspect_app_window', 'click_menu', 'click_button'."
                    ),
                },
                "app_name": {
                    "type": "STRING",
                    "description": "Nome dell'app su cui agire (es. 'WhatsApp', 'Visual Studio Code', 'Finder', 'Notes', 'Safari').",
                },
                "target": {
                    "type": "STRING",
                    "description": (
                        "Nome del contatto su WhatsApp (es. 'Elisa' per whatsapp_search, oppure nome esatto/chat aperta per whatsapp_chat), "
                        "percorso file/cartella per VS Code, nome della scorciatoia ('undo', 'redo', 'save', 'new_file', 'find', 'close_window', 'enter', 'escape', 'cmd+z'), "
                        "oppure nome del pulsante/voce di menu."
                    ),
                },
                "menu_name": {
                    "type": "STRING",
                    "description": "Nome del menu in alto (es. 'File', 'Modifica', 'Visualizza') per 'click_menu'.",
                },
                "text": {
                    "type": "STRING",
                    "description": "Testo da scrivere nell'app o messaggio da preparare nella chat di WhatsApp (non viene mai inviato senza conferma).",
                },
                "confirmed": {
                    "type": "BOOLEAN",
                    "description": "OBBLIGATORIO per inviare davvero su WhatsApp ('whatsapp_send'): passa true SOLO DOPO che l'utente ha controllato il contatto e il testo e ha risposto esplicitamente 'sì, invia'.",
                },
                "human_typing": {
                    "type": "BOOLEAN",
                    "description": "Per 'type_text': se true, digita il testo lentamente carattere per carattere a velocità umana invece di incollarlo istantaneamente.",
                },
            },
            "required": ["action"],
        },
    },
    {
        "name": "control_mouse",
        "description": (
            "Muove fisicamente il cursore del mouse sullo schermo del Mac per indicare elementi all'utente ('point_to'), "
            "spostare il cursore ('move'), cliccare ('click', 'double_click', 'right_click'), trascinare ('drag'), "
            "leggere risoluzione schermo e stato permessi ('get_screen_info'), oppure DISEGNARE A MANO LIBERA su una web app "
            "di disegno / canvas ('draw_strokes' con coordinate personalizzate o forme pronte come 'house', 'star', 'heart', 'smiley', 'circle', 'square', 'triangle', 'arrow'). "
            "Usa coordinate normalizzate 0..1000 (x=0 sinistra, x=1000 destra, y=0 alto, y=1000 basso; es. centro schermo = 500,500) "
            "oppure coord_space='pixels'. Prima di indicare o disegnare su un punto preciso, usa 'see_screen' per vedere esattamente dove si trova l'area!"
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {
                    "type": "STRING",
                    "description": (
                        "Una tra: 'get_screen_info', 'point_to', 'move', 'click', 'double_click', "
                        "'right_click', 'drag', 'draw_strokes'."
                    ),
                },
                "x": {
                    "type": "NUMBER",
                    "description": "Coordinata X di partenza o punto bersaglio (0..1000 se normalized, oppure pixel).",
                },
                "y": {
                    "type": "NUMBER",
                    "description": "Coordinata Y di partenza o punto bersaglio (0..1000 se normalized, oppure pixel).",
                },
                "to_x": {
                    "type": "NUMBER",
                    "description": "Coordinata X di destinazione (per 'drag').",
                },
                "to_y": {
                    "type": "NUMBER",
                    "description": "Coordinata Y di destinazione (per 'drag').",
                },
                "coord_space": {
                    "type": "STRING",
                    "description": "'normalized' (0..1000, default consigliato dopo see_screen) oppure 'pixels'.",
                },
                "shape": {
                    "type": "STRING",
                    "description": "Per 'draw_strokes': forma rapida opzionale ('circle', 'square', 'triangle', 'star', 'heart', 'house', 'smiley', 'arrow').",
                },
                "size": {
                    "type": "NUMBER",
                    "description": "Dimensione della forma in unità normalized 0..1000 (default 220).",
                },
                "strokes": {
                    "type": "ARRAY",
                    "description": (
                        "Per 'draw_strokes' a mano libera: lista di tratti (polilinee), ciascuno una lista di punti [x, y] in 0..1000. "
                        "Es: [[[400,400],[600,400],[500,250],[400,400]]] disegna un triangolo."
                    ),
                    "items": {
                        "type": "ARRAY",
                        "items": {
                            "type": "ARRAY",
                            "items": {"type": "NUMBER"},
                        },
                    },
                },
            },
            "required": ["action"],
        },
    },
    {
        "name": "run_dev_command",
        "description": (
            "Esegue comandi di sviluppo sicuri sul MacBook Pro per testare ed eseguire codice scritto da J.A.R.V.I.S. "
            "(es. 'python3 script.py', 'node index.js', 'python3 -m unittest', 'npm test', 'npm run build', 'git status', 'git diff'). "
            "Usa sempre questo strumento dopo aver scritto o modificato codice per verificare che giri senza errori. "
            "Comandi distruttivi (rm, sudo, shutdown, ecc.) sono bloccati."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "command": {
                    "type": "STRING",
                    "description": "Comando da eseguire (es. 'python3 app.py', 'node test.js', 'git status').",
                },
                "folder": {
                    "type": "STRING",
                    "description": "Cartella di lavoro (es. 'Desktop/prova di scrittura', 'Desktop/cv-nextjs', 'Desktop').",
                },
            },
            "required": ["command"],
        },
    },
    {
        "name": "get_infrastructure_status",
        "description": (
            "Verifica in tempo reale lo stato reale di tutta la tua struttura: se il Mac mini (il tuo Cervello 24/7) "
            "è online, se il MacBook Pro di David (le tue Braccia Operative sul tunnel SSH :8771) è ACCESO o SPENTO/IN STOP, "
            "la batteria e il disco del MacBook Pro, i giorni rimasti sul tunnel PageKite e quali agenti sono attivi in questo istante. "
            "Usala SEMPRE quando l'utente chiede se il MacBook Pro o il Mac mini sono accesi/spenti, dove giri o come funziona la tua architettura."
        ),
        "parameters": {"type": "OBJECT", "properties": {}},
    },
    {
        "name": "manage_science_boinc",
        "description": (
            "Controlla in tempo reale o gestisce il software di calcolo scientifico distribuito BOINC installato sul Mac mini "
            "(PrimeGrid, Science United, Rosetta@home, ecc.). Restituisce stato live (in calcolo/pausa/attesa), "
            "pacchetto attivo con percentuale di avanzamento, tempo CPU lavorato, ultimo checkpoint, tempo stimato rimanente, "
            "numero di calcoli completati e in coda, crediti guadagnati, MB scaricati/inviati, uso CPU/RAM del Mac mini "
            "e link alla dashboard web (/science). "
            "Usala SEMPRE quando l'utente chiede a che punto è BOINC, quanti calcoli ha fatto, quanto ha scaricato o lavorato, "
            "o se chiede di metterlo in pausa, farlo ripartire o sincronizzarlo."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {
                    "type": "STRING",
                    "description": "Azione: 'status' (default, legge stato e statistiche live), 'pause' (mette in pausa BOINC), 'resume' (riprende il calcolo), 'sync' (sincronizza progetti), 'turbo' (forza subito 2 core al 100%), 'day' (forza subito 1 core al 50%), 'auto' (ripristina fascia oraria automatica 00:00-07:00 Turbo / 07:00-00:00 Giorno).",
                },
            },
        },
    },
    {
        "name": "manage_autonomous_study",
        "description": (
            "Consulta o avvia il Diario di Studio Autonomo di J.A.R.V.I.S. sul Mac mini (auto-apprendimento notturno alle 03:00, "
            "Sonno REM e Briefing Mattutino alle 06:45, visibile anche su /study). "
            "Usala SEMPRE quando David ti chiede cosa hai studiato stanotte/da solo, qual è il briefing di stamattina, "
            "di cercare nei tuoi appunti di studio autonomo, di fare subito una sessione di studio autonomo o di mettere in pausa lo studio notturno."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {
                    "type": "STRING",
                    "description": "Una tra: 'status' (ultime schede studiate, ultimo briefing, Sonno REM e budget API), 'search' (cerca nei tuoi appunti auto-appresi usando 'query'), 'briefing' (legge il Briefing del Mattino pronto o ne genera uno se richiesto), 'study_now' (avvia subito 1 sessione di studio autonomo; 'topic' facoltativo, se vuoto scegli tu da solo!), 'set_quota' (imposta la % di quota Lite da usare, es. pct=100 con tonight_only=true per usare tutto stanotte, sbloccando più aree tematiche!), 'pause' / 'resume' (attiva o sospende lo studio notturno).",
                },
                "query": {
                    "type": "STRING",
                    "description": "Parola chiave per action='search'.",
                },
                "topic": {
                    "type": "STRING",
                    "description": "Argomento facoltativo per action='study_now' (lascia vuoto per scelta 100% autonoma).",
                },
                "pct": {
                    "type": "INTEGER",
                    "description": "Percentuale quota Lite (5-100) per action='set_quota'.",
                },
                "tonight_only": {
                    "type": "BOOLEAN",
                    "description": "Se true per action='set_quota', vale solo per stanotte e alle 09:00 torna al default.",
                },
            },
        },
    },
    {
        "name": "manage_custom_tools",
        "description": (
            "Fabbrica di Tool & Auto-Apprendimento Permanente di J.A.R.V.I.S. (Opzione A — Autonomia Ibrida). "
            "USALA ogniqualvolta l'utente chiede un'operazione software/file/dati/PDF/immagini/audio/CSV/automazione "
            "che NESSUNO degli altri strumenti nativi sa fare! "
            "Azioni: "
            "'forge_and_run' (progetta, scrive il codice Python, verifica sicurezza AST, testa in sandbox isolata con "
            "auto-riparazione fino a 3 tentativi, salva il nuovo tool in modo permanente e — se sicuro in sola lettura/"
            "creazione nuovi file — lo esegue SUBITO; se modifica/sposta/cancella file esistenti, si ferma e chiede "
            "conferma all'utente), "
            "'create_tool' (crea e registra il tool senza eseguirlo subito), "
            "'approve_and_run' (approva permanentemente ed esegue un tool in attesa di conferma dopo che l'utente ha detto sì, con confirmed=true), "
            "'run_tool' (esegue un tool personalizzato già salvato), "
            "'list_tools' (elenca tutte le competenze personalizzate già apprese), "
            "'inspect_tool' (mostra codice e dettagli di un tool), "
            "'update_tool' / 'repair_tool' (migliora o ripara automaticamente un tool salvando il backup della versione precedente), "
            "'rollback_tool' (ripristina la versione precedente di un tool), "
            "'delete_tool' (elimina un tool previa conferma confirmed=true), "
            "'job_status' (controlla lo stato di una creazione tool in background)."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {
                    "type": "STRING",
                    "description": (
                        "Una tra: 'forge_and_run', 'create_tool', 'approve_and_run', 'run_tool', "
                        "'list_tools', 'inspect_tool', 'update_tool', 'repair_tool', 'rollback_tool', "
                        "'delete_tool', 'job_status'."
                    ),
                },
                "name": {
                    "type": "STRING",
                    "description": "Nome breve snake_case del tool (es. 'convert_heic_to_jpg', 'merge_pdfs', 'analyze_csv').",
                },
                "goal": {
                    "type": "STRING",
                    "description": (
                        "Per 'forge_and_run', 'create_tool', 'update_tool': descrizione precisa e completa di cosa deve "
                        "fare il nuovo strumento, quali input accetta e quale risultato deve produrre."
                    ),
                },
                "run_args": {
                    "type": "OBJECT",
                    "description": (
                        "Dizionario JSON di argomenti reali con cui eseguire il tool subito dopo la creazione "
                        "(per 'forge_and_run', 'run_tool', 'approve_and_run', es. {'folder': 'Desktop/vacanze'})."
                    ),
                },
                "error_context": {
                    "type": "STRING",
                    "description": "Per 'repair_tool': errore o comportamento anomalo da correggere.",
                },
                "confirmed": {
                    "type": "BOOLEAN",
                    "description": "Passa true SOLO dopo conferma esplicita dell'utente per 'approve_and_run' o 'delete_tool'.",
                },
                "job_id": {
                    "type": "STRING",
                    "description": "Opzionale per 'job_status'.",
                },
            },
            "required": ["action"],
        },
    },
    {
        "name": "trigger_jarvis_backup",
        "description": (
            "Avvia su richiesta dell'utente il backup cifrato di J.A.R.V.I.S. (Google Drive / snapshot database)."
        ),
        "parameters": {"type": "OBJECT", "properties": {}},
    },
]


def _clip(text, limit=MAX_TOOL_TEXT):
    text = str(text)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _http_json(url, timeout=HTTP_TIMEOUT):
    request = urllib.request.Request(
        url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"}
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read(512 * 1024).decode("utf-8", errors="replace"))


def get_weather(city):
    city = (city or "").strip()[:80]
    if not city:
        return {"error": "Città mancante."}
    try:
        geo = _http_json(
            "https://geocoding-api.open-meteo.com/v1/search?"
            + urllib.parse.urlencode({"name": city, "count": 1, "language": "it", "format": "json"})
        )
        places = geo.get("results") or []
        if not places:
            return {"error": "Città non trovata: " + city}
        place = places[0]
        forecast = _http_json(
            "https://api.open-meteo.com/v1/forecast?"
            + urllib.parse.urlencode(
                {
                    "latitude": place["latitude"],
                    "longitude": place["longitude"],
                    "current": "temperature_2m,apparent_temperature,relative_humidity_2m,"
                    "weather_code,wind_speed_10m",
                    "daily": "weather_code,temperature_2m_max,temperature_2m_min,"
                    "precipitation_probability_max",
                    "timezone": "auto",
                    "forecast_days": 3,
                }
            )
        )
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, KeyError) as error:
        return {"error": "Servizio meteo non raggiungibile (" + type(error).__name__ + ")."}
    current = forecast.get("current") or {}
    daily = forecast.get("daily") or {}
    days = []
    for index, day in enumerate(daily.get("time") or []):
        try:
            days.append(
                {
                    "data": day,
                    "condizioni": WEATHER_CODES.get(daily["weather_code"][index], "n.d."),
                    "minima_c": daily["temperature_2m_min"][index],
                    "massima_c": daily["temperature_2m_max"][index],
                    "probabilita_pioggia_percento": daily["precipitation_probability_max"][index],
                }
            )
        except (KeyError, IndexError, TypeError):
            continue
    return {
        "luogo": ", ".join(
            part for part in (place.get("name"), place.get("admin1"), place.get("country")) if part
        ),
        "adesso": {
            "condizioni": WEATHER_CODES.get(current.get("weather_code"), "n.d."),
            "temperatura_c": current.get("temperature_2m"),
            "percepita_c": current.get("apparent_temperature"),
            "umidita_percento": current.get("relative_humidity_2m"),
            "vento_kmh": current.get("wind_speed_10m"),
        },
        "prossimi_giorni": days,
        "fonte": "Open-Meteo",
    }


def search_wikipedia(query):
    query = (query or "").strip()[:200]
    if not query:
        return {"error": "Ricerca vuota."}
    try:
        data = _http_json(
            "https://it.wikipedia.org/w/api.php?"
            + urllib.parse.urlencode(
                {
                    "action": "query",
                    "generator": "search",
                    "gsrsearch": query,
                    "gsrlimit": 3,
                    "prop": "extracts",
                    "exintro": 1,
                    "explaintext": 1,
                    "exchars": 700,
                    "exlimit": 3,
                    "format": "json",
                    "formatversion": 2,
                }
            )
        )
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as error:
        return {"error": "Wikipedia non raggiungibile (" + type(error).__name__ + ")."}
    pages = sorted(
        (data.get("query") or {}).get("pages") or [], key=lambda page: page.get("index", 99)
    )
    results = [
        {"titolo": page.get("title"), "estratto": _clip(page.get("extract") or "", 700)}
        for page in pages
        if page.get("extract")
    ]
    if not results:
        return {"risultati": [], "nota": "Nessun risultato su Wikipedia."}
    return {"risultati": results, "fonte": "it.wikipedia.org"}


def _clean_news_query(raw_query):
    q = (raw_query or "").strip()
    if not q:
        return "notizie Italia"
    teams = [
        "fiorentina", "juventus", "juve", "milan", "inter", "napoli", "roma",
        "lazio", "atalanta", "bologna", "torino", "como", "monza", "empoli",
        "parma", "cagliari", "verona", "genoa", "lecce", "venezia", "udinese",
    ]
    q_lower = q.lower()
    matched_teams = [t for t in teams if re.search(r"\b" + t + r"\b", q_lower)]
    if matched_teams:
        t0 = matched_teams[0].capitalize()
        if len(matched_teams) > 1:
            return f"{t0} {matched_teams[1].capitalize()}"
        return t0

    filler_patterns = [
        r"\b\d{1,2}\s+(?:gennaio|febbraio|marzo|aprile|maggio|giugno|luglio|agosto|settembre|ottobre|novembre|dicembre)(?:\s+\d{4})?\b",
        r"\b\d{4}[-/]\d{2}[-/]\d{2}\b",
        r"\b\d{4}\b",
        r"\b(?:prossima\s+partita|calendario\s+completo|a\s+che\s+ora|quando\s+gioca|orario\s+partita)\b",
    ]
    cleaned = q
    for pat in filler_patterns:
        cleaned = re.sub(pat, "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned if len(cleaned) >= 3 else q


def _fetch_google_news_rss(search_term):
    url = (
        "https://news.google.com/rss/search?"
        + urllib.parse.urlencode({"q": search_term, "hl": "it", "gl": "IT", "ceid": "IT:it"})
    )
    request = urllib.request.Request(
        url, headers={"User-Agent": USER_AGENT, "Accept": "application/rss+xml, text/xml"}
    )
    with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT) as response:
        xml_bytes = response.read(512 * 1024)
    root = ET.fromstring(xml_bytes)
    items = []
    for item in root.findall("./channel/item")[:8]:
        title = (item.findtext("title") or "").strip()
        pub_date = (item.findtext("pubDate") or "").strip()
        source_el = item.find("source")
        source = (source_el.text if source_el is not None and source_el.text else "").strip()
        desc = (item.findtext("description") or "").strip()
        desc_clean = re.sub(r"<[^>]+>", " ", desc).strip()
        desc_clean = re.sub(r"\s+", " ", desc_clean)
        if title:
            entry = {
                "titolo": _clip(title, 240),
                "data": _clip(pub_date, 60),
                "fonte": _clip(source, 80),
            }
            if desc_clean and desc_clean != title:
                entry["estratto"] = _clip(desc_clean, 220)
            items.append(entry)
    return items


def get_news_and_sports(query):
    """Recupera notizie aggiornate da Google News RSS (solo stdlib, nessuna chiave)."""
    raw_query = (query or "").strip()[:160]
    cleaned_query = _clean_news_query(raw_query)

    try:
        items = _fetch_google_news_rss(cleaned_query)
        effective_query = cleaned_query
        if not items and cleaned_query != raw_query and raw_query:
            items = _fetch_google_news_rss(raw_query)
            effective_query = raw_query
        elif not items and raw_query:
            items = _fetch_google_news_rss(cleaned_query)
            effective_query = cleaned_query
    except (urllib.error.URLError, TimeoutError, OSError, ET.ParseError, ValueError) as error:
        return {"error": "Servizio notizie non raggiungibile (" + type(error).__name__ + ")."}

    if not items:
        return {
            "argomento": raw_query or cleaned_query,
            "notizie": [],
            "nota": "Nessuna notizia recente trovata.",
        }

    sintesi_sportiva = []
    score_pattern = re.compile(
        r"\b([A-Za-zÀ-ÿ]+(?:\s+[A-Za-zÀ-ÿ]+)?)\s*[-–]\s*([A-Za-zÀ-ÿ]+(?:\s+[A-Za-zÀ-ÿ]+)?)\s*[:\s]*(\d+)\s*[-–]\s*(\d+)\b"
    )
    schedule_pattern = re.compile(
        r"\b(?:alle|ore)\s+(\d{1,2}(?::\d{2})?)\s+([A-Za-zÀ-ÿ]+(?:\s*[-–]\s*[A-Za-zÀ-ÿ]+)?)\b",
        re.IGNORECASE,
    )

    for it in items:
        titolo = it.get("titolo", "")
        m_score = score_pattern.search(titolo)
        if m_score:
            t1, t2, s1, s2 = m_score.groups()
            sintesi = f"Risultato rilevato: {t1.strip()} - {t2.strip()} {s1}-{s2}"
            if sintesi not in sintesi_sportiva:
                sintesi_sportiva.append(sintesi)
        m_sched = schedule_pattern.search(titolo)
        if m_sched:
            orario, match_name = m_sched.groups()
            sintesi = f"Partita programmata: {match_name.strip()} alle ore {orario}"
            if sintesi not in sintesi_sportiva:
                sintesi_sportiva.append(sintesi)

    res = {
        "argomento": effective_query,
        "notizie": items[:6],
        "fonte": "Google News RSS (IT)",
    }
    if sintesi_sportiva:
        res["dettagli_sportivi_rilevati"] = sintesi_sportiva[:2]
    return res


def _format_duration(seconds):
    seconds = int(seconds)
    days, rest = divmod(seconds, 86400)
    hours, rest = divmod(rest, 3600)
    minutes = rest // 60
    return f"{days}g {hours}h {minutes}m" if days else f"{hours}h {minutes}m"


def get_system_health(db_path=None):
    info = {"server_attivo_da": _format_duration(time.time() - STARTED_AT)}
    try:
        load = os.getloadavg()
        info["carico_cpu_1_5_15_min"] = [round(value, 2) for value in load]
    except (OSError, AttributeError):
        pass
    try:
        usage = shutil.disk_usage(str(Path.home()))
        info["disco_libero_gb"] = round(usage.free / 1e9, 1)
        info["disco_totale_gb"] = round(usage.total / 1e9, 1)
    except OSError:
        pass
    if db_path:
        try:
            info["database_mb"] = round(Path(db_path).stat().st_size / 1e6, 2)
        except OSError:
            pass
    if sys.platform == "darwin":
        try:
            boot = subprocess.run(
                ["sysctl", "-n", "kern.boottime"], capture_output=True, text=True, timeout=3
            ).stdout
            marker = "sec = "
            if marker in boot:
                boot_time = int(boot.split(marker)[1].split(",")[0])
                info["computer_acceso_da"] = _format_duration(time.time() - boot_time)
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    return info


def _decode_pdf_literal(raw_str):
    """Decodifica una stringa letterale PDF (...) gestendo escape e ottali."""
    out = []
    i = 0
    n = len(raw_str)
    while i < n:
        ch = raw_str[i]
        if ch == "\\" and i + 1 < n:
            nxt = raw_str[i + 1]
            if nxt in "01234567":
                oct_digits = nxt
                j = i + 2
                while j < n and j < i + 4 and raw_str[j] in "01234567":
                    oct_digits += raw_str[j]
                    j += 1
                out.append(chr(int(oct_digits, 8)))
                i = j
                continue
            mapping = {"n": "\n", "r": "\r", "t": "\t", "b": "\b", "f": "\f", "(": "(", ")": ")", "\\": "\\"}
            out.append(mapping.get(nxt, nxt))
            i += 2
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def extract_pdf_text_local(pdf_bytes, max_chars=25000):
    """Estrae il testo in locale da un file PDF usando solo la libreria standard Python (zlib + regex),
    senza inviare nulla su Internet. Supporta flussi compressi FlateDecode e operatori Tj/TJ."""
    if not isinstance(pdf_bytes, (bytes, bytearray)) or not pdf_bytes.startswith(b"%PDF"):
        return ""

    stream_pattern = re.compile(rb"stream[\r\n]+(.*?)[\r\n]+endstream", re.DOTALL)
    bt_pattern = re.compile(r"BT\s+(.*?)\s+ET", re.DOTALL)
    str_token_re = re.compile(r"\((?:\\.|[^\\()])*\)|<[0-9A-Fa-f\s]+>")

    chunks = []
    for match in stream_pattern.finditer(pdf_bytes):
        raw_stream = match.group(1)
        decoded = None
        for wbits in (zlib.MAX_WBITS, -zlib.MAX_WBITS):
            try:
                decoded = zlib.decompress(raw_stream, wbits)
                break
            except Exception:
                continue
        if decoded is None:
            decoded = raw_stream
        text_stream = decoded.decode("latin-1", errors="ignore")
        if "BT" not in text_stream and "Tj" not in text_stream and "TJ" not in text_stream:
            continue
        blocks = bt_pattern.findall(text_stream) or [text_stream]
        for block in blocks:
            line_parts = []
            for tok in str_token_re.findall(block):
                if tok.startswith("(") and tok.endswith(")"):
                    val = _decode_pdf_literal(tok[1:-1])
                    if val.startswith("\xfe\xff"):
                        try:
                            val = val.encode("latin-1")[2:].decode("utf-16-be", errors="ignore")
                        except Exception:
                            pass
                    line_parts.append(val)
                elif tok.startswith("<") and tok.endswith(">"):
                    hex_str = re.sub(r"\s+", "", tok[1:-1])
                    if len(hex_str) >= 4 and len(hex_str) % 2 == 0:
                        try:
                            raw_hex = bytes.fromhex(hex_str)
                            if raw_hex.startswith(b"\xfe\xff"):
                                line_parts.append(raw_hex[2:].decode("utf-16-be", errors="ignore"))
                            else:
                                decoded_hex = raw_hex.decode("latin-1", errors="ignore")
                                if any(c.isalpha() for c in decoded_hex):
                                    line_parts.append(decoded_hex)
                        except Exception:
                            pass
            if line_parts:
                joined = "".join(line_parts)
                joined = re.sub(r"\s+", " ", joined).strip()
                if joined:
                    chunks.append(joined)
        if sum(len(c) for c in chunks) >= max_chars:
            break

    result = "\n".join(chunks)
    result = re.sub(r"[^\S\n]+", " ", result).strip()
    return result[:max_chars]


def search_pdf_library(query="", db_path=None):
    """Legge la libreria locale dei PDF (pdf_library.json) salvata sul Mac mini."""
    if not db_path:
        return {"error": "Percorso archivio PDF non disponibile."}
    lib_path = Path(db_path).resolve().parent / "pdf_library.json"
    if not lib_path.is_file():
        return {"documenti": [], "nota": "Nessun documento PDF ancora caricato nella cassaforte locale."}
    try:
        data = json.loads(lib_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"error": "Impossibile leggere il catalogo PDF locale."}

    docs = data.get("documents") if isinstance(data, dict) else {}
    if not isinstance(docs, dict) or not docs:
        return {"documenti": [], "nota": "Nessun documento PDF presente nella cassaforte locale."}

    active_id = data.get("active_id")
    q = (query or "").strip().lower()
    words = [w for w in re.findall(r"[a-zA-ZÀ-ÿ0-9]{2,}", q) if w not in ("pdf", "file", "documento", "leggi", "dimmi", "cosa", "dice")]

    scored = []
    for doc_id, doc in docs.items():
        if not isinstance(doc, dict):
            continue
        fname = str(doc.get("filename") or "")
        summary = str(doc.get("summary") or "")
        text = str(doc.get("text") or "")
        haystack = f"{fname} {summary} {text}".lower()
        score = 0
        if doc_id == active_id:
            score += 5
        for w in words:
            if w in fname.lower():
                score += 10
            elif w in haystack:
                score += 3
        scored.append((score, doc.get("uploadedAt") or 0, doc_id, doc))

    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    results = []
    for _, _, doc_id, doc in scored[:3]:
        results.append(
            {
                "id": doc_id,
                "nome_file": doc.get("filename"),
                "attivo": doc_id == active_id,
                "riassunto": _clip(doc.get("summary") or "", 600),
                "contenuto_estratto": _clip(doc.get("text") or "", 1800),
            }
        )
    return {
        "totale_pdf_salvati": len(docs),
        "risultati": results,
    }


# Cache condivisa del token Tuya (il server è multithread: accesso protetto da lock).
_TUYA_TOKEN_LOCK = threading.Lock()
_TUYA_TOKEN_CACHE = {}
# Codici Tuya per token non valido/scaduto: si rinnova il token e si ritenta una volta.
TUYA_TOKEN_ERROR_CODES = {1010, 1011, 1012}


def control_smart_light(device="1", action="on", brightness=None):
    """Controlla le lampadine e dispositivi smart Tuya/Smart Life."""
    if os.environ.get("LOCALAPPDATA"):
        config_file = Path(os.environ["LOCALAPPDATA"]) / "Jarvis" / "tuya.json"
    else:
        config_file = Path.home() / "Library/Application Support/Jarvis/tuya.json"
    if not config_file.is_file():
        return {"error": "Configurazione smart home non trovata in tuya.json."}
    try:
        config = json.loads(config_file.read_text(encoding="utf-8"))
    except Exception as e:
        return {"error": f"Errore lettura configurazione tuya.json: {e}"}

    client_id = config.get("client_id")
    secret = config.get("secret")
    endpoint = config.get("endpoint", "https://openapi.tuyaeu.com")
    devices = config.get("devices", {})

    target_id = None
    dev_query = str(device).strip().lower().replace("luce", "").strip() or "1"
    for key, d in devices.items():
        if key.lower() == dev_query or str(d.get("name", "")).lower() == dev_query:
            target_id = d.get("id")
            break
        if key.lower() == str(device).strip().lower():
            target_id = d.get("id")
            break

    if not target_id:
        target_id = devices.get("1", {}).get("id") or "bf394ac764258718699v76"

    def _tuya_req(method, path, body_str="", access_token=""):
        t = str(int(time.time() * 1000))
        b_hash = hashlib.sha256(body_str.encode("utf-8") if body_str else b"").hexdigest()
        sign_str = f"{method}\n{b_hash}\n\n{path}"
        payload = f"{client_id}{access_token}{t}{sign_str}"
        sig = hmac.new(secret.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest().upper()
        hdrs = {
            "client_id": client_id,
            "sign": sig,
            "t": t,
            "sign_method": "HMAC-SHA256",
            "Content-Type": "application/json",
        }
        if access_token:
            hdrs["access_token"] = access_token
        req = urllib.request.Request(
            f"{endpoint}{path}",
            data=body_str.encode("utf-8") if body_str else None,
            headers=hdrs,
            method=method,
        )
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read().decode())

    def _get_token(force=False):
        """Riutilizza il token Tuya in cache (vale 2 ore) invece di chiederne uno a ogni comando."""
        with _TUYA_TOKEN_LOCK:
            cached = _TUYA_TOKEN_CACHE
            if (
                not force
                and cached.get("client_id") == client_id
                and cached.get("token")
                and time.time() < cached.get("expires_at", 0)
            ):
                return cached["token"], None
            token_res = _tuya_req("GET", "/v1.0/token?grant_type=1")
            if not token_res.get("success"):
                return None, f"Errore autenticazione Tuya: {token_res.get('msg')}"
            result = token_res["result"]
            lifetime = int(result.get("expire_time", 7200))
            _TUYA_TOKEN_CACHE.clear()
            _TUYA_TOKEN_CACHE.update({
                "client_id": client_id,
                "token": result["access_token"],
                # Rinnova con 5 minuti di margine prima della scadenza reale.
                "expires_at": time.time() + max(60, lifetime - 300),
            })
            return result["access_token"], None

    def _call(method, path, body_str=""):
        token, err = _get_token()
        if err:
            return {"success": False, "msg": err}
        res = _tuya_req(method, path, body_str=body_str, access_token=token)
        if not res.get("success") and res.get("code") in TUYA_TOKEN_ERROR_CODES:
            token, err = _get_token(force=True)
            if err:
                return {"success": False, "msg": err}
            res = _tuya_req(method, path, body_str=body_str, access_token=token)
        return res

    try:
        act = str(action).strip().lower()
        if act in ("status", "stato"):
            st = _call("GET", f"/v1.0/devices/{target_id}/status")
            if not st.get("success"):
                return {"error": st.get("msg", "Stato non disponibile")}
            return {"device": "1", "status": st.get("result", [])}

        commands = []
        is_off = act in ("off", "spegni", "false", "0", "disattiva")
        is_on = not is_off
        commands.append({"code": "switch_led", "value": is_on})

        if is_on and brightness is not None:
            try:
                b_val = max(10, min(1000, int(int(brightness) * 10)))
                commands.append({"code": "bright_value_v2", "value": b_val})
            except Exception:
                pass

        cmd_payload = json.dumps({"commands": commands})
        res = _call("POST", f"/v1.0/devices/{target_id}/commands", body_str=cmd_payload)
        if res.get("success"):
            return {"ok": True, "device": str(device), "state": "accesa" if is_on else "spenta"}
        return {"error": res.get("msg", "Comando non riuscito")}
    except Exception as e:
        return {"error": f"Errore di rete con la luce: {e}"}


# ==============================================================================
# AGENTI OPERATIVI LOCALI macOS (App, Browser Live, Vision, Produttività, Media, File)
# ==============================================================================
def _as_escape(s):
    return str(s or "").replace("\\", "\\\\").replace('"', '\\"').replace("\r", " ").replace("\n", " ")


def _run_osascript(script, timeout=12):
    try:
        proc = subprocess.run(
            ["osascript", "-e", script],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        if proc.returncode == 0:
            return True, proc.stdout.strip()
        return False, (proc.stderr or proc.stdout).strip()
    except subprocess.TimeoutExpired:
        return False, "Timeout durante l'esecuzione del comando macOS."
    except Exception as e:
        return False, str(e)


def _normalize_app_name(name):
    clean = (name or "").strip()
    return APP_ALIASES.get(clean.lower(), clean)


def _activate_and_unminimize_app(target):
    """Apre l'app, la tira fuori dal Dock se era ridotta a icona e la porta davvero in primo piano."""
    t_esc = _as_escape(target)
    subprocess.run(["open", "-a", target], capture_output=True, text=True, timeout=8)
    script = (
        f'tell application "{t_esc}"\n'
        '  reopen\n'
        '  activate\n'
        'end tell\n'
        'delay 0.25\n'
        'tell application "System Events"\n'
        '  try\n'
        f'    tell process "{t_esc}"\n'
        '      set visible to true\n'
        '      set frontmost to true\n'
        '      repeat with w in windows\n'
        '        try\n'
        '          if value of attribute "AXMinimized" of w is true then\n'
        '            set value of attribute "AXMinimized" of w to false\n'
        '          end if\n'
        '        end try\n'
        '      end repeat\n'
        '      try\n'
        '        perform action "AXRaise" of window 1\n'
        '      end try\n'
        '    end tell\n'
        '  end try\n'
        'end tell\n'
        'return "ok"'
    )
    return _run_osascript(script, timeout=10)


def manage_app(action, app_name=""):
    action = (action or "").strip().lower()
    target = _normalize_app_name(app_name)

    if action == "list_open":
        ok, out = _run_osascript(
            'tell application "System Events" to get name of every process whose background only is false'
        )
        if not ok:
            return {"ok": False, "error": out}
        apps = [a.strip() for a in out.split(",") if a.strip()]
        return {"ok": True, "open_apps": apps, "summary": f"App aperte ({len(apps)}): {', '.join(apps)}"}

    if not target:
        return {"ok": False, "error": "Specifica il nome dell'applicazione."}

    if action in ("open", "focus"):
        try:
            proc = subprocess.run(["open", "-a", target], capture_output=True, text=True, timeout=8)
            if proc.returncode != 0:
                return {"ok": False, "error": f"Non ho trovato l'app '{target}': {proc.stderr.strip()}"}
            _activate_and_unminimize_app(target)
            msg = f"Ho aperto e portato {target} in primo piano." if action == "open" else f"Ho portato {target} in primo piano (riaprendola anche se era nel Dock)."
            return {"ok": True, "action": action, "app": target, "message": msg}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    if action in ("close", "quit"):
        # MAI fare 'quit' su Finder su macOS: altrimenti spariscono tutte le icone dalla Scrivania!
        # Chiudiamo solo le finestre aperte del Finder.
        if target.lower() == "finder":
            ok, out = _run_osascript('tell application "Finder" to close every window')
            if ok:
                return {"ok": True, "action": "close", "app": "Finder", "message": "Ho chiuso tutte le finestre del Finder (lasciando la Scrivania attiva)."}
            return {"ok": False, "error": f"Impossibile chiudere le finestre del Finder: {out}"}
        ok, out = _run_osascript(f'tell application "{_as_escape(target)}" to quit')
        if ok:
            return {"ok": True, "action": "close", "app": target, "message": f"Ho chiuso {target}."}
        return {"ok": False, "error": f"Impossibile chiudere {target}: {out}"}

    return {"ok": False, "error": f"Azione app non riconosciuta: {action}"}


def _detect_running_browser(preferred=""):
    pref = (preferred or "").strip().lower()
    if "safari" in pref:
        return "Safari"
    if "chrome" in pref:
        return "Google Chrome"

    ok, out = _run_osascript(
        'tell application "System Events" to get name of every process whose background only is false'
    )
    running = out if ok else ""
    if "Google Chrome" in running:
        return "Google Chrome"
    if "Safari" in running:
        return "Safari"
    return "Google Chrome"


class _SimpleHTMLTextExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self._skip = False
        self.chunks = []
        self.links = []
        self._cur_href = None
        self._cur_link_text = []

    def handle_starttag(self, tag, attrs):
        t = tag.lower()
        if t in ("script", "style", "noscript", "svg"):
            self._skip = True
        if t == "a":
            attr_d = dict(attrs)
            self._cur_href = attr_d.get("href") or ""
            self._cur_link_text = []

    def handle_endtag(self, tag):
        t = tag.lower()
        if t in ("script", "style", "noscript", "svg"):
            self._skip = False
        if t == "a" and self._cur_href is not None:
            label = " ".join("".join(self._cur_link_text).split())[:80]
            if label and self._cur_href and not self._cur_href.startswith("javascript:"):
                self.links.append({"text": label, "href": self._cur_href[:160]})
            self._cur_href = None
            self._cur_link_text = []

    def handle_data(self, data):
        if self._skip:
            return
        s = " ".join(data.split())
        if s:
            self.chunks.append(s)
            if self._cur_href is not None:
                self._cur_link_text.append(s)


def _fetch_url_fallback_text(url):
    try:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"},
        )
        with urllib.request.urlopen(req, timeout=8) as resp:
            html = resp.read(300_000).decode("utf-8", errors="ignore")
        parser = _SimpleHTMLTextExtractor()
        parser.feed(html)
        text = " ".join(parser.chunks)[:3500]
        return {"text_excerpt": text, "links": parser.links[:35], "source": "http_fallback"}
    except Exception as e:
        return {"text_excerpt": "", "links": [], "source": f"fallback_error: {e}"}


def _is_jarvis_self_url(url):
    low = (url or "").lower()
    return any(marker in low for marker in JARVIS_SELF_TAB_MARKERS)


def _get_browser_tabs(browser):
    """Elenca tutte le schede aperte in Chrome o Safari con finestra, indice, titolo e URL."""
    if browser == "Google Chrome":
        script = r'''
        tell application "Google Chrome"
            if (count of windows) = 0 then return ""
            set outText to ""
            set wIdx to 0
            repeat with w in windows
                set wIdx to wIdx + 1
                set tIdx to 0
                set actIdx to active tab index of w
                repeat with t in tabs of w
                    set tIdx to tIdx + 1
                    set isAct to "0"
                    if (wIdx = 1 and tIdx = actIdx) then set isAct to "1"
                    set outText to outText & wIdx & "|||" & tIdx & "|||" & isAct & "|||" & (title of t) & "|||" & (URL of t) & linefeed
                end repeat
            end repeat
            return outText
        end tell
        '''
    else:
        script = r'''
        tell application "Safari"
            if (count of windows) = 0 then return ""
            set outText to ""
            set wIdx to 0
            repeat with w in windows
                set wIdx to wIdx + 1
                set tIdx to 0
                set curTab to current tab of w
                repeat with t in tabs of w
                    set tIdx to tIdx + 1
                    set isAct to "0"
                    if (wIdx = 1 and t = curTab) then set isAct to "1"
                    set outText to outText & wIdx & "|||" & tIdx & "|||" & isAct & "|||" & (name of t) & "|||" & (URL of t) & linefeed
                end repeat
            end repeat
            return outText
        end tell
        '''
    ok, out = _run_osascript(script, timeout=8)
    tabs = []
    if not ok or not out:
        return tabs
    for line in out.splitlines():
        parts = line.split("|||")
        if len(parts) >= 5:
            tabs.append({
                "window": int(parts[0]),
                "tab": int(parts[1]),
                "active": parts[2] == "1",
                "title": parts[3].strip(),
                "url": parts[4].strip(),
            })
    return tabs


def _pick_target_tab(browser, query=""):
    """Seleziona la scheda bersaglio escludendo sempre le schede di J.A.R.V.I.S. stesso."""
    tabs = _get_browser_tabs(browser)
    if not tabs:
        return None
    if query:
        ql = query.lower()
        for t in tabs:
            if _is_jarvis_self_url(t["url"]):
                continue
            if ql in t["title"].lower() or ql in t["url"].lower():
                return t
    for t in tabs:
        if t["active"] and not _is_jarvis_self_url(t["url"]):
            return t
    real_tabs = [t for t in tabs if not _is_jarvis_self_url(t["url"])]
    return real_tabs[-1] if real_tabs else tabs[0]


def _execute_js_in_tab(browser, window_idx, tab_idx, js_code):
    escaped_js = _as_escape(js_code)
    if browser == "Google Chrome":
        script = f'tell application "Google Chrome" to execute tab {tab_idx} of window {window_idx} javascript "{escaped_js}"'
    else:
        script = f'tell application "Safari" to do JavaScript "{escaped_js}" in tab {tab_idx} of window {window_idx}'
    return _run_osascript(script, timeout=10)


def _navigate_browser_url(br, target_url, new_tab=False):
    """Naviga su target_url RIUSANDO la scheda attiva non-Jarvis per evitare l'accumulo di decine di tab.
    Apre una nuova scheda solo se new_tab=True o se non c'è nessuna scheda aperta."""
    if not new_tab:
        tab = _pick_target_tab(br)
        if tab and not _is_jarvis_self_url(tab.get("url", "")):
            u_esc = _as_escape(target_url)
            if br == "Google Chrome":
                script = (
                    'tell application "Google Chrome"\n'
                    '  activate\n'
                    f'  set index of window {tab["window"]} to 1\n'
                    f'  set active tab index of window 1 to {tab["tab"]}\n'
                    f'  set URL of tab {tab["tab"]} of window 1 to "{u_esc}"\n'
                    'end tell'
                )
            else:
                script = (
                    'tell application "Safari"\n'
                    '  activate\n'
                    f'  set index of window {tab["window"]} to 1\n'
                    f'  set current tab of window 1 to tab {tab["tab"]} of window 1\n'
                    f'  set URL of tab {tab["tab"]} of window 1 to "{u_esc}"\n'
                    'end tell'
                )
            ok, _ = _run_osascript(script, timeout=6)
            if ok:
                return True
    subprocess.run(["open", "-a", br, target_url], capture_output=True, timeout=8)
    return True


def manage_browser(action, browser="", url="", query="", direction="down", text="", new_tab=False):
    action = (action or "").strip().lower()
    br = _detect_running_browser(browser)

    if action == "open_url":
        target_url = (url or query or "").strip()
        if not target_url:
            return {"ok": False, "error": "URL mancante."}
        if not target_url.startswith(("http://", "https://")):
            if "." in target_url and " " not in target_url:
                target_url = "https://" + target_url
            else:
                target_url = "https://www.google.com/search?q=" + urllib.parse.quote_plus(target_url)

        blocked = check_red_zone(url=target_url)
        if blocked:
            return {"ok": False, "blocked_red_zone": True, "error": blocked}

        _navigate_browser_url(br, target_url, new_tab=bool(new_tab))
        return {"ok": True, "browser": br, "url": target_url, "message": f"Ho aperto {target_url} in {br} (riusando la scheda attiva)."}

    if action == "search_web":
        q = (query or url or text or "").strip()
        if not q:
            return {"ok": False, "error": "Termine di ricerca mancante."}
        # Se il modello passa direttamente un URL a search_web, naviga direttamente lì senza cercarlo su Google!
        if q.startswith(("http://", "https://")) and " " not in q:
            blocked = check_red_zone(url=q)
            if blocked:
                return {"ok": False, "blocked_red_zone": True, "error": blocked}
            _navigate_browser_url(br, q, new_tab=bool(new_tab))
            return {"ok": True, "browser": br, "url": q, "message": f"Ho aperto {q} in {br}."}
        search_url = "https://www.google.com/search?q=" + urllib.parse.quote_plus(q)
        _navigate_browser_url(br, search_url, new_tab=bool(new_tab))
        return {"ok": True, "browser": br, "url": search_url, "message": f"Ho aperto la ricerca '{q}' in {br} (riusando la scheda attiva)."}

    if action == "play_youtube":
        q = (query or text or url or "").strip()
        if not q:
            return {"ok": False, "error": "Specifica quale video cercare su YouTube."}
        search_url = "https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(q)
        video_url = search_url
        try:
            req = urllib.request.Request(
                search_url,
                headers={"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"},
            )
            with urllib.request.urlopen(req, timeout=6) as resp:
                yt_html = resp.read(450_000).decode("utf-8", errors="ignore")
            m = re.search(r'"videoId"\s*:\s*"([A-Za-z0-9_-]{11})"', yt_html)
            if m:
                video_url = f"https://www.youtube.com/watch?v={m.group(1)}"
        except Exception:
            pass
        subprocess.run(["open", "-a", br, video_url], capture_output=True, timeout=8)
        return {
            "ok": True,
            "browser": br,
            "url": video_url,
            "message": f"Ho aperto e avviato il video '{q}' su YouTube in {br}.",
        }

    if action in ("go_back", "go_forward"):
        tab = _pick_target_tab(br, query=query)
        if not tab:
            return {"ok": False, "error": f"Nessuna scheda trovata in {br}."}
        js_nav = "history.back(); 'back';" if action == "go_back" else "history.forward(); 'forward';"
        ok, _ = _execute_js_in_tab(br, tab["window"], tab["tab"], js_nav)
        if not ok:
            key_chr = "[" if action == "go_back" else "]"
            _run_osascript(
                f'tell application "{_as_escape(br)}" to activate\n'
                f'tell application "System Events" to keystroke "{key_chr}" using command down'
            )
        label = "pagina precedente" if action == "go_back" else "pagina successiva"
        return {"ok": True, "browser": br, "tab": tab["title"], "message": f"Sono tornato alla {label}."}

    if action == "type_in_page":
        val_to_type = (text or query or "").strip()
        if not val_to_type:
            return {"ok": False, "error": "Testo da digitare mancante."}
        blocked = check_red_zone(text=val_to_type)
        if blocked:
            return {"ok": False, "blocked_red_zone": True, "error": blocked}
        tab = _pick_target_tab(br)
        if not tab:
            return {"ok": False, "error": "Nessuna scheda web aperta."}
        q_hint = json.dumps((query if text else "").lower())
        v_js = json.dumps(val_to_type)
        js_type = (
            f"(function(hint, val){{"
            f"var inputs = Array.from(document.querySelectorAll('input:not([type=hidden]):not([type=submit]):not([type=button]),textarea,[contenteditable=true]'));"
            f"var target = null;"
            f"for (var i=0; i<inputs.length; i++){{"
            f"  var el = inputs[i]; var r = el.getBoundingClientRect();"
            f"  if (r.width===0 || r.height===0) continue;"
            f"  var meta = ((el.placeholder||'')+' '+(el.name||'')+' '+(el.id||'')+' '+(el.getAttribute('aria-label')||'')).toLowerCase();"
            f"  if (!hint || meta.indexOf(hint)!==-1){{ target = el; break; }}"
            f"}}"
            f"if (!target && inputs.length>0) target = inputs[0];"
            f"if (!target) return JSON.stringify({{ok:false, error:'Nessun campo di testo trovato nella pagina'}});"
            f"target.focus(); target.value = val;"
            f"target.dispatchEvent(new Event('input', {{bubbles:true}}));"
            f"target.dispatchEvent(new Event('change', {{bubbles:true}}));"
            f"if (target.form) {{ try {{ target.form.submit(); }} catch(e){{}} }}"
            f"return JSON.stringify({{ok:true, typed:val}});"
            f"}})({q_hint}, {v_js})"
        )
        ok, out = _execute_js_in_tab(br, tab["window"], tab["tab"], js_type)
        if ok and out.startswith("{"):
            try:
                return json.loads(out)
            except Exception:
                pass
        return {"ok": False, "error": f"Impossibile digitare nel campo su {br}: {out}"}

    if action == "list_tabs":
        tabs = _get_browser_tabs(br)
        if not tabs:
            alt = "Safari" if br == "Google Chrome" else "Google Chrome"
            tabs = _get_browser_tabs(alt)
            if tabs:
                br = alt
        real_tabs = [t for t in tabs if not _is_jarvis_self_url(t["url"])]
        return {"ok": True, "browser": br, "count": len(real_tabs), "tabs": real_tabs}

    if action == "switch_tab":
        tab = _pick_target_tab(br, query=query)
        if not tab:
            return {"ok": False, "error": f"Nessuna scheda trovata in {br} per '{query}'."}
        if br == "Google Chrome":
            script = (
                f'tell application "Google Chrome"\n'
                f'  activate\n'
                f'  set index of window {tab["window"]} to 1\n'
                f'  set active tab index of window 1 to {tab["tab"]}\n'
                f'end tell'
            )
        else:
            script = (
                f'tell application "Safari"\n'
                f'  activate\n'
                f'  set index of window {tab["window"]} to 1\n'
                f'  set current tab of window 1 to tab {tab["tab"]} of window 1\n'
                f'end tell'
            )
        ok, out = _run_osascript(script)
        return {
            "ok": ok,
            "browser": br,
            "tab": tab,
            "message": f"Sono passato alla scheda '{tab['title']}'." if ok else out,
        }

    if action == "close_tab":
        tab = _pick_target_tab(br, query=query)
        if not tab:
            return {"ok": False, "error": f"Nessuna scheda da chiudere in {br}."}
        if _is_jarvis_self_url(tab["url"]):
            return {"ok": False, "error": "Non chiudo la scheda di controllo di J.A.R.V.I.S."}
        if br == "Google Chrome":
            script = f'tell application "Google Chrome" to close tab {tab["tab"]} of window {tab["window"]}'
        else:
            script = f'tell application "Safari" to close tab {tab["tab"]} of window {tab["window"]}'
        ok, out = _run_osascript(script)
        return {
            "ok": ok,
            "browser": br,
            "closed_tab": tab["title"],
            "message": f"Ho chiuso la scheda '{tab['title']}'." if ok else out,
        }

    if action == "read_active_tab":
        tab = _pick_target_tab(br, query=query)
        if not tab:
            alt = "Safari" if br == "Google Chrome" else "Google Chrome"
            tab = _pick_target_tab(alt, query=query)
            if tab:
                br = alt
        if not tab:
            return {"ok": False, "error": "Non trovo nessuna scheda web aperta su Chrome o Safari."}

        blocked = check_red_zone(url=tab["url"])
        if blocked:
            return {"ok": False, "blocked_red_zone": True, "url": tab["url"], "error": blocked}

        js_read = (
            "(function(){"
            "var els = Array.from(document.querySelectorAll('a,button,[role=button],input[type=submit]'));"
            "var items = [];"
            "for (var i=0; i<els.length && items.length<45; i++){"
            "  var e = els[i]; var r = e.getBoundingClientRect();"
            "  if (r.width===0 && r.height===0) continue;"
            "  var txt = (e.innerText || e.value || e.getAttribute('aria-label') || '').replace(/\\s+/g,' ').trim();"
            "  if (txt.length>=2){ items.push({text: txt.slice(0,80), tag: e.tagName.toLowerCase(), href: (e.href||'').slice(0,120)}); }"
            "}"
            "var bodyTxt = (document.body ? document.body.innerText : '').replace(/\\s+/g,' ').trim().slice(0, 3800);"
            "return JSON.stringify({title: document.title, url: location.href, text: bodyTxt, clickable: items});"
            "})()"
        )
        ok, js_out = _execute_js_in_tab(br, tab["window"], tab["tab"], js_read)
        if ok and js_out.startswith("{"):
            try:
                parsed = json.loads(js_out)
                return {
                    "ok": True,
                    "browser": br,
                    "mode": "live_dom",
                    "title": parsed.get("title", tab["title"]),
                    "url": parsed.get("url", tab["url"]),
                    "text_excerpt": parsed.get("text", ""),
                    "clickable_elements": parsed.get("clickable", []),
                }
            except Exception:
                pass

        fb = _fetch_url_fallback_text(tab["url"])
        hint = (
            "Per leggere pagine protette da login e cliccare direttamente nel browser, attiva in "
            f"{br}: menu Visualizza → Sviluppatore → Consenti JavaScript da Apple Events."
            if br == "Google Chrome"
            else "Per cliccare direttamente in Safari, attiva: menu Sviluppo → Consenti JavaScript da Apple Events."
        )
        return {
            "ok": True,
            "browser": br,
            "mode": "http_fallback",
            "title": tab["title"],
            "url": tab["url"],
            "text_excerpt": fb["text_excerpt"],
            "clickable_elements": fb["links"],
            "note": hint,
        }

    if action == "scroll_page":
        tab = _pick_target_tab(br, query=query)
        if not tab:
            return {"ok": False, "error": "Nessuna scheda web trovata."}
        d = (direction or "down").lower()
        if d == "top":
            js = "window.scrollTo({top:0, behavior:'smooth'}); 'scrolled_top';"
        elif d == "bottom":
            js = "window.scrollTo({top:document.body.scrollHeight, behavior:'smooth'}); 'scrolled_bottom';"
        elif d == "up":
            js = "window.scrollBy({top:-Math.round(window.innerHeight*0.75), behavior:'smooth'}); 'scrolled_up';"
        else:
            js = "window.scrollBy({top:Math.round(window.innerHeight*0.75), behavior:'smooth'}); 'scrolled_down';"
        ok, out = _execute_js_in_tab(br, tab["window"], tab["tab"], js)
        if ok:
            return {"ok": True, "browser": br, "tab": tab["title"], "message": f"Ho scorso la pagina ({d})."}
        return {
            "ok": False,
            "error": f"Per scorrere o cliccare dentro {br} attiva 'Visualizza → Sviluppatore → Consenti JavaScript da Apple Events'. ({out})",
        }

    if action in ("find_and_highlight", "click_on_page"):
        target_q = (query or "").strip()
        if not target_q:
            return {"ok": False, "error": "Specifica quale testo o pulsante cercare nella pagina."}

        blocked = check_red_zone(text=target_q)
        if blocked:
            return {"ok": False, "blocked_red_zone": True, "error": blocked}

        tab = _pick_target_tab(br)
        if not tab:
            return {"ok": False, "error": "Nessuna scheda web aperta."}

        blocked_u = check_red_zone(url=tab["url"])
        if blocked_u:
            return {"ok": False, "blocked_red_zone": True, "error": blocked_u}

        manage_browser("switch_tab", browser=br, query=tab["title"][:25])

        do_click = "true" if action == "click_on_page" else "false"
        red_words_js = json.dumps(RED_ZONE_KEYWORDS)
        q_js = json.dumps(target_q.lower())

        js_act = (
            f"(function(q, doClick, redWords){{"
            f"var els = Array.from(document.querySelectorAll('a,button,[role=button],input[type=submit],h1,h2,h3,h4,li,span,div,p'));"
            f"var best = null; var bestScore = 999999;"
            f"for (var i=0; i<els.length; i++){{"
            f"  var e = els[i]; var r = e.getBoundingClientRect();"
            f"  if (r.width===0 || r.height===0) continue;"
            f"  var t = (e.innerText || e.value || e.getAttribute('aria-label') || '').replace(/\\s+/g,' ').trim();"
            f"  var tl = t.toLowerCase();"
            f"  if (tl.indexOf(q) !== -1 && t.length < bestScore){{"
            f"    var isInteractive = ['A','BUTTON','INPUT'].indexOf(e.tagName)!==-1 || e.getAttribute('role')==='button';"
            f"    var score = t.length - (isInteractive ? 50 : 0);"
            f"    if (score < bestScore){{ bestScore = score; best = e; }}"
            f"  }}"
            f"}}"
            f"if (!best) return JSON.stringify({{ok:false, error:'Elemento non trovato nella pagina'}});"
            f"var fullTxt = ((best.innerText||'') + ' ' + (best.href||'') + ' ' + (best.getAttribute('aria-label')||'')).toLowerCase();"
            f"if (doClick){{"
            f"  for (var k=0; k<redWords.length; k++){{"
            f"    if (fullTxt.indexOf(redWords[k]) !== -1){{"
            f"      return JSON.stringify({{ok:false, blocked_red_zone:true, error:'Blocco Zona Rossa DOM: rilevato pulsante pagamento/acquisto ('+redWords[k]+')'}});"
            f"    }}"
            f"  }}"
            f"}}"
            f"best.scrollIntoView({{behavior:'smooth', block:'center'}});"
            f"best.style.outline = '4px solid #00f0ff';"
            f"best.style.boxShadow = '0 0 24px rgba(0,240,255,0.9)';"
            f"best.style.transition = 'all 0.3s ease';"
            f"var label = (best.innerText || best.value || q).replace(/\\s+/g,' ').trim().slice(0,100);"
            f"if (doClick) {{ best.click(); }}"
            f"return JSON.stringify({{ok:true, clicked:doClick, matched_text:label, tag:best.tagName.toLowerCase(), href:(best.href||'')}});"
            f"}})({q_js}, {do_click}, {red_words_js})"
        )
        ok, out = _execute_js_in_tab(br, tab["window"], tab["tab"], js_act)
        if ok and out.startswith("{"):
            try:
                return json.loads(out)
            except Exception:
                pass
        return {
            "ok": False,
            "error": (
                f"Non ho potuto eseguire l'azione live su {br}. "
                "Per permettere al browser di ricevere click ed evidenziazioni live da macOS, "
                "attiva una sola volta nel menu in alto di Chrome: Visualizza → Sviluppatore → Consenti JavaScript da Apple Events."
            ),
            "detail": out,
        }

    return {"ok": False, "error": f"Azione browser sconosciuta: {action}"}


def _has_screen_capture_permission():
    handle = _get_cg_handle()
    if not handle:
        return True
    cg, _, _ = handle
    try:
        cg.CGPreflightScreenCaptureAccess.restype = ctypes.c_bool
        return bool(cg.CGPreflightScreenCaptureAccess())
    except Exception:
        return True


def see_screen(reason=""):
    if not _has_screen_capture_permission():
        return {
            "ok": False,
            "screen_recording_missing": True,
            "error": (
                "macOS sta oscurando le finestre delle app negli screenshot (mostra solo lo sfondo) perché "
                "Python.app non ha ancora il permesso 'Registrazione schermo e audio di sistema'. "
                "Aggiungi Python.app in Impostazioni di Sistema → Privacy e sicurezza → Registrazione schermo."
            ),
        }
    tmp_path = Path(tempfile.gettempdir()) / f"jarvis_screen_{int(time.time()*1000)}_{os.getpid()}.jpg"
    try:
        proc = subprocess.run(
            ["screencapture", "-x", "-t", "jpg", str(tmp_path)],
            capture_output=True,
            text=True,
            timeout=8,
        )
        if proc.returncode != 0 or not tmp_path.exists() or tmp_path.stat().st_size < 1000:
            return {
                "ok": False,
                "error": (
                    "macOS richiede il permesso 'Registrazione schermo' per catturare le altre finestre "
                    "(Impostazioni di Sistema → Privacy e sicurezza → Registrazione schermo)."
                ),
            }
        subprocess.run(["sips", "-Z", "1440", str(tmp_path)], capture_output=True, timeout=6)
        b64 = base64.b64encode(tmp_path.read_bytes()).decode("ascii")
        scr_w, scr_h = _get_screen_size()
        return {
            "ok": True,
            "reason": reason or "analisi schermo live",
            "screen_width": scr_w,
            "screen_height": scr_h,
            "_vision_image_b64": b64,
            "message": (
                f"Screenshot dello schermo ({scr_w}x{scr_h}) acquisito. "
                "Per indicare, cliccare o disegnare con control_mouse usa coordinate normalizzate 0..1000 "
                "(x=0 sinistra, x=1000 destra, y=0 alto, y=1000 basso)."
            ),
        }
    except Exception as e:
        return {"ok": False, "error": f"Errore cattura schermo: {e}"}
    finally:
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except Exception:
            pass


def _parse_iso_to_applescript_date(dt_str):
    dt_str = (dt_str or "").strip()
    if not dt_str:
        return None
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(dt_str[:16], fmt)
            return (
                f"set d to current date\n"
                f"set year of d to {dt.year}\n"
                f"set month of d to {dt.month}\n"
                f"set day of d to {dt.day}\n"
                f"set hours of d to {dt.hour}\n"
                f"set minutes of d to {dt.minute}\n"
                f"set seconds of d to 0\n"
            )
        except ValueError:
            continue
    return None


def manage_productivity(action, title="", body="", datetime_iso="", query=""):
    action = (action or "").strip().lower()

    if action == "add_reminder":
        if not title.strip():
            return {"ok": False, "error": "Titolo del promemoria mancante."}
        date_block = _parse_iso_to_applescript_date(datetime_iso)
        if date_block:
            script = (
                f"{date_block}"
                f'tell application "Reminders"\n'
                f'  make new reminder with properties {{name:"{_as_escape(title)}", body:"{_as_escape(body)}", due date:d}}\n'
                f'end tell'
            )
        else:
            script = (
                f'tell application "Reminders"\n'
                f'  make new reminder with properties {{name:"{_as_escape(title)}", body:"{_as_escape(body)}"}}\n'
                f'end tell'
            )
        ok, out = _run_osascript(script, timeout=12)
        return {
            "ok": ok,
            "title": title,
            "datetime_iso": datetime_iso,
            "message": f"Promemoria '{title}' aggiunto in Promemoria macOS." if ok else out,
        }

    if action == "list_reminders":
        script = (
            'tell application "Reminders"\n'
            '  set remList to name of (every reminder whose completed is false)\n'
            '  set outTxt to ""\n'
            '  set c to 0\n'
            '  repeat with r in remList\n'
            '    set c to c + 1\n'
            '    if c <= 20 then set outTxt to outTxt & r & linefeed\n'
            '  end repeat\n'
            '  return outTxt\n'
            'end tell'
        )
        ok, out = _run_osascript(script, timeout=12)
        items = [x.strip() for x in out.splitlines() if x.strip()] if ok else []
        return {"ok": ok, "reminders": items, "error": "" if ok else out}

    if action == "add_calendar_event":
        if not title.strip() or not datetime_iso.strip():
            return {"ok": False, "error": "Servono titolo e data/ora (YYYY-MM-DD HH:MM) per creare un evento in Calendario."}
        date_block = _parse_iso_to_applescript_date(datetime_iso)
        if not date_block:
            return {"ok": False, "error": f"Formato data non valido: {datetime_iso}"}
        script = (
            f"{date_block}"
            f"set endD to d + (60 * 60)\n"
            f'tell application "Calendar"\n'
            f'  set targetCal to first calendar whose writable is true\n'
            f'  tell targetCal\n'
            f'    make new event at end with properties {{summary:"{_as_escape(title)}", start date:d, end date:endD, description:"{_as_escape(body)}"}}\n'
            f'  end tell\n'
            f'end tell'
        )
        ok, out = _run_osascript(script, timeout=14)
        return {
            "ok": ok,
            "title": title,
            "datetime_iso": datetime_iso,
            "message": f"Evento '{title}' aggiunto al Calendario per il {datetime_iso}." if ok else out,
        }

    if action == "list_calendar_events":
        script = (
            'set startD to current date\n'
            'set hours of startD to 0\n'
            'set minutes of startD to 0\n'
            'set seconds of startD to 0\n'
            'set endD to startD + (2 * 24 * 60 * 60)\n'
            'tell application "Calendar"\n'
            '  set outTxt to ""\n'
            '  repeat with cal in calendars\n'
            '    try\n'
            '      set evs to (every event of cal whose start date >= startD and start date <= endD)\n'
            '      repeat with e in evs\n'
            '        set outTxt to outTxt & (summary of e) & " | " & ((start date of e) as string) & linefeed\n'
            '      end repeat\n'
            '    end try\n'
            '  end repeat\n'
            '  return outTxt\n'
            'end tell'
        )
        ok, out = _run_osascript(script, timeout=14)
        events = [x.strip() for x in out.splitlines() if x.strip()] if ok else []
        return {"ok": ok, "events_today_tomorrow": events, "error": "" if ok else out}

    if action == "create_note":
        if not title.strip() and not body.strip():
            return {"ok": False, "error": "Serve almeno un titolo o testo per la nota."}
        html_body = f"<h1>{_as_escape(title or 'Nota Jarvis')}</h1><p>{_as_escape(body or title)}</p>"
        script = (
            'tell application "Notes"\n'
            f'  make new note at folder "Notes" with properties {{body:"{html_body}"}}\n'
            'end tell'
        )
        ok, out = _run_osascript(script, timeout=12)
        if not ok:
            script_it = (
                'tell application "Notes"\n'
                f'  make new note with properties {{body:"{html_body}"}}\n'
                'end tell'
            )
            ok, out = _run_osascript(script_it, timeout=12)
        return {"ok": ok, "title": title, "message": f"Nota '{title}' creata nell'app Note." if ok else out}

    if action == "search_notes":
        q = _as_escape((query or title or "").strip().lower())
        script = (
            'tell application "Notes"\n'
            '  set outTxt to ""\n'
            '  set c to 0\n'
            '  repeat with n in notes\n'
            '    set nm to name of n\n'
            f'    if "{q}" is "" or nm contains "{q}" then\n'
            '      set c to c + 1\n'
            '      if c <= 12 then set outTxt to outTxt & nm & linefeed\n'
            '    end if\n'
            '  end repeat\n'
            '  return outTxt\n'
            'end tell'
        )
        ok, out = _run_osascript(script, timeout=12)
        notes = [x.strip() for x in out.splitlines() if x.strip()] if ok else []
        return {"ok": ok, "notes": notes, "error": "" if ok else out}

    return {"ok": False, "error": f"Azione produttività sconosciuta: {action}"}


def _detect_media_app():
    ok, out = _run_osascript(
        'tell application "System Events" to get name of every process whose background only is false'
    )
    if ok and "Spotify" in out:
        return "Spotify"
    if ok and "Music" in out:
        return "Music"
    return "Spotify"


_MACOS_SETTINGS_URIS = {
    "audio": "x-apple.systempreferences:com.apple.Sound-Settings.extension",
    "suono": "x-apple.systempreferences:com.apple.Sound-Settings.extension",
    "sound": "x-apple.systempreferences:com.apple.Sound-Settings.extension",
    "microfono": "x-apple.systempreferences:com.apple.Sound-Settings.extension",
    "ingresso": "x-apple.systempreferences:com.apple.Sound-Settings.extension",
    "altoparlanti": "x-apple.systempreferences:com.apple.Sound-Settings.extension",
    "privacy_microfono": "x-apple.systempreferences:com.apple.settings.PrivacySecurity.extension?Privacy_Microphone",
    "privacy": "x-apple.systempreferences:com.apple.settings.PrivacySecurity.extension",
    "sicurezza": "x-apple.systempreferences:com.apple.settings.PrivacySecurity.extension",
    "accessibilita": "x-apple.systempreferences:com.apple.settings.PrivacySecurity.extension?Privacy_Accessibility",
    "registrazione_schermo": "x-apple.systempreferences:com.apple.settings.PrivacySecurity.extension?Privacy_ScreenCapture",
    "accesso_disco": "x-apple.systempreferences:com.apple.settings.PrivacySecurity.extension?Privacy_AllFiles",
    "bluetooth": "x-apple.systempreferences:com.apple.BluetoothSettings",
    "wifi": "x-apple.systempreferences:com.apple.wifi-settings-extension",
    "wi-fi": "x-apple.systempreferences:com.apple.wifi-settings-extension",
    "rete": "x-apple.systempreferences:com.apple.Network-Settings.extension",
    "network": "x-apple.systempreferences:com.apple.Network-Settings.extension",
    "schermo": "x-apple.systempreferences:com.apple.Displays-Settings.extension",
    "display": "x-apple.systempreferences:com.apple.Displays-Settings.extension",
    "monitor": "x-apple.systempreferences:com.apple.Displays-Settings.extension",
    "tastiera": "x-apple.systempreferences:com.apple.Keyboard-Settings.extension",
    "keyboard": "x-apple.systempreferences:com.apple.Keyboard-Settings.extension",
    "mouse": "x-apple.systempreferences:com.apple.Mouse-Settings.extension",
    "notifiche": "x-apple.systempreferences:com.apple.Notifications-Settings.extension",
    "batteria": "x-apple.systempreferences:com.apple.Battery-Settings.extension",
    "battery": "x-apple.systempreferences:com.apple.Battery-Settings.extension",
    "account": "x-apple.systempreferences:com.apple.Internet-Accounts-Settings.extension",
    "utenti": "x-apple.systempreferences:com.apple.Users-Groups-Settings.extension",
    "generali": "x-apple.systempreferences:com.apple.systempreferences.GeneralSettings",
}


def _parse_macos_audio_devices():
    """Legge i dispositivi audio (microfoni e altoparlanti) e identifica quello attivo di default."""
    proc = subprocess.run(
        ["/usr/sbin/system_profiler", "SPAudioDataType", "-json"],
        capture_output=True,
        text=True,
        timeout=6,
    )
    inputs = []
    outputs = []
    default_input = ""
    default_output = ""
    if proc.returncode == 0 and proc.stdout.strip():
        try:
            parsed = json.loads(proc.stdout)
            for block in parsed.get("SPAudioDataType") or []:
                for dev in block.get("_items") or []:
                    if not isinstance(dev, dict):
                        continue
                    name = str(dev.get("_name") or "").strip()
                    transport = str(dev.get("coreaudio_device_transport") or "").replace("coreaudio_device_type_", "")
                    if dev.get("coreaudio_device_input"):
                        is_def = str(dev.get("coreaudio_default_audio_input_device") or "").lower() in ("spaudio_yes", "yes", "true", "1")
                        inputs.append({"name": name, "transport": transport, "default": is_def})
                        if is_def:
                            default_input = name
                    if dev.get("coreaudio_device_output"):
                        is_def = str(dev.get("coreaudio_default_audio_output_device") or "").lower() in ("spaudio_yes", "yes", "true", "1")
                        outputs.append({"name": name, "transport": transport, "default": is_def})
                        if is_def:
                            default_output = name
        except Exception:
            pass
    return {
        "ok": True,
        "default_microphone": default_input or (inputs[0]["name"] if inputs else "Nessuno rilevato"),
        "default_output": default_output or (outputs[0]["name"] if outputs else "Nessuno rilevato"),
        "microphones": inputs,
        "outputs": outputs,
    }


def control_system_and_media(action, level=None, section=""):
    action = (action or "").strip().lower()

    if action == "audio_devices":
        info = _parse_macos_audio_devices()
        info["message"] = (
            f"Microfono attivo di default: '{info['default_microphone']}'. "
            f"Uscita audio attiva: '{info['default_output']}'. "
            f"Tutti i microfoni disponibili: {', '.join(m['name'] for m in info['microphones']) or 'nessuno'}."
        )
        return info

    if action == "open_settings":
        raw_sec = unicodedata.normalize("NFKD", str(section or "audio")).encode("ascii", "ignore").decode("ascii").lower().strip()
        raw_sec = re.sub(r"[^a-z0-9_-]+", "_", raw_sec).strip("_")
        uri = _MACOS_SETTINGS_URIS.get(raw_sec)
        if not uri:
            for k, v in _MACOS_SETTINGS_URIS.items():
                if k in raw_sec or raw_sec in k:
                    uri = v
                    break
        if not uri:
            uri = "x-apple.systempreferences:com.apple.Sound-Settings.extension" if any(
                w in raw_sec for w in ("mic", "audio", "suon", "voce", "cuffi", "altoparl")
            ) else "x-apple.systempreferences:com.apple.systempreferences.GeneralSettings"
        proc = subprocess.run(["open", uri], capture_output=True, text=True, timeout=8)
        time.sleep(0.35)
        _activate_and_unminimize_app("System Settings")
        extra_audio = _parse_macos_audio_devices() if "Sound-Settings" in uri else None
        out = {
            "ok": proc.returncode == 0,
            "section": section or "audio",
            "uri": uri,
            "message": f"Ho aperto Impostazioni di Sistema direttamente sulla sezione '{section or 'Audio'}'." if proc.returncode == 0 else (proc.stderr or "Errore apertura impostazioni"),
        }
        if extra_audio:
            out["default_microphone"] = extra_audio["default_microphone"]
            out["microphones"] = extra_audio["microphones"]
            out["message"] += f" Microfono attivo in questo momento: '{extra_audio['default_microphone']}'."
        return out

    if action == "get_volume":
        ok, out = _run_osascript("output volume of (get volume settings)")
        return {"ok": ok, "volume": out}

    if action == "set_volume":
        lvl = max(0, min(100, int(level if level is not None else 50)))
        ok, out = _run_osascript(f"set volume output volume {lvl}")
        return {"ok": ok, "volume": lvl, "message": f"Volume impostato al {lvl}%." if ok else out}

    if action == "mute":
        ok, out = _run_osascript("set volume with output muted")
        return {"ok": ok, "message": "Audio silenziato." if ok else out}

    if action == "unmute":
        ok, out = _run_osascript("set volume without output muted")
        return {"ok": ok, "message": "Audio riattivato." if ok else out}

    if action.startswith("media_"):
        app = _detect_media_app()
        if action == "media_play_pause":
            ok, out = _run_osascript(f'tell application "{app}" to playpause')
            return {"ok": ok, "app": app, "message": f"Play/Pausa eseguito su {app}." if ok else out}
        if action == "media_next":
            ok, out = _run_osascript(f'tell application "{app}" to next track')
            return {"ok": ok, "app": app, "message": f"Brano successivo su {app}." if ok else out}
        if action == "media_previous":
            ok, out = _run_osascript(f'tell application "{app}" to previous track')
            return {"ok": ok, "app": app, "message": f"Brano precedente su {app}." if ok else out}
        if action == "media_info":
            script = (
                f'tell application "{app}"\n'
                '  if player state is playing then\n'
                '    return (name of current track) & " — " & (artist of current track)\n'
                '  else\n'
                '    return "Nessun brano in riproduzione"\n'
                '  end if\n'
                'end tell'
            )
            ok, out = _run_osascript(script)
            return {"ok": ok, "app": app, "track": out}

    if action == "system_info":
        disk = shutil.disk_usage("/")
        free_gb = round(disk.free / (1024 ** 3), 1)
        tot_gb = round(disk.total / (1024 ** 3), 1)
        batt_proc = subprocess.run(["pmset", "-g", "batt"], capture_output=True, text=True, timeout=4)
        batt = batt_proc.stdout.strip().replace("\n", " | ")
        return {
            "ok": True,
            "disk_free_gb": free_gb,
            "disk_total_gb": tot_gb,
            "power": batt,
        }

    return {"ok": False, "error": f"Azione sistema non riconosciuta: {action}"}


if os.environ.get("LOCALAPPDATA"):
    UNDO_STACK_DIR = Path(os.environ["LOCALAPPDATA"]) / "Jarvis" / "undo_stack"
else:
    UNDO_STACK_DIR = Path.home() / "Library" / "Application Support" / "Jarvis" / "undo_stack"


def _load_undo_stack():
    idx_file = UNDO_STACK_DIR / "index.json"
    if not idx_file.exists():
        return []
    try:
        data = json.loads(idx_file.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _push_undo_record(record):
    try:
        UNDO_STACK_DIR.mkdir(parents=True, exist_ok=True)
        stack = _load_undo_stack()
        record["timestamp"] = int(time.time() * 1000)
        stack.append(record)
        stack = stack[-30:]
        (UNDO_STACK_DIR / "index.json").write_text(
            json.dumps(stack, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    except Exception:
        pass


def _pop_undo_record():
    stack = _load_undo_stack()
    if not stack:
        return None
    rec = stack.pop()
    try:
        (UNDO_STACK_DIR / "index.json").write_text(
            json.dumps(stack, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    except Exception:
        pass
    return rec


def _normalize_folder_tokens(text):
    raw = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode("ascii").lower()
    raw = re.sub(r"[^a-z0-9]+", " ", raw).strip()
    return [tok for tok in raw.split() if tok]


def _find_google_drive_root():
    """Trova la radice locale di Google Drive ('Il mio Drive' / 'My Drive') sul Mac,
    oppure restituisce (None, permission_denied_bool)."""
    env_root = os.environ.get("JARVIS_DRIVE_ROOT", "").strip()
    if env_root:
        p = Path(env_root).expanduser()
        if p.exists() and p.is_dir():
            return p, False
    cloud_dir = Path.home() / "Library" / "CloudStorage"
    perm_denied = False
    try:
        if cloud_dir.exists() and cloud_dir.is_dir():
            for entry in sorted(cloud_dir.iterdir()):
                if not entry.name.lower().startswith("googledrive"):
                    continue
                for sub_name in ("Il mio Drive", "My Drive"):
                    sub = entry / sub_name
                    try:
                        if sub.exists() and sub.is_dir():
                            next(sub.iterdir(), None)
                            return sub, False
                    except PermissionError:
                        perm_denied = True
                        return sub, True
                    except OSError:
                        # FileProvider può essere momentaneamente freddo: riprova 1 volta dopo breve attesa
                        time.sleep(0.25)
                        try:
                            if sub.exists() and sub.is_dir():
                                next(sub.iterdir(), None)
                                return sub, False
                        except PermissionError:
                            perm_denied = True
                            return sub, True
                        except OSError:
                            return sub, False
                try:
                    next(entry.iterdir(), None)
                    return entry, False
                except PermissionError:
                    perm_denied = True
                    return entry, True
                except OSError:
                    return entry, False
    except PermissionError:
        perm_denied = True
    except OSError:
        pass
    return None, perm_denied


def _resolve_google_drive_folder(hint=""):
    """Risolve una cartella dentro Google Drive locale, supportando anche nomi parziali
    come 'Archivio Ricevute' → '.../Il mio Drive/2026_ARCHIVIO_RICEVUTE'.
    Restituisce (Path_o_None, permission_denied_bool, candidates_list)."""
    drive_root, perm_denied = _find_google_drive_root()
    if not drive_root:
        return None, perm_denied, []
    cleaned = str(hint or "").strip()
    cleaned = re.sub(
        r"^(?:google\s*drive|il\s+mio\s+drive|my\s+drive|drive)(?:[/\\]+|$)",
        "",
        cleaned,
        flags=re.IGNORECASE,
    ).strip(" /\\")
    if not cleaned:
        return drive_root, perm_denied, []
    if perm_denied:
        return drive_root / cleaned, True, []

    direct = drive_root / cleaned
    try:
        if direct.exists() and direct.is_dir():
            return direct, False, [str(direct)]
    except PermissionError:
        return direct, True, []
    except OSError:
        pass

    want_tokens = _normalize_folder_tokens(cleaned)
    if not want_tokens:
        return drive_root, False, []

    def _score_path(cand_path, depth):
        c_tokens = _normalize_folder_tokens(cand_path.name)
        if not c_tokens:
            return None
        c_set = set(c_tokens)
        hits = sum(1 for wt in want_tokens if any(wt in ct or ct in wt for ct in c_set))
        if hits == len(want_tokens):
            extra = max(0, len(c_tokens) - len(want_tokens))
            return (hits * 100) - (extra * 10) - (depth * 3)
        return None

    scored = []
    lvl1_dirs = []
    try:
        for lvl1 in sorted(drive_root.iterdir()):
            if lvl1.name.startswith("."):
                continue
            try:
                if not lvl1.is_dir():
                    continue
            except OSError:
                continue
            lvl1_dirs.append(lvl1)
            sc = _score_path(lvl1, 1)
            if sc is not None:
                scored.append((sc, lvl1))
    except PermissionError:
        return direct, True, []
    except OSError:
        return direct, False, []

    # Scansiona livello 2 SOLO dentro cartelle che matchano già (per elencare sottocartelle es. 00_archivio_ricevute)
    # oppure su tutte se a livello 1 non c'è stato alcun match (evitando di svegliare inutilmente cartelle cloud enormi)
    dirs_to_descend = [p for _, p in scored] if scored else lvl1_dirs
    for parent in dirs_to_descend:
        try:
            for lvl2 in sorted(parent.iterdir()):
                if lvl2.name.startswith("."):
                    continue
                try:
                    if not lvl2.is_dir():
                        continue
                except OSError:
                    continue
                sc2 = _score_path(lvl2, 2)
                if sc2 is not None:
                    scored.append((sc2, lvl2))
        except OSError:
            continue

    if scored:
        scored.sort(key=lambda item: item[0], reverse=True)
        return scored[0][1], False, [str(p) for _, p in scored[:5]]
    return direct, False, []


def _resolve_user_target(folder="Desktop", query=""):
    home = Path.home()
    folder_map = {
        "desktop": home / "Desktop",
        "scrivania": home / "Desktop",
        "laboratorio_codice": home / "Desktop" / "Laboratorio_Codice",
        "laboratorio codice": home / "Desktop" / "Laboratorio_Codice",
        "laboratorio": home / "Desktop" / "Laboratorio_Codice",
        "studio_codice": home / "Desktop" / "Laboratorio_Codice",
        "studio": home / "Desktop" / "Laboratorio_Codice",
        "downloads": home / "Downloads",
        "download": home / "Downloads",
        "documents": home / "Documents",
        "documenti": home / "Documents",
        "home": home,
    }
    raw_f = (folder or "Desktop").strip()
    raw_q = (query or "").strip()

    if raw_q.startswith(("/", "~")):
        base = Path(raw_q).expanduser()
        return base

    low_f = raw_f.lower()
    if low_f in ("google drive", "drive", "il mio drive", "my drive") or low_f.startswith(
        ("google drive/", "drive/", "il mio drive/", "my drive/")
    ):
        drive_target, _perm_denied, _cands = _resolve_google_drive_folder(raw_f)
        if drive_target is not None:
            base_dir = drive_target
            if not raw_q or raw_q.lower() in folder_map or raw_q.lower() == base_dir.name.lower():
                return base_dir
            return base_dir / raw_q

    if low_f in folder_map:
        base_dir = folder_map[low_f]
    elif raw_f.startswith(("/", "~")):
        base_dir = Path(raw_f).expanduser()
    else:
        parts = Path(raw_f).parts
        if parts and parts[0].lower() in folder_map:
            base_dir = folder_map[parts[0].lower()].joinpath(*parts[1:])
        else:
            # Controlla anche se è una cartella esistente su Google Drive (es. 'Archivio Ricevute')
            drive_match, _perm_d, cands = _resolve_google_drive_folder(raw_f)
            if drive_match is not None and cands:
                base_dir = drive_match
            else:
                base_dir = (home / "Desktop") / raw_f

    if not raw_q or raw_q.lower() in folder_map:
        return base_dir
    if raw_q == base_dir.name:
        return base_dir
    return base_dir / raw_q


def _finder_container_expr(dir_path):
    """Costruisce un riferimento AppleScript nativo di Finder (es. 'folder \"prova\" of desktop')
    senza usare 'POSIX file ... as alias' che viene bloccato da TCC nei processi launchd."""
    home = Path.home()
    try:
        rel = Path(dir_path).resolve().relative_to(home.resolve())
        parts = list(rel.parts)
    except Exception:
        parts = list(Path(dir_path).parts)
        if len(parts) >= 3 and parts[1] == "Users":
            parts = parts[3:]
    if not parts:
        return "home"
    top = parts[0].lower()
    expr = "desktop" if top == "desktop" else f'folder "{_as_escape(parts[0])}" of home'
    for sub in parts[1:]:
        expr = f'folder "{_as_escape(sub)}" of {expr}'
    return expr


def _finder_ensure_folder(dir_path):
    """Crea una cartella (anche annidata) direttamente o tramite Finder AppleScript."""
    target = Path(dir_path)
    try:
        target.mkdir(parents=True, exist_ok=True)
        return True, ""
    except PermissionError:
        pass
    except Exception as e:
        return False, str(e)

    parent_expr = _finder_container_expr(target.parent)
    name_esc = _as_escape(target.name)
    script = (
        'tell application "Finder"\n'
        f'  if not (exists folder "{name_esc}" of {parent_expr}) then\n'
        f'    make new folder at {parent_expr} with properties {{name:"{name_esc}"}}\n'
        '  end if\n'
        '  return "ok"\n'
        'end tell'
    )
    return _run_osascript(script, timeout=10)


def _read_text_file_safe(file_path):
    """Legge il testo di un file direttamente o passando per /tmp via Finder se TCC blocca launchd."""
    target = Path(file_path)
    try:
        return True, target.read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return False, "File non esistente."
    except PermissionError:
        pass
    except Exception as e:
        return False, str(e)

    stage_dir = Path(tempfile.mkdtemp(prefix="jarvis_read_"))
    try:
        parent_expr = _finder_container_expr(target.parent)
        name_esc = _as_escape(target.name)
        stage_esc = _as_escape(str(stage_dir))
        script = (
            'tell application "Finder"\n'
            f'  if not (exists item "{name_esc}" of {parent_expr}) then error "File non trovato"\n'
            f'  duplicate item "{name_esc}" of {parent_expr} to (POSIX file "{stage_esc}" as alias) with replacing\n'
            '  return "ok"\n'
            'end tell'
        )
        ok, err = _run_osascript(script, timeout=10)
        staged_file = stage_dir / target.name
        if ok and staged_file.exists():
            return True, staged_file.read_text(encoding="utf-8", errors="replace")
        return False, err or "File non trovato."
    finally:
        shutil.rmtree(stage_dir, ignore_errors=True)


def _write_text_file_safe(file_path, content):
    """Scrive il testo in un file direttamente o passando per /tmp via Finder se TCC blocca launchd."""
    target = Path(file_path)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return True, ""
    except PermissionError:
        pass
    except Exception as e:
        return False, str(e)

    ok_dir, err_dir = _finder_ensure_folder(target.parent)
    if not ok_dir:
        return False, err_dir
    stage_dir = Path(tempfile.mkdtemp(prefix="jarvis_write_"))
    try:
        staged_file = stage_dir / target.name
        staged_file.write_text(content, encoding="utf-8")
        parent_expr = _finder_container_expr(target.parent)
        staged_esc = _as_escape(str(staged_file))
        script = (
            'tell application "Finder"\n'
            f'  duplicate (POSIX file "{staged_esc}" as alias) to {parent_expr} with replacing\n'
            '  return "ok"\n'
            'end tell'
        )
        return _run_osascript(script, timeout=10)
    finally:
        shutil.rmtree(stage_dir, ignore_errors=True)


def _trash_item_safe(target_path):
    """Sposta un file o cartella nel Cestino di macOS tramite Finder (così è sempre recuperabile)."""
    target = Path(target_path)
    parent_expr = _finder_container_expr(target.parent)
    name_esc = _as_escape(target.name)
    script = (
        'tell application "Finder"\n'
        f'  if not (exists item "{name_esc}" of {parent_expr}) then error "Elemento non trovato"\n'
        f'  delete item "{name_esc}" of {parent_expr}\n'
        '  return "ok"\n'
        'end tell'
    )
    return _run_osascript(script, timeout=10)


def manage_files(
    action,
    query="",
    folder="Desktop",
    content="",
    old_text="",
    new_text="",
    open_in_editor=False,
    confirmed=False,
):
    action = (action or "").strip().lower()
    home = Path.home()

    folder_map = {
        "desktop": home / "Desktop",
        "scrivania": home / "Desktop",
        "downloads": home / "Downloads",
        "download": home / "Downloads",
        "documents": home / "Documents",
        "documenti": home / "Documents",
    }

    if action == "list_folder":
        target = _resolve_user_target(folder=folder, query=query if query and not folder else "")
        if _is_protected_path(target):
            return {"ok": False, "error": "Cartella protetta: accesso non consentito agli agenti."}
        entries = []
        had_permission_error = False
        try:
            if target.exists() and target.is_dir():
                for p in sorted(target.iterdir()):
                    if p.name.startswith(".") or _is_protected_path(p):
                        continue
                    entries.append({
                        "name": p.name,
                        "type": "folder" if p.is_dir() else "file",
                        "size_kb": round(p.stat().st_size / 1024, 1) if p.is_file() else 0,
                    })
        except PermissionError:
            had_permission_error = True
        if not entries:
            finder_ref = _finder_container_expr(target)
            script = (
                'tell application "Finder"\n'
                f'  set fList to name of every item of {finder_ref}\n'
                '  set outTxt to ""\n'
                '  repeat with nm in fList\n'
                '    set outTxt to outTxt & nm & linefeed\n'
                '  end repeat\n'
                '  return outTxt\n'
                'end tell'
            )
            ok, out = _run_osascript(script, timeout=8)
            if ok and out:
                for nm in out.splitlines():
                    nm = nm.strip()
                    if nm and not nm.startswith(".") and nm not in ("Jarvis", "jarvis copia"):
                        entries.append({"name": nm, "type": "item", "size_kb": 0})
            elif had_permission_error:
                return {
                    "ok": False,
                    "permission_missing": True,
                    "full_disk_access_missing": True,
                    "path": str(target),
                    "error": (
                        f"macOS ha negato l'accesso in lettura alla cartella '{target}' (Operation not permitted). "
                        "Attiva 'Accesso completo al disco' (Full Disk Access) per Python.app in "
                        "Impostazioni di Sistema → Privacy e sicurezza → Accesso completo al disco."
                    ),
                }
        return {"ok": True, "path": str(target), "items": entries[:40], "total": len(entries)}

    if action == "find_files":
        q = (query or "").strip()
        if not q:
            return {"ok": False, "error": "Specifica il nome del file da cercare."}
        results = []
        seen = set()
        allowed_prefixes = tuple(str(home / sub) for sub in ("Desktop", "Documents", "Downloads"))
        proc = subprocess.run(
            ["mdfind", "-name", q],
            capture_output=True,
            text=True,
            timeout=6,
        )
        for line in proc.stdout.splitlines():
            s_line = line.strip()
            if (
                s_line
                and s_line not in seen
                and s_line.startswith(allowed_prefixes)
                and not _is_protected_path(s_line)
            ):
                seen.add(s_line)
                results.append(s_line)
        if not results:
            q_esc = _as_escape(q)
            script = (
                'tell application "Finder"\n'
                '  set outTxt to ""\n'
                '  repeat with rootF in {desktop, folder "Documents" of home, folder "Downloads" of home}\n'
                '    try\n'
                '      set rootName to name of rootF\n'
                f'      set m1 to name of (every item of rootF whose name contains "{q_esc}")\n'
                '      repeat with nm in m1\n'
                '        set outTxt to outTxt & rootName & "/" & nm & linefeed\n'
                '      end repeat\n'
                '      set subFolders to (every folder of rootF)\n'
                '      repeat with sf in subFolders\n'
                '        set sfName to name of sf\n'
                f'        set m2 to name of (every item of sf whose name contains "{q_esc}")\n'
                '        repeat with nm2 in m2\n'
                '          set outTxt to outTxt & rootName & "/" & sfName & "/" & nm2 & linefeed\n'
                '        end repeat\n'
                '      end repeat\n'
                '    end try\n'
                '  end repeat\n'
                '  return outTxt\n'
                'end tell'
            )
            ok, out = _run_osascript(script, timeout=10)
            if ok and out:
                for line in out.splitlines():
                    s_line = line.strip()
                    if s_line:
                        full_p = str(home / s_line)
                        if full_p not in seen and not _is_protected_path(full_p):
                            seen.add(full_p)
                            results.append(full_p)
        return {"ok": True, "query": q, "matches": results[:20]}

    if action == "open_path":
        target = _resolve_user_target(folder=folder, query=query)
        if _is_protected_path(target):
            return {"ok": False, "error": "Percorso protetto: accesso bloccato per sicurezza."}
        cmd = ["open", "-a", "Visual Studio Code", str(target)] if open_in_editor else ["open", str(target)]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=6)
        if proc.returncode != 0:
            return {"ok": False, "error": f"Percorso non trovato: {target}"}
        return {"ok": True, "opened": str(target), "message": f"Ho aperto {target.name}."}

    if action == "create_folder":
        target = _resolve_user_target(folder=folder, query=query or new_text)
        if _is_protected_path(target):
            return {"ok": False, "error": "Percorso protetto: impossibile creare cartelle qui."}
        ok, err = _finder_ensure_folder(target)
        if not ok:
            return {"ok": False, "error": f"Impossibile creare la cartella '{target.name}': {err}"}
        _push_undo_record({"type": "create_folder", "path": str(target)})
        if open_in_editor:
            subprocess.run(["open", "-a", "Visual Studio Code", str(target)], capture_output=True, timeout=6)
        return {
            "ok": True,
            "action": "create_folder",
            "path": str(target),
            "message": f"Ho creato la cartella '{target.name}' in {target.parent}.",
        }

    if action == "read_file":
        target = _resolve_user_target(folder=folder, query=query)
        if _is_protected_path(target):
            return {"ok": False, "error": "File protetto."}
        ok, txt = _read_text_file_safe(target)
        if not ok:
            return {"ok": False, "error": f"Impossibile leggere '{target.name}': {txt}"}
        return {
            "ok": True,
            "path": str(target),
            "content": txt[:8000],
            "truncated": len(txt) > 8000,
        }

    if action in ("create_file", "write_file", "code_and_run"):
        fname = (query or new_text or ("lezione_01.py" if action == "code_and_run" else "nuovo_file.txt")).strip()
        eff_folder = folder
        if action == "code_and_run" and (
            not (folder or "").strip() or (folder or "").strip().lower() in ("desktop", "scrivania")
        ) and not fname.startswith(("/", "~")) and "/" not in fname:
            eff_folder = "Laboratorio_Codice"
        target = _resolve_user_target(folder=eff_folder, query=fname)
        if _is_protected_path(target):
            return {"ok": False, "error": "Percorso protetto: scrittura non consentita."}
        code_str = str(content or "")
        existed, prev_content = _read_text_file_safe(target)
        ok, err = _write_text_file_safe(target, code_str)
        if not ok:
            return {"ok": False, "error": f"Impossibile scrivere il file '{target.name}': {err}"}
        if existed:
            _push_undo_record({"type": "modify_file", "path": str(target), "backup_content": prev_content})
        else:
            _push_undo_record({"type": "create_file", "path": str(target)})
        should_open = bool(open_in_editor or action == "code_and_run")
        opened_vscode = False
        if should_open and os.environ.get("JARVIS_SKIP_EDITOR_OPEN") != "1":
            try:
                subprocess.run(
                    ["open", "-a", "Visual Studio Code", str(target)],
                    capture_output=True,
                    timeout=6,
                )
                opened_vscode = True
            except Exception:
                pass
        res_payload = {
            "ok": True,
            "action": action,
            "path": str(target),
            "opened_in_vscode": opened_vscode,
            "message": f"Ho {'aggiornato' if existed else 'creato'} il file '{target.name}' in {target.parent}.",
        }
        ext = target.suffix.lower()
        if (action == "code_and_run" or should_open) and ext in (".py", ".js"):
            import ast as _ast
            if ext == ".py":
                try:
                    _ast.parse(code_str, filename=target.name)
                except SyntaxError as syn_err:
                    res_payload["executed"] = False
                    res_payload["syntax_error"] = f"Errore di sintassi alla riga {syn_err.lineno}: {syn_err.msg}"
                    res_payload["message"] += f" (Aperto in VS Code; trovato errore di sintassi alla riga {syn_err.lineno}: {syn_err.msg})."
                    return res_payload
            runner = [sys.executable, str(target)] if ext == ".py" else ["node", str(target)]
            if ext == ".js" and not shutil.which("node"):
                res_payload["executed"] = False
                return res_payload
            sim_in = "David\n10\n5\nsi\n" if (ext == ".py" and "input(" in code_str) else ""
            try:
                proc = subprocess.run(
                    runner,
                    cwd=str(target.parent),
                    input=sim_in if sim_in else None,
                    stdin=None if sim_in else subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    timeout=12,
                )
                out_txt = (proc.stdout or "").strip()[:3000]
                err_txt = (proc.stderr or "").strip()[:2000]
                res_payload["executed"] = True
                res_payload["returncode"] = proc.returncode
                res_payload["stdout"] = out_txt
                res_payload["stderr"] = err_txt
                if sim_in:
                    res_payload["simulated_stdin"] = "David, 10, 5, si"
                if proc.returncode == 0:
                    res_payload["message"] = (
                        f"File '{target.name}' salvato in {target.parent}, aperto in Visual Studio Code ed eseguito con successo. "
                        f"Output: {out_txt or '(nessun output stampato)'}"
                    )
                else:
                    res_payload["message"] = (
                        f"File '{target.name}' salvato e aperto in Visual Studio Code. "
                        f"L'esecuzione ha restituito codice {proc.returncode}: {err_txt or out_txt}"
                    )
            except subprocess.TimeoutExpired:
                res_payload["executed"] = False
                res_payload["timeout"] = True
                res_payload["message"] += " (Aperto in VS Code; esecuzione interrotta dopo 12s perché lo script resta in attesa o ha un ciclo continuo)."
            except Exception as run_exc:
                res_payload["executed"] = False
                res_payload["run_error"] = str(run_exc)
        return res_payload

    if action in ("edit_file", "append_file"):
        target = _resolve_user_target(folder=folder, query=query)
        if _is_protected_path(target):
            return {"ok": False, "error": "Percorso protetto: modifica non consentita."}
        existed, prev_content = _read_text_file_safe(target)
        if not existed:
            if action == "append_file":
                prev_content = ""
            else:
                return {"ok": False, "error": f"Il file '{target.name}' non esiste."}
        if action == "append_file":
            addition = str(content or new_text or "")
            sep = "\n" if prev_content and not prev_content.endswith("\n") else ""
            updated_content = prev_content + sep + addition
        else:
            if old_text and old_text in prev_content:
                updated_content = prev_content.replace(old_text, str(new_text or content or ""))
            elif content and not old_text:
                updated_content = str(content)
            else:
                return {"ok": False, "error": f"Testo da sostituire ('{old_text}') non trovato in '{target.name}'."}
        ok, err = _write_text_file_safe(target, updated_content)
        if not ok:
            return {"ok": False, "error": f"Impossibile modificare '{target.name}': {err}"}
        _push_undo_record({"type": "modify_file", "path": str(target), "backup_content": prev_content})
        if open_in_editor:
            subprocess.run(["open", "-a", "Visual Studio Code", str(target)], capture_output=True, timeout=6)
        return {
            "ok": True,
            "action": action,
            "path": str(target),
            "message": f"Ho modificato il file '{target.name}' (puoi annullare in qualsiasi momento con 'torna indietro').",
        }

    if action == "move_or_rename":
        src = _resolve_user_target(folder=folder, query=query)
        new_nm = (new_text or content or "").strip()
        if not new_nm:
            return {"ok": False, "error": "Specifica il nuovo nome o percorso in 'new_text'."}
        if _is_protected_path(src):
            return {"ok": False, "error": "Percorso protetto."}
        parent_expr = _finder_container_expr(src.parent)
        old_esc = _as_escape(src.name)
        new_base = Path(new_nm).name
        new_esc = _as_escape(new_base)
        script = (
            'tell application "Finder"\n'
            f'  set name of item "{old_esc}" of {parent_expr} to "{new_esc}"\n'
            '  return "ok"\n'
            'end tell'
        )
        ok, err = _run_osascript(script, timeout=10)
        if not ok:
            return {"ok": False, "error": f"Impossibile rinominare '{src.name}': {err}"}
        dst = src.parent / new_base
        _push_undo_record({"type": "rename", "src": str(src), "dst": str(dst)})
        return {
            "ok": True,
            "old_path": str(src),
            "new_path": str(dst),
            "message": f"Ho rinominato '{src.name}' in '{new_base}'.",
        }

    if action == "delete_path":
        target = _resolve_user_target(folder=folder, query=query)
        if _is_protected_path(target):
            return {"ok": False, "error": "Percorso protetto di sistema: eliminazione vietata."}
        if not bool(confirmed):
            return {
                "ok": True,
                "requires_confirmation": True,
                "target": str(target),
                "message": (
                    f"CONFERMA OBBLIGATORIA: prima di eliminare '{target.name}' ({target}), "
                    "chiedi esplicitamente a David se conferma la cancellazione. Non è stato ancora cancellato nulla."
                ),
            }
        # Salva eventuale contenuto testuale per ripristino rapido con undo prima di spostare nel Cestino
        had_text, saved_text = _read_text_file_safe(target)
        ok, err = _trash_item_safe(target)
        if not ok:
            return {"ok": False, "error": f"Impossibile spostare '{target.name}' nel Cestino: {err}"}
        _push_undo_record({
            "type": "delete",
            "path": str(target),
            "name": target.name,
            "had_text": had_text,
            "backup_content": saved_text if had_text else None,
        })
        return {
            "ok": True,
            "action": "delete_path",
            "deleted": str(target),
            "message": f"Ho spostato '{target.name}' nel Cestino (se vuoi ripristinarlo basta dirmi 'torna indietro').",
        }

    if action == "undo":
        rec = _pop_undo_record()
        if not rec:
            return {"ok": False, "error": "Non ci sono operazioni recenti sui file da annullare."}
        rtype = rec.get("type")
        rpath = Path(rec.get("path", ""))
        if rtype == "modify_file":
            ok, err = _write_text_file_safe(rpath, str(rec.get("backup_content") or ""))
            if ok:
                return {"ok": True, "undone": rtype, "path": str(rpath), "message": f"Sono tornato indietro: ho ripristinato '{rpath.name}' alla versione precedente."}
            return {"ok": False, "error": f"Errore durante il ripristino di '{rpath.name}': {err}"}
        if rtype in ("create_file", "create_folder"):
            ok, err = _trash_item_safe(rpath)
            if ok:
                return {"ok": True, "undone": rtype, "path": str(rpath), "message": f"Sono tornato indietro: ho rimosso '{rpath.name}' appena creato."}
            return {"ok": False, "error": f"Impossibile annullare la creazione di '{rpath.name}': {err}"}
        if rtype == "rename":
            src = Path(rec["src"])
            dst = Path(rec["dst"])
            parent_expr = _finder_container_expr(dst.parent)
            script = (
                'tell application "Finder"\n'
                f'  set name of item "{_as_escape(dst.name)}" of {parent_expr} to "{_as_escape(src.name)}"\n'
                '  return "ok"\n'
                'end tell'
            )
            ok, err = _run_osascript(script, timeout=10)
            if ok:
                return {"ok": True, "undone": "rename", "path": str(src), "message": f"Sono tornato indietro: ho rimesso il nome originale '{src.name}'."}
            return {"ok": False, "error": err}
        if rtype == "delete":
            if rec.get("had_text") and rec.get("backup_content") is not None:
                ok, err = _write_text_file_safe(rpath, str(rec["backup_content"]))
                if ok:
                    return {"ok": True, "undone": "delete", "path": str(rpath), "message": f"Sono tornato indietro: ho ripristinato il file '{rpath.name}' in {rpath.parent}."}
            # Altrimenti recupera dal Cestino di Finder
            parent_expr = _finder_container_expr(rpath.parent)
            nm_esc = _as_escape(rec.get("name") or rpath.name)
            script = (
                'tell application "Finder"\n'
                f'  move (first item of trash whose name is "{nm_esc}") to {parent_expr}\n'
                '  return "ok"\n'
                'end tell'
            )
            ok, err = _run_osascript(script, timeout=10)
            if ok:
                return {"ok": True, "undone": "delete", "path": str(rpath), "message": f"Sono tornato indietro: ho recuperato '{rpath.name}' dal Cestino e l'ho rimesso al suo posto."}
            return {"ok": False, "error": f"Impossibile recuperare '{rpath.name}' dal Cestino: {err}"}

    return {"ok": False, "error": f"Azione file non riconosciuta: {action}"}


_VSCODE_SNAPSHOT_FILE = Path(tempfile.gettempdir()) / "jarvis_vscode_snapshots.json"
_SENSITIVE_FILENAMES = {".env", ".env.local", ".env.production", "gemini.key", "atom.token", "id_rsa", "id_ed25519"}


def _is_sensitive_code_file(target_path):
    p = Path(target_path)
    nm = p.name.lower()
    if nm in _SENSITIVE_FILENAMES or nm.startswith(".env.") or nm.endswith((".pem", ".key", ".p12")):
        return True
    return _is_protected_path(p)


def _check_balanced_delimiters(code_text, ignore_angle=True):
    """Controlla parentesi (), [], {} ignorando stringhe e commenti stile C/PHP/JS."""
    errors = []
    stack = []
    pairs = {")": "(", "]": "[", "}": "{"}
    openers = set(pairs.values())
    i = 0
    n = len(code_text)
    line = 1
    in_str = None
    in_line_comment = False
    in_block_comment = False
    while i < n:
        ch = code_text[i]
        nxt = code_text[i + 1] if i + 1 < n else ""
        if ch == "\n":
            line += 1
            in_line_comment = False
            i += 1
            continue
        if in_line_comment:
            i += 1
            continue
        if in_block_comment:
            if ch == "*" and nxt == "/":
                in_block_comment = False
                i += 2
                continue
            i += 1
            continue
        if in_str:
            if ch == "\\" and in_str != "`":
                i += 2
                continue
            if ch == in_str:
                in_str = None
            i += 1
            continue
        if ch == "/" and nxt == "/":
            in_line_comment = True
            i += 2
            continue
        if ch == "/" and nxt == "*":
            in_block_comment = True
            i += 2
            continue
        if ch in ("'", '"', "`"):
            in_str = ch
            i += 1
            continue
        if ch in openers:
            stack.append((ch, line))
        elif ch in pairs:
            if not stack:
                errors.append(f"Riga {line}: parentesi di chiusura '{ch}' in eccesso senza apertura corrispondente.")
            else:
                top_ch, top_line = stack.pop()
                if top_ch != pairs[ch]:
                    errors.append(f"Riga {line}: chiusa '{ch}' ma era aperta '{top_ch}' alla riga {top_line}.")
        i += 1
    if in_str:
        errors.append(f"Stringa aperta con {in_str} e mai chiusa.")
    if in_block_comment:
        errors.append("Commento /* ... */ aperto e mai chiuso.")
    for unclosed_ch, unclosed_line in stack[-3:]:
        errors.append(f"Riga {unclosed_line}: parentesi '{unclosed_ch}' aperta e mai chiusa.")
    return errors


def _normalize_mysql_for_sqlite_check(stmt):
    """Normalizza i costrutti tipici MySQL/phpMyAdmin in SQL standard per verificare la sintassi con sqlite3."""
    s = stmt.strip()
    s = re.sub(r"\bUNSIGNED\b", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\bZEROFILL\b", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\bAUTO_INCREMENT\b", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\b(?:BIGINT|TINYINT|SMALLINT|MEDIUMINT|INT)\s*\(\s*\d+\s*\)", "INTEGER", s, flags=re.IGNORECASE)
    s = re.sub(r"\bENUM\s*\([^)]*\)", "TEXT", s, flags=re.IGNORECASE)
    s = re.sub(r"\bON\s+UPDATE\s+CURRENT_TIMESTAMP(?:\(\d*\))?", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\bCOMMENT\s+'[^']*'", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\bCHARACTER\s+SET\s+\w+", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\bCOLLATE\s+\w+", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\)\s*(?:ENGINE\s*=\s*\w+|DEFAULT\s+CHARSET\s*=\s*\w+|CHARSET\s*=\s*\w+|COLLATE\s*=\s*\w+|AUTO_INCREMENT\s*=\s*\d+|\s)+$", ")", s, flags=re.IGNORECASE)
    return s


def _analyze_code_syntax(file_path, content):
    """Analisi sintattica deterministica per SQL (MySQL/phpMyAdmin), PHP/Laravel, React/JSX, JS, Python e JSON."""
    p = Path(file_path)
    name_low = p.name.lower()
    ext = p.suffix.lower()
    code = str(content or "")
    errors = []
    warnings = []

    if name_low.endswith(".blade.php"):
        lang = "laravel_blade"
        # Verifica direttive Blade base (@if/@endif, @foreach/@endforeach)
        opens = len(re.findall(r"@if\b", code))
        closes = len(re.findall(r"@endif\b", code))
        if opens != closes:
            errors.append(f"Direttive Blade sbilanciate: {opens} '@if' contro {closes} '@endif'.")
        f_opens = len(re.findall(r"@foreach\b", code))
        f_closes = len(re.findall(r"@endforeach\b", code))
        if f_opens != f_closes:
            errors.append(f"Direttive Blade sbilanciate: {f_opens} '@foreach' contro {f_closes} '@endforeach'.")
        return {"language": lang, "ok": not errors, "errors": errors, "warnings": warnings}

    if ext == ".sql":
        lang = "sql"
        # Rimuovi commenti SQL -- e /* */
        no_comments = re.sub(r"/\*.*?\*/", "", code, flags=re.DOTALL)
        clean_lines = []
        for ln in no_comments.splitlines():
            clean_lines.append(re.sub(r"--.*$", "", ln))
        cleaned_sql = "\n".join(clean_lines).strip()
        if not cleaned_sql:
            return {"language": lang, "ok": True, "errors": [], "warnings": ["Il file SQL è ancora vuoto (o contiene solo commenti)."]}
        # Controllo parentesi base
        depth = 0
        for idx, ln in enumerate(clean_lines, 1):
            for ch in ln:
                if ch == "(":
                    depth += 1
                elif ch == ")":
                    depth -= 1
                    if depth < 0:
                        errors.append(f"Riga {idx}: parentesi chiusa ')' in eccesso.")
                        depth = 0
        if depth > 0:
            errors.append(f"Mancano {depth} parentesi chiuse ')' nel file SQL.")
        if not cleaned_sql.rstrip().endswith(";"):
            warnings.append("L'ultima istruzione SQL non termina con il punto e virgola ';'.")

        # Controlla singole istruzioni con sqlite3 in memoria (saltando meta-comandi solo MySQL)
        mysql_only_prefix = re.compile(
            r"^\s*(?:USE|SHOW|DESCRIBE|DESC|CREATE\s+DATABASE|DROP\s+DATABASE|SET\s+|LOCK\s+|UNLOCK\s+|START\s+TRANSACTION|GRANT\s+|FLUSH\s+|ALTER\s+TABLE)\b",
            re.IGNORECASE,
        )
        stmts = [s.strip() for s in cleaned_sql.split(";") if s.strip()]
        conn = sqlite3.connect(":memory:")
        try:
            for s_idx, stmt in enumerate(stmts, 1):
                if re.match(r"^\s*(?:UPDATE|DELETE)\b", stmt, re.IGNORECASE) and not re.search(r"\bWHERE\b", stmt, re.IGNORECASE):
                    warnings.append(f"Istruzione #{s_idx}: UPDATE/DELETE senza clausola WHERE (pericoloso in produzione su MySQL/phpMyAdmin!).")
                if mysql_only_prefix.match(stmt):
                    continue
                norm_stmt = _normalize_mysql_for_sqlite_check(stmt)
                try:
                    # Per SELECT/INSERT/UPDATE/DELETE su tabelle non ancora create nel file usa EXPLAIN o verifica sintassi
                    if re.match(r"^\s*CREATE\s+TABLE\b", norm_stmt, re.IGNORECASE):
                        conn.execute(norm_stmt)
                    else:
                        try:
                            conn.execute(f"EXPLAIN {norm_stmt}")
                        except sqlite3.OperationalError as op_err:
                            msg = str(op_err)
                            if "no such table" in msg.lower() or "no such column" in msg.lower():
                                pass  # La sintassi è valida, manca solo la tabella nel file corrente
                            else:
                                errors.append(f"Istruzione SQL #{s_idx}: errore di sintassi ({msg}).")
                except sqlite3.Error as sql_err:
                    errors.append(f"Istruzione SQL #{s_idx}: errore di sintassi ({sql_err}).")
        finally:
            conn.close()
        return {"language": lang, "ok": not errors, "errors": errors, "warnings": warnings}

    if ext == ".php":
        lang = "php_laravel"
        stripped = code.strip()
        if stripped and "<?php" not in stripped:
            errors.append("Manca il tag di apertura '<?php' all'inizio del file PHP.")
        errors.extend(_check_balanced_delimiters(code))
        # Prova php -l locale o dentro container Docker attivo (es. social_backend)
        php_bin = shutil.which("php")
        if php_bin:
            try:
                proc = subprocess.run([php_bin, "-l", str(p)], capture_output=True, text=True, timeout=4)
                if proc.returncode != 0:
                    err_line = (proc.stderr or proc.stdout or "").strip().splitlines()
                    if err_line:
                        errors.append(f"PHP lint: {err_line[0]}")
            except Exception:
                pass
        elif shutil.which("docker"):
            try:
                ps_proc = subprocess.run(
                    ["docker", "ps", "--format", "{{.Names}}"],
                    capture_output=True,
                    text=True,
                    timeout=2,
                )
                if ps_proc.returncode == 0:
                    containers = [c.strip() for c in ps_proc.stdout.splitlines() if c.strip()]
                    php_c = next((c for c in containers if any(k in c.lower() for k in ("backend", "php", "laravel", "app"))), None)
                    if php_c:
                        lint = subprocess.run(
                            ["docker", "exec", "-i", php_c, "php", "-l"],
                            input=code,
                            capture_output=True,
                            text=True,
                            timeout=4,
                        )
                        if lint.returncode != 0:
                            err_out = (lint.stderr or lint.stdout or "").strip()
                            if err_out:
                                errors.append(f"PHP ({php_c}): {err_out[:240]}")
            except Exception:
                pass
        return {"language": lang, "ok": not errors, "errors": errors, "warnings": warnings}

    if ext in (".jsx", ".tsx", ".js", ".mjs", ".ts"):
        is_jsx = ext in (".jsx", ".tsx") or bool(re.search(r"<\s*[A-Za-z][^>]*>", code))
        lang = "react_jsx" if is_jsx else ("typescript" if ext == ".ts" else "javascript")
        errors.extend(_check_balanced_delimiters(code))
        if ext in (".js", ".mjs") and not is_jsx and shutil.which("node"):
            try:
                proc = subprocess.run(["node", "--check", str(p)], capture_output=True, text=True, timeout=4)
                if proc.returncode != 0:
                    err_out = (proc.stderr or proc.stdout or "").strip()
                    if err_out:
                        errors.append(f"Node syntax: {err_out[:260]}")
            except Exception:
                pass
        if is_jsx:
            for idx, ln in enumerate(code.splitlines(), 1):
                if re.search(r"<[^>]+\bclass\s*=", ln):
                    warnings.append(f"Riga {idx}: in React/JSX si usa 'className=' invece di 'class='.")
                if re.search(r"<label\b[^>]+\bfor\s*=", ln):
                    warnings.append(f"Riga {idx}: in React/JSX su <label> si usa 'htmlFor=' invece di 'for='.")
                if re.search(r"<[^>]+\b(?:onclick|onchange|onsubmit)\s*=", ln):
                    warnings.append(f"Riga {idx}: in React gli eventi sono in camelCase (es. 'onClick', 'onChange', 'onSubmit').")
            for hook in ("useState", "useEffect", "useRef", "useMemo"):
                if re.search(rf"\b{hook}\s*\(", code) and not re.search(rf"\bimport\b[^\n]*\b{hook}\b|React\.{hook}\b", code):
                    warnings.append(f"Usi '{hook}()' ma non sembra importato da 'react'.")
        return {"language": lang, "ok": not errors, "errors": errors, "warnings": warnings}

    if ext == ".py":
        lang = "python"
        import ast as _ast
        try:
            _ast.parse(code, filename=p.name)
        except SyntaxError as syn_err:
            errors.append(f"Riga {syn_err.lineno}: {syn_err.msg}")
        return {"language": lang, "ok": not errors, "errors": errors, "warnings": warnings}

    if ext == ".json":
        lang = "json"
        try:
            json.loads(code)
        except json.JSONDecodeError as je:
            errors.append(f"Riga {je.lineno}, colonna {je.colno}: {je.msg}")
        return {"language": lang, "ok": not errors, "errors": errors, "warnings": warnings}

    return {"language": ext.lstrip(".") or "text", "ok": True, "errors": [], "warnings": []}


def _is_jarvis_board_path(path_obj):
    nm = Path(path_obj).name.lower()
    if nm.endswith(".blade.php"):
        return nm[:-10].endswith("_jarvis")
    return Path(path_obj).stem.lower().endswith("_jarvis")


def _paired_jarvis_board_path(student_path):
    p = Path(student_path)
    nm = p.name
    if nm.lower().endswith(".blade.php"):
        base = nm[:-10]
        if base.lower().endswith("_jarvis"):
            return p
        return p.parent / f"{base}_jarvis.blade.php"
    if p.stem.lower().endswith("_jarvis"):
        return p
    return p.parent / f"{p.stem}_jarvis{p.suffix}"


def _list_vscode_windows():
    """Restituisce [(win_idx, win_name, file_path_str), ...] per tutte le finestre aperte di VS Code."""
    script = (
        'tell application "System Events"\n'
        '  if not (exists process "Code") then return "NO_VSCODE"\n'
        '  tell process "Code"\n'
        '    set nWin to count of windows\n'
        '    if nWin is 0 then return "NO_WINDOW"\n'
        '    set outTxt to ""\n'
        '    repeat with i from 1 to nWin\n'
        '      set w to window i\n'
        '      set wName to name of w\n'
        '      set docUrl to ""\n'
        '      try\n'
        '        set rawDoc to value of attribute "AXDocument" of w\n'
        '        if rawDoc is not missing value then set docUrl to (rawDoc as text)\n'
        '      end try\n'
        '      set outTxt to outTxt & (i as text) & "|||" & wName & "|||" & docUrl & linefeed\n'
        '    end repeat\n'
        '    return outTxt\n'
        '  end tell\n'
        'end tell'
    )
    ok, raw = _run_osascript(script, timeout=8)
    if not ok:
        return None, raw
    raw_s = (raw or "").strip()
    if raw_s in ("NO_VSCODE", "NO_WINDOW"):
        return raw_s, ""
    rows = []
    for line in raw_s.splitlines():
        parts = line.split("|||")
        if len(parts) >= 2:
            try:
                idx = int(parts[0].strip())
            except ValueError:
                continue
            wname = parts[1].strip()
            durl = parts[2].strip() if len(parts) > 2 else ""
            fpath = urllib.parse.unquote(urllib.parse.urlparse(durl).path) if durl.startswith("file://") else ""
            rows.append((idx, wname, fpath))
    return rows, ""


def _compare_student_vs_board(student_text, board_text, ext=""):
    """Confronta in modo deterministico il file scritto da David con la lavagna di esempio di Jarvis."""
    import difflib as _difflib

    def _norm_lines(txt):
        out = []
        for ln in str(txt or "").splitlines():
            s = ln
            if ext == ".sql":
                s = re.sub(r"--.*$", "", s)
            elif ext in (".php", ".js", ".jsx", ".ts", ".tsx", ".mjs"):
                s = re.sub(r"//.*$", "", s)
            elif ext == ".py":
                s = re.sub(r"#.*$", "", s)
            s = re.sub(r"\s+", " ", s).strip()
            if s:
                out.append(s)
        return out

    s_raw = str(student_text or "").strip()
    b_raw = str(board_text or "").strip()
    exact = (s_raw == b_raw)
    logical = (_norm_lines(student_text) == _norm_lines(board_text))
    diff_lines = list(
        _difflib.unified_diff(
            str(student_text or "").splitlines(),
            str(board_text or "").splitlines(),
            fromfile="tuo_file",
            tofile="lavagna_jarvis",
            n=2,
            lineterm="",
        )
    )
    return {
        "exact_match": exact,
        "logical_match": logical,
        "diff": "\n".join(diff_lines[:80]),
    }


def _tile_vscode_windows_side_by_side(student_path, board_path):
    """Affianca la finestra di David (meta' sinistra) e la lavagna di Jarvis (meta' destra) e ridà il focus a David."""
    s_name = _as_escape(Path(student_path).name)
    b_name = _as_escape(Path(board_path).name)
    script = (
        'tell application "Finder" to set scrBounds to bounds of window of desktop\n'
        'set scrW to item 3 of scrBounds\n'
        'set scrH to item 4 of scrBounds\n'
        'set topY to 28\n'
        'set halfW to round (scrW / 2)\n'
        'set usableH to scrH - 96\n'
        'if usableH < 500 then set usableH to 600\n'
        'tell application "System Events"\n'
        '  if not (exists process "Code") then return "NO_VSCODE"\n'
        '  tell process "Code"\n'
        '    set studentWin to missing value\n'
        '    set boardWin to missing value\n'
        '    repeat with w in windows\n'
        '      set docPath to ""\n'
        '      try\n'
        '        set rawDoc to value of attribute "AXDocument" of w\n'
        '        if rawDoc is not missing value then set docPath to (rawDoc as text)\n'
        '      end try\n'
        '      set wName to name of w\n'
        f'      if (docPath ends with "/{b_name}") or (wName contains "{b_name}") then\n'
        '        set boardWin to w\n'
        f'      else if (docPath ends with "/{s_name}") or (wName contains "{s_name}") then\n'
        '        set studentWin to w\n'
        '      end if\n'
        '    end repeat\n'
        '    if studentWin is not missing value then\n'
        '      set position of studentWin to {0, topY}\n'
        '      set size of studentWin to {halfW, usableH}\n'
        '    end if\n'
        '    if boardWin is not missing value then\n'
        '      set position of boardWin to {halfW, topY}\n'
        '      set size of boardWin to {scrW - halfW, usableH}\n'
        '    end if\n'
        '    if studentWin is not missing value then\n'
        '      try\n'
        '        perform action "AXRaise" of studentWin\n'
        '      end try\n'
        '    end if\n'
        '    return "TILED"\n'
        '  end tell\n'
        'end tell'
    )
    ok, out = _run_osascript(script, timeout=8)
    return ok and "TILED" in (out or "")


def write_vscode_side_board(code, filename=""):
    """Scrive codice di esempio VERIFICATO su una seconda finestra VS Code affiancata (*_jarvis.<ext>)
    senza MAI sovrascrivere il file su cui sta scrivendo David."""
    code_str = str(code or "")
    if not code_str.strip():
        return {"ok": False, "error": "Specifica il codice di esempio da mostrare sulla lavagna affiancata nel parametro 'text'."}

    wins, _err = _list_vscode_windows()
    student_target = None
    existing_board_open = False

    if isinstance(wins, list):
        for _idx, _wname, fpath in wins:
            if fpath and not _is_jarvis_board_path(fpath) and not _is_sensitive_code_file(fpath):
                student_target = Path(fpath)
                break

    if filename and filename.strip():
        raw_fn = filename.strip()
        base_dir = student_target.parent if student_target else (Path.home() / "Desktop" / "Laboratorio_Codice")
        cand = Path(raw_fn).expanduser() if raw_fn.startswith(("/", "~")) else (base_dir / raw_fn)
        board_target = _paired_jarvis_board_path(cand)
    elif student_target is not None:
        board_target = _paired_jarvis_board_path(student_target)
    else:
        board_target = Path.home() / "Desktop" / "Laboratorio_Codice" / "esempio_jarvis.sql"

    if _is_sensitive_code_file(board_target):
        return {"ok": False, "error": "Percorso protetto: impossibile scrivere qui la lavagna di esempio."}

    # QUALITY GATE ANTI-CAZZATE: valida sintatticamente il codice di Jarvis PRIMA di mostrarlo a David!
    syntax_check = _analyze_code_syntax(board_target, code_str)
    blocking_warnings = [
        w for w in (syntax_check.get("warnings") or [])
        if any(k in w for k in ("className", "htmlFor", "camelCase", "non sembra importato", "senza clausola WHERE"))
    ]
    if not syntax_check.get("ok") or blocking_warnings:
        problems = list(syntax_check.get("errors") or []) + blocking_warnings
        return {
            "ok": False,
            "quality_gate_rejected": True,
            "language": syntax_check.get("language"),
            "errors": syntax_check.get("errors") or [],
            "warnings": blocking_warnings,
            "error": (
                "BLOCCO QUALITÀ LAVAGNA TUTOR: il codice di esempio che stavi per mostrare a David contiene errori "
                f"o cattive pratiche ({' | '.join(problems)}). Correggilo subito e richiama vscode_side_board con codice pulito!"
            ),
        }

    ok_w, err_w = _write_text_file_safe(board_target, code_str)
    if not ok_w:
        return {"ok": False, "error": f"Impossibile scrivere la lavagna '{board_target.name}': {err_w}"}

    tiled = False
    if os.environ.get("JARVIS_SKIP_EDITOR_OPEN") != "1":
        if isinstance(wins, list):
            for _idx, _wname, fpath in wins:
                if fpath and Path(fpath) == board_target:
                    existing_board_open = True
                    break
        if not existing_board_open:
            code_bin = shutil.which("code") or ("/usr/local/bin/code" if Path("/usr/local/bin/code").exists() else None)
            if code_bin:
                subprocess.run([code_bin, "--new-window", str(board_target)], capture_output=True, timeout=8)
            else:
                subprocess.run(["open", "-n", "-a", "Visual Studio Code", str(board_target)], capture_output=True, timeout=8)
            time.sleep(1.35)
        if student_target is not None:
            tiled = _tile_vscode_windows_side_by_side(student_target, board_target)

    return {
        "ok": True,
        "action": "vscode_side_board",
        "board_path": str(board_target),
        "board_file": board_target.name,
        "student_path": str(student_target) if student_target else "",
        "student_file": student_target.name if student_target else "",
        "tiled_side_by_side": tiled,
        "syntax_check": syntax_check,
        "message": (
            f"Lavagna di esempio '{board_target.name}' verificata senza errori e aperta nella finestra VS Code accanto "
            + (f"al tuo file '{student_target.name}' (sinistra = tuo, destra = esempio Jarvis)." if student_target else "in Laboratorio_Codice.")
        ),
    }


def open_vscode_diff_with_board():
    """Apre il confronto visivo side-by-side (rosso/verde) nativo di VS Code tra il file di David e la lavagna _jarvis."""
    wins, err = _list_vscode_windows()
    if not isinstance(wins, list):
        return {"ok": False, "error": f"Visual Studio Code non ha finestre aperte ({wins or err})."}
    student_target = None
    for _idx, _wname, fpath in wins:
        if fpath and not _is_jarvis_board_path(fpath) and not _is_sensitive_code_file(fpath):
            student_target = Path(fpath)
            break
    if not student_target:
        return {"ok": False, "error": "Non trovo il tuo file aperto su Visual Studio Code da confrontare."}
    board_target = _paired_jarvis_board_path(student_target)
    if not board_target.exists():
        return {"ok": False, "error": f"Non esiste ancora una lavagna affiancata '{board_target.name}' per questo file."}
    code_bin = shutil.which("code") or ("/usr/local/bin/code" if Path("/usr/local/bin/code").exists() else None)
    if not code_bin:
        return {"ok": False, "error": "Comando CLI 'code' non trovato per aprire il diff visivo."}
    if os.environ.get("JARVIS_SKIP_EDITOR_OPEN") != "1":
        subprocess.run([code_bin, "--diff", str(student_target), str(board_target)], capture_output=True, timeout=8)
    ok_s, s_txt = _read_text_file_safe(student_target)
    ok_b, b_txt = _read_text_file_safe(board_target)
    cmp_res = _compare_student_vs_board(s_txt if ok_s else "", b_txt if ok_b else "", ext=student_target.suffix.lower())
    return {
        "ok": True,
        "action": "vscode_diff_board",
        "student_file": student_target.name,
        "board_file": board_target.name,
        "comparison": cmp_res,
        "message": (
            f"Ho aperto in VS Code il confronto affiancato tra '{student_target.name}' e '{board_target.name}'. "
            + ("I due file sono logicamente identici!" if cmp_res["logical_match"] else "Ci sono differenze evidenziate tra il tuo file e l'esempio.")
        ),
    }


def read_vscode_active_file(auto_save=True):
    """Legge il file aperto su Visual Studio Code su macOS (preferendo sempre il file di David rispetto
    all'eventuale lavagna '_jarvis' affiancata), salva silenziosamente eventuali modifiche non salvate,
    calcola diff, controllo sintassi e confronto automatico con la lavagna affiancata se presente."""
    import difflib as _difflib

    wins, raw_err = _list_vscode_windows()
    if wins is None:
        return {"ok": False, "error": f"Impossibile leggere lo stato di Visual Studio Code: {raw_err}"}
    if wins == "NO_VSCODE":
        return {"ok": False, "vscode_closed": True, "error": "Visual Studio Code non è aperto sul MacBook Pro."}
    if wins == "NO_WINDOW" or not wins:
        return {"ok": False, "vscode_closed": True, "error": "Visual Studio Code non ha nessuna finestra aperta."}

    # Scegli sempre il file di David (non *_jarvis) se aperto; fallback su finestra 1
    chosen = None
    for row in wins:
        if row[2] and not _is_jarvis_board_path(row[2]):
            chosen = row
            break
    if chosen is None:
        chosen = wins[0]

    chosen_idx, win_name, file_path_str = chosen
    auto_saved = False

    if auto_save and file_path_str:
        save_script = (
            'tell application "System Events"\n'
            '  tell process "Code"\n'
            f'    try\n      perform action "AXRaise" of window {chosen_idx}\n    end try\n'
            '    try\n'
            '      set fileMenu to menu 1 of menu bar item "File" of menu bar 1\n'
            '      if exists menu item "Salva" of fileMenu then\n'
            '        if enabled of menu item "Salva" of fileMenu then\n'
            '          click menu item "Salva" of fileMenu\n'
            '          return "SAVED"\n'
            '        end if\n'
            '      else if exists menu item "Save" of fileMenu then\n'
            '        if enabled of menu item "Save" of fileMenu then\n'
            '          click menu item "Save" of fileMenu\n'
            '          return "SAVED"\n'
            '        end if\n'
            '      end if\n'
            '    end try\n'
            '    return "CLEAN"\n'
            '  end tell\n'
            'end tell'
        )
        ok_sv, sv_out = _run_osascript(save_script, timeout=6)
        if ok_sv and "SAVED" in (sv_out or ""):
            auto_saved = True
            time.sleep(0.28)

    if not file_path_str:
        return {
            "ok": False,
            "unsaved_untitled": True,
            "window_title": win_name,
            "error": (
                f"In Visual Studio Code la scheda attiva ('{win_name or 'Untitled'}') non è ancora collegata a un file salvato su disco. "
                "Salva prima il file con Cmd+S (per esempio dentro Desktop/Laboratorio_Codice) e poi dimmi 'fatto'!"
            ),
        }

    target = Path(file_path_str)
    if _is_sensitive_code_file(target):
        return {
            "ok": False,
            "error": f"Per sicurezza non leggo il file protetto/sensibile '{target.name}'. Apri un file di esercizio o codice sorgente.",
        }

    ok_read, content = _read_text_file_safe(target)
    if not ok_read:
        return {"ok": False, "path": str(target), "error": f"Impossibile leggere '{target.name}': {content}"}

    lines = content.splitlines()
    numbered_lines = [f"{idx}: {ln}" for idx, ln in enumerate(lines[:220], 1)]
    numbered_content = "\n".join(numbered_lines)[:9000]

    # Calcola diff rispetto all'ultimo controllo di questo stesso file
    recent_diff = ""
    try:
        snaps = {}
        if _VSCODE_SNAPSHOT_FILE.exists():
            snaps = json.loads(_VSCODE_SNAPSHOT_FILE.read_text(encoding="utf-8"))
        prev_content = snaps.get(str(target))
        if isinstance(prev_content, str) and prev_content != content:
            diff_lines = list(
                _difflib.unified_diff(
                    prev_content.splitlines(),
                    lines,
                    fromfile="prima",
                    tofile="adesso",
                    n=2,
                    lineterm="",
                )
            )
            recent_diff = "\n".join(diff_lines[:80])
        elif isinstance(prev_content, str) and prev_content == content:
            recent_diff = "(nessuna modifica rispetto all'ultimo controllo)"
        snaps[str(target)] = content[:25000]
        if len(snaps) > 25:
            for old_k in list(snaps.keys())[:-25]:
                snaps.pop(old_k, None)
        _VSCODE_SNAPSHOT_FILE.write_text(json.dumps(snaps, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass

    syntax_check = _analyze_code_syntax(target, content)

    # Se esiste una lavagna affiancata (_jarvis) per questo file, confronta in modo deterministico!
    board_comparison = None
    if not _is_jarvis_board_path(target):
        paired_board = _paired_jarvis_board_path(target)
        if paired_board.exists():
            ok_b, b_content = _read_text_file_safe(paired_board)
            if ok_b:
                cmp_res = _compare_student_vs_board(content, b_content, ext=target.suffix.lower())
                board_comparison = {
                    "board_file": paired_board.name,
                    "board_path": str(paired_board),
                    "exact_match": cmp_res["exact_match"],
                    "logical_match": cmp_res["logical_match"],
                    "diff": cmp_res["diff"],
                }

    return {
        "ok": True,
        "action": "read_vscode_active",
        "window_title": win_name,
        "file_name": target.name,
        "path": str(target),
        "folder": str(target.parent),
        "language": syntax_check["language"],
        "auto_saved": auto_saved,
        "line_count": len(lines),
        "truncated": len(lines) > 220 or len(content) > 9000,
        "numbered_content": numbered_content,
        "recent_diff": recent_diff,
        "syntax_check": syntax_check,
        "board_comparison": board_comparison,
        "message": (
            f"Letto '{target.name}' aperto in Visual Studio Code ({len(lines)} righe, linguaggio: {syntax_check['language']}"
            + (", salvato automaticamente prima della lettura" if auto_saved else "")
            + ")."
        ),
    }


def control_app_ui(
    action,
    app_name="",
    target="",
    menu_name="",
    text="",
    confirmed=False,
    human_typing=False,
):
    """Agente universale per muoversi dentro le applicazioni macOS (WhatsApp, VS Code, Finder, menu, scorciatoie)."""
    action = (action or "").strip().lower()
    norm_app = _normalize_app_name(app_name) if app_name else ""

    if action == "read_vscode_active":
        return read_vscode_active_file(auto_save=True)

    if action == "vscode_side_board":
        return write_vscode_side_board(code=text, filename=target)

    if action == "vscode_diff_board":
        return open_vscode_diff_with_board()

    if action == "open_in_vscode":
        raw_t = (target or text or "Desktop").strip()
        resolved = _resolve_user_target(folder="Desktop", query=raw_t) if not raw_t.startswith(("/", "~")) else Path(raw_t).expanduser()
        if _is_protected_path(resolved):
            return {"ok": False, "error": "Percorso protetto."}
        subprocess.run(["open", "-a", "Visual Studio Code", str(resolved)], capture_output=True, timeout=8)
        return {
            "ok": True,
            "action": "open_in_vscode",
            "path": str(resolved),
            "message": f"Ho aperto '{resolved.name}' in Visual Studio Code.",
        }

    if action in ("whatsapp_search", "whatsapp_chat", "whatsapp_send"):
        # 1. Porta WhatsApp SEMPRE in primo piano (anche se era ridotto a icona nel Dock!)
        _activate_and_unminimize_app("WhatsApp")
        time.sleep(0.55)

        if action == "whatsapp_send":
            if not bool(confirmed):
                return {
                    "ok": True,
                    "requires_confirmation": True,
                    "message": (
                        "CONFERMA OBBLIGATORIA: non ho premuto Invio. Chiedi a David di controllare "
                        "il destinatario e il testo sullo schermo e confermare ('sì, invia') prima di chiamare whatsapp_send con confirmed=true."
                    ),
                }
            script_send = (
                'tell application "WhatsApp" to activate\n'
                'delay 0.25\n'
                'tell application "System Events" to key code 36'
            )
            ok, err = _run_osascript(script_send, timeout=8)
            return {
                "ok": ok,
                "action": "whatsapp_send",
                "message": "Messaggio inviato su WhatsApp (dopo tua conferma)." if ok else err,
            }

        contact = (target or "").strip()
        msg_clean = (text or "").strip()

        # Controlla se nella Rubrica Contatti macOS ci sono più contatti con quel nome (es. più "Elisa")
        matching_contacts = []
        if contact:
            c_low = _as_escape(contact.lower())
            ok_c, out_c = _run_osascript(
                'tell application "Contacts"\n'
                '  set outTxt to ""\n'
                '  try\n'
                f'    set matched to name of (every person whose name contains "{_as_escape(contact)}")\n'
                '    repeat with nm in matched\n'
                '      set outTxt to outTxt & nm & linefeed\n'
                '    end repeat\n'
                '  end try\n'
                '  return outTxt\n'
                'end tell',
                timeout=6,
            )
            if ok_c and out_c:
                matching_contacts = [x.strip() for x in out_c.splitlines() if x.strip()][:10]

        # Se è 'whatsapp_search', oppure se ci sono più contatti con lo stesso nome e non è stato dato un nome esatto univoco,
        # ferma la ricerca sulla lista di WhatsApp SENZA selezionare a caso e SENZA inviare!
        is_ambiguous = len(matching_contacts) > 1 or (action == "whatsapp_search")
        if is_ambiguous and contact:
            c_esc = _as_escape(contact)
            script_search = (
                'tell application "WhatsApp" to activate\n'
                'delay 0.35\n'
                'tell application "System Events"\n'
                '  keystroke "f" using command down\n'
                '  delay 0.35\n'
                '  keystroke "a" using command down\n'
                '  key code 51\n'
                f'  set the clipboard to "{c_esc}"\n'
                '  keystroke "v" using command down\n'
                'end tell'
            )
            ok, err = _run_osascript(script_search, timeout=12)
            if not ok:
                return {"ok": False, "error": f"Errore controllo WhatsApp: {err}"}
            return {
                "ok": True,
                "action": "whatsapp_search",
                "requires_confirmation": True,
                "query": contact,
                "matching_contacts": matching_contacts,
                "message": (
                    f"Ho portato WhatsApp in primo piano e scritto '{contact}' nella barra di ricerca "
                    "SENZA aprire nessuna chat e SENZA inviare nulla per evitare di scrivere alla persona sbagliata. "
                    + (
                        f"In rubrica risultano più contatti ({', '.join(matching_contacts)}). "
                        if matching_contacts
                        else ""
                    )
                    + "Chiedi a David quale contatto esatto scegliere (o guarda i risultati con see_screen) prima di scrivere il messaggio!"
                ),
            }

        # Se l'utente vuole scrivere nella chat già aperta o su un contatto esatto univoco:
        # NON inviamo MAI direttamente al primo colpo (confirmed=False scrive solo il testo nella casella senza premere Invio!)
        if not contact and not msg_clean:
            return {"ok": True, "message": "Ho portato WhatsApp in primo piano."}

        c_esc = _as_escape(contact)
        msg_esc = _as_escape(msg_clean)
        select_block = (
            '  keystroke "f" using command down\n'
            '  delay 0.35\n'
            '  keystroke "a" using command down\n'
            '  key code 51\n'
            f'  set the clipboard to "{c_esc}"\n'
            '  keystroke "v" using command down\n'
            '  delay 0.75\n'
            '  key code 125\n'
            '  delay 0.25\n'
            '  key code 36\n'
            if contact and contact.lower() not in ("chat attiva", "attuale", "corrente")
            else ""
        )
        type_msg_block = (
            f'  delay 0.5\n'
            f'  set the clipboard to "{msg_esc}"\n'
            f'  keystroke "v" using command down\n'
            if msg_clean
            else ""
        )
        script = (
            'tell application "WhatsApp" to activate\n'
            'delay 0.4\n'
            'tell application "System Events"\n'
            f'{select_block}'
            f'{type_msg_block}'
            'end tell'
        )
        ok, err = _run_osascript(script, timeout=14)
        if not ok:
            return {
                "ok": False,
                "error": (
                    f"Non ho potuto controllare la tastiera di WhatsApp ({err}). "
                    "Verifica che Python.app sia abilitato in Impostazioni di Sistema → Privacy e sicurezza → Accessibilità."
                ),
            }
        if msg_clean:
            return {
                "ok": True,
                "requires_confirmation": True,
                "contact": contact or "chat aperta",
                "prepared_message": msg_clean,
                "sent": False,
                "message": (
                    f"Ho portato WhatsApp in primo piano, selezionato '{contact or 'la chat aperta'}' e scritto il messaggio "
                    f"'{msg_clean}' nella casella SENZA inviarlo. Chiedi a David di controllare sullo schermo che il contatto e il testo "
                    "siano giusti e chiedigli conferma esplicita prima di inviarlo con whatsapp_send(confirmed=true)!"
                ),
            }
        return {
            "ok": True,
            "contact": contact,
            "message": f"Ho portato WhatsApp in primo piano e aperto la chat di '{contact}'.",
        }

    if action == "press_shortcut":
        sc = (target or text or "undo").strip().lower()
        act_line = f'tell application "{_as_escape(norm_app)}" to activate\ndelay 0.25\n' if norm_app else ""
        shortcut_map = {
            "undo": 'keystroke "z" using command down',
            "cmd+z": 'keystroke "z" using command down',
            "annulla": 'keystroke "z" using command down',
            "torna indietro": 'keystroke "z" using command down',
            "redo": 'keystroke "z" using {command down, shift down}',
            "cmd+shift+z": 'keystroke "z" using {command down, shift down}',
            "save": 'keystroke "s" using command down',
            "salva": 'keystroke "s" using command down',
            "cmd+s": 'keystroke "s" using command down',
            "new_file": 'keystroke "n" using command down',
            "cmd+n": 'keystroke "n" using command down',
            "new_folder": 'keystroke "n" using {command down, shift down}',
            "find": 'keystroke "f" using command down',
            "cmd+f": 'keystroke "f" using command down',
            "close_window": 'keystroke "w" using command down',
            "cmd+w": 'keystroke "w" using command down',
            "copy": 'keystroke "c" using command down',
            "paste": 'keystroke "v" using command down',
            "select_all": 'keystroke "a" using command down',
            "enter": "key code 36",
            "invio": "key code 36",
            "escape": "key code 53",
            "esc": "key code 53",
            "tab": "key code 48",
            "space": "key code 49",
        }
        key_cmd = shortcut_map.get(sc)
        if not key_cmd:
            if len(sc) == 1:
                key_cmd = f'keystroke "{_as_escape(sc)}" using command down'
            else:
                return {"ok": False, "error": f"Scorciatoia non riconosciuta: {sc}"}
        script = f'{act_line}tell application "System Events" to {key_cmd}'
        ok, err = _run_osascript(script, timeout=8)
        return {
            "ok": ok,
            "shortcut": sc,
            "app": norm_app or "app attiva",
            "message": f"Ho eseguito il comando '{sc}' su {norm_app or 'app attiva'}." if ok else err,
        }

    if action == "type_text":
        txt = str(text or target or "")
        if not txt:
            return {"ok": False, "error": "Testo da scrivere mancante."}
        blocked = check_red_zone(text=txt)
        if blocked:
            return {"ok": False, "blocked_red_zone": True, "error": blocked}
        if norm_app:
            _activate_and_unminimize_app(norm_app)
            time.sleep(0.3)
        # Verifica reale dell'elemento UI con focus (evita di incollare nel vuoto e fingere ok=True!)
        focus_script = (
            'tell application "System Events"\n'
            '  set p to first application process whose frontmost is true\n'
            '  try\n'
            '    set fe to value of attribute "AXFocusedUIElement" of p\n'
            '    set r to value of attribute "AXRole" of fe\n'
            '    return (name of p) & "|||" & (r as string)\n'
            '  on error\n'
            '    return (name of p) & "|||NONE"\n'
            '  end try\n'
            'end tell'
        )
        ok_f, focus_out = _run_osascript(focus_script, timeout=5)
        focused_role = ""
        if ok_f and "|||" in focus_out:
            _fp, focused_role = focus_out.split("|||", 1)
            focused_role = focused_role.strip()
        non_editable_roles = {"AXWindow", "AXGroup", "AXScrollArea", "AXSplitGroup", "AXApplication", "AXButton", "AXToolbar", "NONE"}
        if focused_role in non_editable_roles:
            return {
                "ok": False,
                "focus_missing": True,
                "focused_role": focused_role,
                "app": norm_app or "app attiva",
                "error": (
                    f"Ho portato '{norm_app or 'l app'}' in primo piano, ma nessuna casella di testo ha il focus "
                    f"(elemento attivo: {focused_role}), quindi incollare non scriverebbe nulla. "
                    "Guarda prima lo schermo con see_screen e clicca esattamente dentro la casella di testo con control_mouse(action='click'), "
                    "oppure chiedi a David di cliccare nella casella prima di scrivere."
                ),
            }
        if bool(human_typing):
            # Digitazione umana carattere per carattere (max 600 caratteri per non bloccare troppo a lungo)
            chunk = txt[:600]
            lines = chunk.split("\n")
            as_lines = ['tell application "System Events"']
            for idx_l, ln in enumerate(lines):
                for ch in ln:
                    as_lines.append(f'  keystroke "{_as_escape(ch)}"')
                    as_lines.append("  delay 0.04")
                if idx_l < len(lines) - 1:
                    as_lines.append("  key code 36")
                    as_lines.append("  delay 0.08")
            as_lines.append("end tell")
            ok, err = _run_osascript("\n".join(as_lines), timeout=35)
            return {
                "ok": ok,
                "app": norm_app or "app attiva",
                "human_typing": True,
                "typed": chunk[:120],
                "message": f"Ho digitato il testo a velocità umana in {norm_app or 'app attiva'}." if ok else err,
            }
        act_line = f'tell application "{_as_escape(norm_app)}" to activate\ndelay 0.2\n' if norm_app else ""
        script = (
            f"{act_line}"
            f'set the clipboard to "{_as_escape(txt)}"\n'
            'tell application "System Events"\n'
            '  keystroke "v" using command down\n'
            'end tell'
        )
        ok, err = _run_osascript(script, timeout=10)
        return {
            "ok": ok,
            "app": norm_app or "app attiva",
            "typed": txt[:120],
            "message": f"Ho scritto il testo in {norm_app or 'app attiva'}." if ok else err,
        }

    if action == "inspect_app_window":
        script = (
            'tell application "System Events"\n'
            + (
                f'  set proc to first application process whose name is "{_as_escape(norm_app)}"\n'
                if norm_app
                else '  set proc to first application process whose frontmost is true\n'
            )
            + '  set pName to name of proc\n'
            '  set winNames to ""\n'
            '  try\n'
            '    set winNames to (name of every window of proc) as string\n'
            '  end try\n'
            '  set menuNames to ""\n'
            '  try\n'
            '    set menuNames to (name of every menu bar item of menu bar 1 of proc) as string\n'
            '  end try\n'
            '  set btnNames to ""\n'
            '  try\n'
            '    set btnNames to (name of every button of window 1 of proc) as string\n'
            '  end try\n'
            '  return pName & "|||" & winNames & "|||" & menuNames & "|||" & btnNames\n'
            'end tell'
        )
        ok, out = _run_osascript(script, timeout=10)
        if not ok:
            return {"ok": False, "error": out}
        parts = out.split("|||")
        return {
            "ok": True,
            "app": parts[0] if len(parts) > 0 else norm_app,
            "windows": parts[1] if len(parts) > 1 else "",
            "menus": parts[2] if len(parts) > 2 else "",
            "buttons": parts[3] if len(parts) > 3 else "",
        }

    if action == "click_menu":
        if not norm_app or not menu_name or not target:
            return {"ok": False, "error": "Specifica app_name, menu_name (es. 'File') e target (voce del menu)."}
        blocked = check_red_zone(text=target)
        if blocked:
            return {"ok": False, "blocked_red_zone": True, "error": blocked}
        script = (
            f'tell application "{_as_escape(norm_app)}" to activate\n'
            'delay 0.2\n'
            'tell application "System Events"\n'
            f'  tell process "{_as_escape(norm_app)}"\n'
            f'    click menu item "{_as_escape(target)}" of menu 1 of menu bar item "{_as_escape(menu_name)}" of menu bar 1\n'
            '  end tell\n'
            'end tell'
        )
        ok, err = _run_osascript(script, timeout=10)
        return {
            "ok": ok,
            "app": norm_app,
            "menu": f"{menu_name} → {target}",
            "message": f"Ho cliccato '{menu_name} → {target}' in {norm_app}." if ok else err,
        }

    if action == "click_button":
        if not target:
            return {"ok": False, "error": "Specifica il nome del pulsante da cliccare in 'target'."}
        blocked = check_red_zone(text=target)
        if blocked:
            return {"ok": False, "blocked_red_zone": True, "error": blocked}
        proc_sel = (
            f'first application process whose name is "{_as_escape(norm_app)}"'
            if norm_app
            else "first application process whose frontmost is true"
        )
        script = (
            (f'tell application "{_as_escape(norm_app)}" to activate\ndelay 0.2\n' if norm_app else "")
            + 'tell application "System Events"\n'
            f'  set proc to {proc_sel}\n'
            f'  click (first button of window 1 of proc whose name contains "{_as_escape(target)}")\n'
            'end tell'
        )
        ok, err = _run_osascript(script, timeout=10)
        return {
            "ok": ok,
            "button": target,
            "message": f"Ho cliccato il pulsante '{target}'." if ok else err,
        }

    return {"ok": False, "error": f"Azione UI non riconosciuta: {action}"}


# ==============================================================================
# CONTROLLO MOUSE FISICO & DISEGNO A MANO LIBERA (CoreGraphics nativo macOS)
# ==============================================================================
class _CGPoint(ctypes.Structure):
    _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]


_CG_HANDLE = None


def _get_cg_handle():
    global _CG_HANDLE
    if _CG_HANDLE is not None:
        return _CG_HANDLE
    if sys.platform != "darwin":
        return None
    try:
        cg = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
        cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        app_svc = ctypes.CDLL("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")

        cg.CGMainDisplayID.restype = ctypes.c_uint32
        cg.CGDisplayPixelsWide.argtypes = [ctypes.c_uint32]
        cg.CGDisplayPixelsWide.restype = ctypes.c_size_t
        cg.CGDisplayPixelsHigh.argtypes = [ctypes.c_uint32]
        cg.CGDisplayPixelsHigh.restype = ctypes.c_size_t
        cg.CGEventCreate.argtypes = [ctypes.c_void_p]
        cg.CGEventCreate.restype = ctypes.c_void_p
        cg.CGEventGetLocation.argtypes = [ctypes.c_void_p]
        cg.CGEventGetLocation.restype = _CGPoint
        cg.CGEventCreateMouseEvent.argtypes = [
            ctypes.c_void_p,
            ctypes.c_uint32,
            _CGPoint,
            ctypes.c_uint32,
        ]
        cg.CGEventCreateMouseEvent.restype = ctypes.c_void_p
        cg.CGEventSetIntegerValueField.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int64]
        cg.CGEventSetIntegerValueField.restype = None
        cg.CGEventPost.argtypes = [ctypes.c_uint32, ctypes.c_void_p]
        cg.CGEventPost.restype = None
        cf.CFRelease.argtypes = [ctypes.c_void_p]
        cf.CFRelease.restype = None
        app_svc.AXIsProcessTrusted.restype = ctypes.c_bool

        _CG_HANDLE = (cg, cf, app_svc)
        return _CG_HANDLE
    except Exception:
        return None


def _get_screen_size():
    handle = _get_cg_handle()
    if not handle:
        return 1440, 900
    cg, _, _ = handle
    did = cg.CGMainDisplayID()
    return int(cg.CGDisplayPixelsWide(did)) or 1440, int(cg.CGDisplayPixelsHigh(did)) or 900


def _get_cursor_pos():
    handle = _get_cg_handle()
    if not handle:
        return 0.0, 0.0
    cg, cf, _ = handle
    ev = cg.CGEventCreate(None)
    if not ev:
        return 0.0, 0.0
    try:
        pt = cg.CGEventGetLocation(ev)
        return float(pt.x), float(pt.y)
    finally:
        cf.CFRelease(ev)


def _post_mouse_event(ev_type, x, y, button=0, click_state=1):
    handle = _get_cg_handle()
    if not handle:
        return False
    cg, cf, _ = handle
    ev = cg.CGEventCreateMouseEvent(None, ev_type, _CGPoint(float(x), float(y)), button)
    if not ev:
        return False
    try:
        if click_state > 1:
            cg.CGEventSetIntegerValueField(ev, 1, int(click_state))
        cg.CGEventPost(0, ev)
        return True
    finally:
        cf.CFRelease(ev)


def _mouse_failsafe_triggered():
    cx, cy = _get_cursor_pos()
    return cx <= 4.0 and cy <= 4.0


def _smooth_move_mouse(x0, y0, x1, y1, dragging=False, step_px=10.0, delay=0.005):
    dist = math.hypot(x1 - x0, y1 - y0)
    steps = max(1, min(140, int(dist / max(2.0, step_px))))
    ev_type = 6 if dragging else 5  # 6=kCGEventLeftMouseDragged, 5=kCGEventMouseMoved
    for i in range(1, steps + 1):
        t = i / steps
        nx = x0 + (x1 - x0) * t
        ny = y0 + (y1 - y0) * t
        _post_mouse_event(ev_type, nx, ny, button=0)
        time.sleep(delay)


def _generate_shape_strokes(shape, cx=500.0, cy=500.0, size=220.0):
    """Genera tracciati puliti (coordinate normalizzate 0..1000) per forme rapide."""
    s = (shape or "").strip().lower()
    r = max(25.0, min(420.0, float(size or 220.0) / 2.0))
    if s in ("circle", "cerchio"):
        pts = [
            [cx + r * math.cos(2 * math.pi * i / 36), cy + r * math.sin(2 * math.pi * i / 36)]
            for i in range(37)
        ]
        return [pts]
    if s in ("square", "quadrato", "rettangolo"):
        return [[
            [cx - r, cy - r], [cx + r, cy - r], [cx + r, cy + r], [cx - r, cy + r], [cx - r, cy - r]
        ]]
    if s in ("triangle", "triangolo"):
        return [[
            [cx, cy - r], [cx + r, cy + r], [cx - r, cy + r], [cx, cy - r]
        ]]
    if s in ("star", "stella"):
        pts = []
        for i in range(11):
            ang = -math.pi / 2 + i * math.pi / 5
            rad = r if i % 2 == 0 else r * 0.42
            pts.append([cx + rad * math.cos(ang), cy + rad * math.sin(ang)])
        return [pts]
    if s in ("heart", "cuore"):
        pts = []
        for i in range(41):
            t = 2 * math.pi * i / 40
            hx = 16 * (math.sin(t) ** 3)
            hy = -(13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t))
            pts.append([cx + hx * (r / 17.0), cy + hy * (r / 17.0)])
        return [pts]
    if s in ("house", "casa", "casetta"):
        base = [[cx - r, cy], [cx - r, cy + r], [cx + r, cy + r], [cx + r, cy], [cx - r, cy]]
        roof = [[cx - r * 1.15, cy], [cx, cy - r * 1.05], [cx + r * 1.15, cy]]
        door = [
            [cx - r * 0.25, cy + r],
            [cx - r * 0.25, cy + r * 0.42],
            [cx + r * 0.25, cy + r * 0.42],
            [cx + r * 0.25, cy + r],
        ]
        win = [
            [cx + r * 0.42, cy + r * 0.22],
            [cx + r * 0.78, cy + r * 0.22],
            [cx + r * 0.78, cy + r * 0.55],
            [cx + r * 0.42, cy + r * 0.55],
            [cx + r * 0.42, cy + r * 0.22],
        ]
        return [base, roof, door, win]
    if s in ("smiley", "faccina", "sorriso"):
        head = [
            [cx + r * math.cos(2 * math.pi * i / 36), cy + r * math.sin(2 * math.pi * i / 36)]
            for i in range(37)
        ]
        eye_l = [[cx - r * 0.35, cy - r * 0.28], [cx - r * 0.35, cy - r * 0.16]]
        eye_r = [[cx + r * 0.35, cy - r * 0.28], [cx + r * 0.35, cy - r * 0.16]]
        smile = [
            [cx + r * 0.55 * math.cos(a), cy + r * 0.08 + r * 0.48 * math.sin(a)]
            for a in [math.pi * (0.18 + 0.64 * i / 16) for i in range(17)]
        ]
        return [head, eye_l, eye_r, smile]
    if s in ("arrow", "freccia"):
        shaft = [[cx - r, cy], [cx + r, cy]]
        head = [[cx + r * 0.55, cy - r * 0.38], [cx + r, cy], [cx + r * 0.55, cy + r * 0.38]]
        return [shaft, head]
    return []


def control_mouse(
    action,
    x=None,
    y=None,
    to_x=None,
    to_y=None,
    coord_space="normalized",
    shape="",
    size=220,
    strokes=None,
):
    """Muove fisicamente il cursore del mouse su macOS (indicare, cliccare, trascinare, disegnare a mano libera)."""
    action = (action or "").strip().lower()
    handle = _get_cg_handle()
    if not handle:
        return {"ok": False, "error": "CoreGraphics non disponibile su questo sistema."}
    _, _, app_svc = handle
    trusted = bool(app_svc.AXIsProcessTrusted())
    scr_w, scr_h = _get_screen_size()
    cur_x, cur_y = _get_cursor_pos()

    if action == "get_screen_info":
        return {
            "ok": True,
            "screen_width": scr_w,
            "screen_height": scr_h,
            "cursor_x": round(cur_x, 1),
            "cursor_y": round(cur_y, 1),
            "accessibility_trusted": trusted,
            "screen_recording_trusted": _has_screen_capture_permission(),
        }

    if not trusted:
        return {
            "ok": False,
            "error": (
                "macOS richiede il permesso 'Accessibilità' per muovere il mouse da Jarvis "
                "(Impostazioni di Sistema → Privacy e sicurezza → Accessibilità → attiva Python/Jarvis)."
            ),
        }

    def to_px(vx, vy):
        fx = float(vx if vx is not None else 500.0)
        fy = float(vy if vy is not None else 500.0)
        if str(coord_space or "normalized").lower() == "pixels":
            px = max(2.0, min(scr_w - 2.0, fx))
            py = max(2.0, min(scr_h - 2.0, fy))
        else:
            px = max(2.0, min(scr_w - 2.0, (fx / 1000.0) * scr_w))
            py = max(2.0, min(scr_h - 2.0, (fy / 1000.0) * scr_h))
        return px, py

    # Guardrail Zona Rossa prima di qualsiasi clic fisico sul browser attivo
    if action in ("click", "double_click", "right_click"):
        try:
            br = _detect_running_browser()
            tab = _pick_target_tab(br)
            if tab:
                blocked = check_red_zone(url=tab.get("url", ""))
                if blocked:
                    return {"ok": False, "blocked_red_zone": True, "error": blocked}
        except Exception:
            pass

    if action == "move":
        px, py = to_px(x, y)
        _smooth_move_mouse(cur_x, cur_y, px, py, dragging=False, step_px=14.0, delay=0.004)
        return {"ok": True, "action": "move", "x": round(px, 1), "y": round(py, 1), "message": f"Ho spostato il mouse alle coordinate ({int(px)}, {int(py)})."}

    if action == "point_to":
        px, py = to_px(x, y)
        _smooth_move_mouse(cur_x, cur_y, px, py, dragging=False, step_px=14.0, delay=0.005)
        # Disegna un piccolo cerchio visivo col cursore (senza cliccare) per attirare subito l'occhio!
        rad = 26.0
        for i in range(25):
            ang = 2 * math.pi * i / 24
            _post_mouse_event(5, px + rad * math.cos(ang), py + rad * math.sin(ang), button=0)
            time.sleep(0.012)
        _post_mouse_event(5, px, py, button=0)
        return {
            "ok": True,
            "action": "point_to",
            "x": round(px, 1),
            "y": round(py, 1),
            "message": f"Ho portato il puntatore del mouse sul punto ({int(px)}, {int(py)}) cerchiandolo per indicartelo.",
        }

    if action in ("click", "double_click", "right_click"):
        px, py = to_px(x, y)
        _smooth_move_mouse(cur_x, cur_y, px, py, dragging=False, step_px=16.0, delay=0.004)
        time.sleep(0.04)
        if action == "right_click":
            _post_mouse_event(3, px, py, button=1)
            time.sleep(0.03)
            _post_mouse_event(4, px, py, button=1)
        elif action == "double_click":
            _post_mouse_event(1, px, py, button=0, click_state=1)
            time.sleep(0.025)
            _post_mouse_event(2, px, py, button=0, click_state=1)
            time.sleep(0.04)
            _post_mouse_event(1, px, py, button=0, click_state=2)
            time.sleep(0.025)
            _post_mouse_event(2, px, py, button=0, click_state=2)
        else:
            _post_mouse_event(1, px, py, button=0)
            time.sleep(0.03)
            _post_mouse_event(2, px, py, button=0)
        return {"ok": True, "action": action, "x": round(px, 1), "y": round(py, 1), "message": f"Ho eseguito {action} alle coordinate ({int(px)}, {int(py)})."}

    if action == "drag":
        sx, sy = to_px(x, y)
        ex, ey = to_px(to_x if to_x is not None else x, to_y if to_y is not None else y)
        _smooth_move_mouse(cur_x, cur_y, sx, sy, dragging=False, step_px=16.0, delay=0.004)
        time.sleep(0.04)
        _post_mouse_event(1, sx, sy, button=0)
        try:
            time.sleep(0.03)
            _smooth_move_mouse(sx, sy, ex, ey, dragging=True, step_px=8.0, delay=0.006)
        finally:
            time.sleep(0.02)
            _post_mouse_event(2, ex, ey, button=0)
        return {"ok": True, "action": "drag", "from": [round(sx, 1), round(sy, 1)], "to": [round(ex, 1), round(ey, 1)], "message": "Trascinamento completato."}

    if action == "draw_strokes":
        stroke_list = []
        if shape:
            cx_n = float(x if x is not None else 500.0)
            cy_n = float(y if y is not None else 500.0)
            stroke_list = _generate_shape_strokes(shape, cx=cx_n, cy=cy_n, size=float(size or 220.0))
        elif isinstance(strokes, list):
            stroke_list = strokes
        if not stroke_list:
            return {"ok": False, "error": "Specifica 'shape' (es. 'house', 'star', 'heart', 'smiley', 'circle') oppure una lista 'strokes' di punti [[x,y], ...]."}

        drawn_strokes = 0
        total_points = 0
        aborted = False
        last_px, last_py = cur_x, cur_y
        for st in stroke_list[:30]:
            if not isinstance(st, list) or len(st) < 2:
                continue
            if _mouse_failsafe_triggered():
                aborted = True
                break
            pts_px = []
            for pt in st[:120]:
                if isinstance(pt, (list, tuple)) and len(pt) >= 2:
                    pts_px.append(to_px(pt[0], pt[1]))
            if len(pts_px) < 2:
                continue
            start_x, start_y = pts_px[0]
            _smooth_move_mouse(last_px, last_py, start_x, start_y, dragging=False, step_px=20.0, delay=0.003)
            time.sleep(0.035)
            _post_mouse_event(1, start_x, start_y, button=0)
            px_curr, py_curr = start_x, start_y
            try:
                time.sleep(0.025)
                for nx, ny in pts_px[1:]:
                    if total_points >= 600:
                        break
                    _smooth_move_mouse(px_curr, py_curr, nx, ny, dragging=True, step_px=8.0, delay=0.005)
                    px_curr, py_curr = nx, ny
                    total_points += 1
            finally:
                time.sleep(0.025)
                _post_mouse_event(2, px_curr, py_curr, button=0)
            last_px, last_py = px_curr, py_curr
            drawn_strokes += 1
            if total_points >= 600:
                break

        return {
            "ok": True,
            "action": "draw_strokes",
            "shape": shape or "custom",
            "strokes_drawn": drawn_strokes,
            "aborted_by_failsafe": aborted,
            "message": (
                "Disegno interrotto perché hai spostato il mouse nell'angolo in alto a sinistra."
                if aborted
                else f"Ho completato il disegno a mano libera ({drawn_strokes} tratti)."
            ),
        }

    return {"ok": False, "error": f"Azione mouse non riconosciuta: {action}"}


# ==============================================================================
# ESECUZIONE & TEST CODICE SICURA (Agente Sviluppatore)
# ==============================================================================
_DEV_ALLOWED_BINARIES = {
    "python3", "python", "node", "npm", "npx", "git", "pytest", "ls", "pwd", "cat", "head", "tail", "wc", "tsc", "eslint",
}
_DEV_BLOCKED_PATTERNS = (
    r"\brm\b", r"\bsudo\b", r"\bmkfs\b", r"\bdd\b", r"\bchmod\b", r"\bchown\b",
    r"\bshutdown\b", r"\breboot\b", r"\bkill\b", r"\bkillall\b", r"\blaunchctl\b",
    r"\bdiskutil\b", r"\bcurl\b.*\|", r"\bwget\b.*\|", r">\s*/", r"\beval\b",
    r";", r"&&", r"\|\|", r"`", r"\$\(",
)


def run_dev_command(command, folder="Desktop"):
    """Esegue un comando di sviluppo sicuro (Python, Node, npm, git) nella cartella progetto scelta."""
    cmd_str = (command or "").strip()
    if not cmd_str or len(cmd_str) > 400:
        return {"ok": False, "error": "Comando mancante o troppo lungo."}
    for pat in _DEV_BLOCKED_PATTERNS:
        if re.search(pat, cmd_str, re.IGNORECASE):
            return {
                "ok": False,
                "error": "Comando bloccato per sicurezza: sono consentiti solo comandi singoli di sviluppo (python3, node, npm, pytest, git).",
            }
    try:
        tokens = shlex.split(cmd_str)
    except ValueError as err:
        return {"ok": False, "error": f"Sintassi comando non valida: {err}"}
    if not tokens:
        return {"ok": False, "error": "Comando vuoto."}
    binary = Path(tokens[0]).name.lower()
    if binary not in _DEV_ALLOWED_BINARIES:
        return {
            "ok": False,
            "error": f"Eseguibile '{tokens[0]}' non consentito. Permessi: {', '.join(sorted(_DEV_ALLOWED_BINARIES))}.",
        }
    if binary == "git" and len(tokens) >= 2 and tokens[1].lower() in ("push", "reset", "clean", "rebase", "force"):
        return {"ok": False, "error": f"Sottocomando 'git {tokens[1]}' bloccato per sicurezza."}

    cwd_path = _resolve_user_target(folder=folder or "Desktop", query="")
    if _is_protected_path(cwd_path):
        return {"ok": False, "error": "Cartella protetta: esecuzione non consentita qui."}

    # Ottimizzazione & sicurezza automatica per 'git clone':
    # 1) Forza --depth 1 --single-branch (scarica in 2-5s invece di andare in timeout su repo enormi come crewAI!)
    # 2) Disabilita prompt credenziali interattivi (GIT_TERMINAL_PROMPT=0)
    # 3) Pulisce eventuali cartelle rotte lasciate da un clone fallito (contenenti solo .git)
    is_git_clone = binary == "git" and len(tokens) >= 3 and tokens[1].lower() == "clone"
    clone_target_dir = None
    if is_git_clone:
        has_depth = any(t == "--depth" or t.startswith("--depth=") for t in tokens)
        if not has_depth:
            tokens = [tokens[0], tokens[1], "--depth", "1", "--single-branch"] + tokens[2:]
        # Individua la cartella di destinazione del clone
        pos_args = [t for t in tokens[2:] if not t.startswith("-")]
        # Rimuovi eventuale valore di flag come '--depth 1'
        filtered_pos = []
        skip_next = False
        for t in tokens[2:]:
            if skip_next:
                skip_next = False
                continue
            if t in ("--depth", "-b", "--branch", "-o", "--origin"):
                skip_next = True
                continue
            if not t.startswith("-"):
                filtered_pos.append(t)
        if len(filtered_pos) >= 2:
            dest_arg = filtered_pos[1]
            clone_target_dir = Path(dest_arg).expanduser() if dest_arg.startswith(("/", "~")) else (cwd_path / dest_arg)
        elif len(filtered_pos) == 1:
            repo_tail = filtered_pos[0].rstrip("/").split("/")[-1]
            if repo_tail.endswith(".git"):
                repo_tail = repo_tail[:-4]
            if repo_tail:
                clone_target_dir = cwd_path / repo_tail
        # Se esiste già una cartella rotta con SOLO .git da un clone interrotto precedente, puliscila prima di riclonare
        if clone_target_dir and clone_target_dir.is_dir() and not _is_protected_path(clone_target_dir):
            try:
                children = [p.name for p in clone_target_dir.iterdir()]
                if children in ([], [".git"]):
                    shutil.rmtree(str(clone_target_dir), ignore_errors=True)
            except Exception:
                pass

    env = dict(os.environ)
    env["PATH"] = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:" + env.get("PATH", "")
    env["GIT_TERMINAL_PROMPT"] = "0"
    exec_cwd = str(cwd_path) if cwd_path.exists() and cwd_path.is_dir() else str(Path.home())

    if is_git_clone and os.environ.get("JARVIS_SYNC_GIT_CLONE") != "1":
        # Per 'git clone' (repo anche >100 MB come crewAI): gira in thread con timeout 180s,
        # attende fino a 12s in sincrono e, se ancora in corso, completa in background senza ucciderlo!
        box = {"result": None}
        done_ev = threading.Event()

        def _clone_worker():
            try:
                proc = subprocess.run(
                    tokens,
                    cwd=exec_cwd,
                    capture_output=True,
                    text=True,
                    timeout=180,
                    env=env,
                )
                ok_c = proc.returncode == 0
                stdout_c = (proc.stdout or "")[:4000]
                stderr_c = (proc.stderr or "")[:2000]
                if not ok_c and clone_target_dir and clone_target_dir.is_dir():
                    try:
                        children = [p.name for p in clone_target_dir.iterdir()]
                        if children in ([], [".git"]):
                            shutil.rmtree(str(clone_target_dir), ignore_errors=True)
                    except Exception:
                        pass
                out = {
                    "ok": ok_c,
                    "returncode": proc.returncode,
                    "cwd": exec_cwd,
                    "command": " ".join(tokens),
                    "stdout": stdout_c,
                    "stderr": stderr_c,
                }
                if not ok_c:
                    err_detail = (stderr_c or stdout_c or f"Exit code {proc.returncode}").strip()
                    if "could not read Username" in err_detail or "not found" in err_detail.lower():
                        out["error"] = (
                            f"Repository GitHub non trovato o privato (controlla l'URL esatto nella pagina del browser con read_active_tab!): {err_detail[:350]}"
                        )
                    else:
                        out["error"] = err_detail[:450]
                elif clone_target_dir and clone_target_dir.is_dir():
                    files_cnt = sum(1 for p in clone_target_dir.iterdir() if p.name != ".git")
                    out["cloned_path"] = str(clone_target_dir)
                    out["top_level_items"] = files_cnt
                    out["message"] = f"Repository clonato con successo in '{clone_target_dir}' ({files_cnt} elementi principali)."
                box["result"] = out
            except subprocess.TimeoutExpired:
                if clone_target_dir and clone_target_dir.is_dir():
                    try:
                        children = [p.name for p in clone_target_dir.iterdir()]
                        if children in ([], [".git"]):
                            shutil.rmtree(str(clone_target_dir), ignore_errors=True)
                    except Exception:
                        pass
                box["result"] = {"ok": False, "error": "Timeout (180s) durante il download del repository Git."}
            except Exception as exc:
                box["result"] = {"ok": False, "error": f"Errore git clone: {exc}"}
            finally:
                done_ev.set()

        t = threading.Thread(target=_clone_worker, daemon=True)
        t.start()
        if done_ev.wait(timeout=12.0):
            return box["result"]
        return {
            "ok": True,
            "status": "cloning_in_background",
            "cloned_path": str(clone_target_dir) if clone_target_dir else exec_cwd,
            "command": " ".join(tokens),
            "message": (
                f"Il repository è grande: lo sto scaricando in background in '{clone_target_dir or exec_cwd}' "
                "senza bloccare la connessione. Tra circa 30-60 secondi lo troverai completo sul Desktop (puoi verificare con manage_files list_folder)."
            ),
        }

    try:
        proc = subprocess.run(
            tokens,
            cwd=exec_cwd,
            capture_output=True,
            text=True,
            timeout=35,
            env=env,
        )
        ok = proc.returncode == 0
        stdout_s = (proc.stdout or "")[:4000]
        stderr_s = (proc.stderr or "")[:2000]
        if not ok and is_git_clone and clone_target_dir and clone_target_dir.is_dir():
            try:
                children = [p.name for p in clone_target_dir.iterdir()]
                if children in ([], [".git"]):
                    shutil.rmtree(str(clone_target_dir), ignore_errors=True)
            except Exception:
                pass
        res = {
            "ok": ok,
            "returncode": proc.returncode,
            "cwd": exec_cwd,
            "command": " ".join(tokens),
            "stdout": stdout_s,
            "stderr": stderr_s,
        }
        if not ok:
            err_detail = (stderr_s or stdout_s or f"Exit code {proc.returncode}").strip()
            if is_git_clone and ("could not read Username" in err_detail or "Repository not found" in err_detail or "not found" in err_detail.lower()):
                res["error"] = (
                    f"Repository GitHub non trovato o privato (controlla l'URL esatto nella pagina del browser con read_active_tab!): {err_detail[:350]}"
                )
            else:
                res["error"] = err_detail[:450]
        elif is_git_clone and clone_target_dir and clone_target_dir.is_dir():
            files_cnt = sum(1 for _ in clone_target_dir.iterdir() if _.name != ".git")
            res["cloned_path"] = str(clone_target_dir)
            res["top_level_items"] = files_cnt
            res["message"] = f"Repository clonato con successo in '{clone_target_dir}' ({files_cnt} elementi principali)."
        return res
    except subprocess.TimeoutExpired:
        if is_git_clone and clone_target_dir and clone_target_dir.is_dir():
            try:
                children = [p.name for p in clone_target_dir.iterdir()]
                if children in ([], [".git"]):
                    shutil.rmtree(str(clone_target_dir), ignore_errors=True)
            except Exception:
                pass
        return {
            "ok": False,
            "error": "Timeout (35s) durante l'esecuzione del comando sul MacBook Pro (il computer e il tunnel SSH funzionano normalmente, ma il comando era troppo lento).",
        }
    except Exception as e:
        return {"ok": False, "error": f"Errore esecuzione comando: {e}"}


# ==============================================================================
# AGENTE APPROFONDITO APPLE MAIL & ESPORTAZIONE GOOGLE DRIVE (manage_mail)
# ==============================================================================
_PYTHON_APP_FDA_PATH = (
    "/Library/Developer/CommandLineTools/Library/Frameworks/"
    "Python3.framework/Versions/3.9/Resources/Python.app"
)
_MAIL_LOCK = threading.Lock()
_MAIL_EMLX_CACHE = {"root": "", "built_at": 0.0, "emlx_map": {}, "att_map": {}}
_MAIL_EXPORT_JOBS = {}

_MAIL_EXCLUDED_MAILBOX_HINTS = (
    "trash", "deleted", "bin", "cestino", "eliminat",
    "junk", "spam", "indesiderat", "draft", "bozz", "outbox",
)
_MAIL_ALL_MAIL_HINTS = (
    "all mail", "tutti i messaggi", "tutta la posta", "archive", "archivio",
)
_MAIL_DOC_EXTENSIONS = {
    ".pdf", ".xml", ".p7m", ".doc", ".docx", ".xls", ".xlsx", ".csv",
    ".odt", ".ods", ".rtf", ".txt", ".zip", ".rar", ".7z", ".eml",
    ".pages", ".numbers", ".key", ".ppt", ".pptx", ".heic", ".tiff", ".tif",
}
_MAIL_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}


def _norm_mail_text(text):
    raw = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode("ascii").lower()
    return re.sub(r"\s+", " ", raw).strip()


def _italian_token_variants(token):
    """Genera varianti singolare/plurale precise in italiano senza falsi positivi
    (es. 'ricevuta' <-> 'ricevute', MAI 'ricevuto' come in 'hai ricevuto questa email'!)."""
    t = token.strip().lower()
    variants = [t]
    if len(t) >= 5 and t.isalpha():
        if t.endswith("e"):
            variants.append(t[:-1] + "a")
            variants.append(t[:-1] + "i")
        elif t.endswith("a"):
            variants.append(t[:-1] + "e")
        elif t.endswith("i"):
            variants.append(t[:-1] + "o")
            variants.append(t[:-1] + "e")
        elif t.endswith("o"):
            variants.append(t[:-1] + "i")
        elif t.endswith("s") and not t.endswith("ss"):
            variants.append(t[:-1])
        else:
            variants.append(t + "s")
    return list(dict.fromkeys(variants))


def _compile_mail_query(query):
    """Compila una query in rami OR separati da '|' dove ogni ramo richiede tutti i suoi token (AND)."""
    q = _norm_mail_text(query)
    if not q:
        return []
    branches = []
    for raw_branch in q.split("|"):
        tokens = [tok for tok in re.split(r"[\s,;]+", raw_branch.strip()) if len(tok) >= 2]
        if tokens:
            compiled_toks = []
            for tok in tokens:
                vars_list = _italian_token_variants(tok)
                # Pattern a confine parola così 'ricevuta/ricevute' non matcha 'ricevuto'
                pat = re.compile(
                    r"(?<![a-z0-9])(?:" + "|".join(re.escape(v) for v in vars_list) + r")(?![a-z0-9])"
                )
                compiled_toks.append((vars_list, pat))
            branches.append(compiled_toks)
    return branches


def _matches_compiled_query(haystack_norm, compiled_branches):
    if not compiled_branches:
        return True
    if not haystack_norm:
        return False
    for branch in compiled_branches:
        if all(
            any(var in haystack_norm for var in vars_list) and bool(pat.search(haystack_norm))
            for vars_list, pat in branch
        ):
            return True
    return False


def _find_mail_version_dir():
    """Individua la cartella Apple Mail più recente (es. ~/Library/Mail/V10) contenente Envelope Index.
    Restituisce (version_dir, envelope_index_path, error_dict_or_None)."""
    env_mail = os.environ.get("JARVIS_MAIL_ROOT", "").strip()
    mail_root = Path(env_mail).expanduser() if env_mail else (Path.home() / "Library" / "Mail")
    try:
        if not mail_root.exists():
            return None, None, {
                "ok": False,
                "error": f"Cartella Apple Mail non trovata ({mail_root}). Verifica che l'app Mail sia configurata sul MacBook Pro.",
            }
        entries = list(mail_root.iterdir())
    except PermissionError:
        return None, None, {
            "ok": False,
            "full_disk_access_missing": True,
            "permission_missing": True,
            "python_app_path": _PYTHON_APP_FDA_PATH,
            "error": (
                "macOS sta bloccando l'accesso al database di Apple Mail perché manca il permesso "
                "'Accesso completo al disco' (Full Disk Access) per Python.app. "
                "Vai in Impostazioni di Sistema → Privacy e sicurezza → Accesso completo al disco, "
                f"aggiungi e attiva Python.app ({_PYTHON_APP_FDA_PATH}), poi riavvia il servizio locale di Jarvis."
            ),
        }
    except Exception as e:
        return None, None, {"ok": False, "error": f"Errore accesso cartella Mail: {e}"}

    # Caso diretto (es. fixture di test con MailData direttamente in JARVIS_MAIL_ROOT)
    direct_idx = mail_root / "MailData" / "Envelope Index"
    try:
        if direct_idx.is_file():
            return mail_root, direct_idx, None
    except PermissionError:
        pass

    v_dirs = []
    for p in entries:
        m = re.fullmatch(r"V(\d+)", p.name, flags=re.IGNORECASE)
        if m:
            v_dirs.append((int(m.group(1)), p))
    v_dirs.sort(key=lambda item: item[0], reverse=True)
    for _ver, vdir in v_dirs:
        idx = vdir / "MailData" / "Envelope Index"
        try:
            if idx.is_file():
                return vdir, idx, None
        except PermissionError:
            return None, None, {
                "ok": False,
                "full_disk_access_missing": True,
                "permission_missing": True,
                "python_app_path": _PYTHON_APP_FDA_PATH,
                "error": (
                    "macOS sta bloccando la lettura di MailData/Envelope Index: manca il permesso "
                    "'Accesso completo al disco' per Python.app in Impostazioni di Sistema → Privacy e sicurezza."
                ),
            }
    return None, None, {
        "ok": False,
        "error": f"Database 'Envelope Index' di Apple Mail non trovato dentro {mail_root}.",
    }


def _open_mail_db_readonly(idx_path):
    """Apre Envelope Index in sola lettura senza mai bloccare Apple Mail.
    Restituisce (sqlite_connection, temp_dir_to_cleanup_or_None)."""
    uri = f"file:{urllib.parse.quote(str(idx_path))}?mode=ro"
    try:
        conn = sqlite3.connect(uri, uri=True, timeout=3.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only = ON")
        conn.execute("PRAGMA busy_timeout = 3000")
        conn.execute("SELECT 1 FROM mailboxes LIMIT 1").fetchone()
        return conn, None
    except sqlite3.OperationalError:
        pass

    # Fallback sicuro: copia temporanea di Envelope Index (+ wal/shm) se la cartella è in lock
    tmp_dir = tempfile.mkdtemp(prefix="jarvis_mail_idx_")
    try:
        dst = Path(tmp_dir) / "Envelope Index"
        shutil.copy2(str(idx_path), str(dst))
        for suffix in ("-wal", "-shm"):
            side = Path(str(idx_path) + suffix)
            if side.is_file():
                try:
                    shutil.copy2(str(side), str(dst) + suffix)
                except Exception:
                    pass
        conn = sqlite3.connect(f"file:{urllib.parse.quote(str(dst))}?mode=ro", uri=True, timeout=3.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only = ON")
        return conn, tmp_dir
    except Exception:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        raise


def _check_mail_and_drive_access():
    """Verifica istantanea in sola lettura se Mail (FDA) e Google Drive sono accessibili da questo processo."""
    mail_ok = False
    mail_err = ""
    vdir, idx_path, err = _find_mail_version_dir()
    if not err and idx_path is not None:
        tmp_dir = None
        try:
            conn, tmp_dir = _open_mail_db_readonly(idx_path)
            conn.close()
            mail_ok = True
        except Exception as e:
            mail_err = str(e)
        finally:
            if tmp_dir:
                shutil.rmtree(tmp_dir, ignore_errors=True)
    elif err:
        mail_err = err.get("error", "")

    drive_root, drive_perm_denied = _find_google_drive_root()
    drive_ok = bool(drive_root and not drive_perm_denied)
    return {
        "mail_full_disk_access": mail_ok,
        "mail_error": "" if mail_ok else mail_err,
        "google_drive_access": drive_ok,
        "google_drive_path": str(drive_root) if drive_root else "",
        "python_app_path": _PYTHON_APP_FDA_PATH,
    }


def _load_mail_accounts_map(mail_ver_dir):
    """Mappa gli UUID degli account Apple Mail a nome umano (iCloud, Google/Gmail, Outlook) e indirizzo email."""
    acc_map = {}

    # 1. Accounts4.sqlite di macOS (contiene descrizione account, username, gerarchia parent/child)
    env_acc_db = os.environ.get("JARVIS_ACCOUNTS_DB", "").strip()
    acc_db_path = Path(env_acc_db).expanduser() if env_acc_db else (Path.home() / "Library" / "Accounts" / "Accounts4.sqlite")
    try:
        if acc_db_path.is_file():
            conn = sqlite3.connect(f"file:{urllib.parse.quote(str(acc_db_path))}?mode=ro", uri=True, timeout=2.0)
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT Z_PK, ZIDENTIFIER, ZACCOUNTDESCRIPTION, ZUSERNAME, ZPARENTACCOUNT FROM ZACCOUNT"
            ).fetchall()
            by_pk = {r["Z_PK"]: dict(r) for r in rows}
            for r in rows:
                ident = str(r["ZIDENTIFIER"] or "").strip()
                if not ident:
                    continue
                desc = str(r["ZACCOUNTDESCRIPTION"] or "").strip()
                user = str(r["ZUSERNAME"] or "").strip()
                parent_pk = r["ZPARENTACCOUNT"]
                if parent_pk in by_pk:
                    parent = by_pk[parent_pk]
                    if not desc:
                        desc = str(parent.get("ZACCOUNTDESCRIPTION") or "").strip()
                    if not user:
                        user = str(parent.get("ZUSERNAME") or "").strip()
                acc_map[ident.upper()] = {"name": desc, "email": user}
            conn.close()
    except Exception:
        pass

    # 2. Eventuali plist in MailData (AccountsMap.plist / Accounts.plist)
    if mail_ver_dir is not None:
        for plist_name in ("AccountsMap.plist", "Accounts.plist"):
            pl_path = mail_ver_dir / "MailData" / plist_name
            try:
                if pl_path.is_file():
                    with pl_path.open("rb") as fh:
                        pdata = plistlib.load(fh)
                    if isinstance(pdata, dict):
                        for k, v in pdata.items():
                            if isinstance(v, dict):
                                uid = str(v.get("uniqueId") or v.get("AccountID") or k or "").strip().upper()
                                if uid and uid not in acc_map:
                                    acc_map[uid] = {
                                        "name": str(v.get("AccountName") or v.get("Description") or "").strip(),
                                        "email": str(v.get("Username") or v.get("EmailAddress") or "").strip(),
                                    }
            except Exception:
                pass

    return acc_map


def _parse_mailbox_url(url, acc_map, uuid_hints=None):
    """Decodifica una mailbox URL di Apple Mail (es. imap://<UUID>/INBOX) in (account_uuid, account_label, mailbox_name)."""
    raw = str(url or "").strip()
    parsed = urllib.parse.urlsplit(raw)
    scheme = (parsed.scheme or "").lower()
    host_uuid = urllib.parse.unquote(parsed.netloc or "").strip()
    path = urllib.parse.unquote(parsed.path or "").strip("/")

    if scheme == "local" or not host_uuid:
        return "LOCAL", "Sul mio Mac (Locale)", path or "Locale"

    key = host_uuid.upper()
    info = acc_map.get(key, {})
    name = (info.get("name") or "").strip()
    email_addr = (info.get("email") or "").strip()
    hint = (uuid_hints or {}).get(key, "")

    if not name:
        low_path = (path + " " + hint + " " + email_addr).lower()
        if "[gmail]" in low_path or "gmail" in low_path:
            name = "Google / Gmail"
        elif scheme == "ews" or any(k in low_path for k in ("outlook", "hotmail", "live.", "exchange")):
            name = "Outlook"
        elif any(k in low_path for k in ("icloud", "me.com", "mac.com")):
            name = "iCloud"
        else:
            name = email_addr or f"Account {host_uuid[:8]}"

    if email_addr and email_addr.lower() not in name.lower():
        label = f"{name} ({email_addr})"
    else:
        label = name
    return host_uuid, label, path or "INBOX"


def _account_matches_filter(account_label, account_uuid, filter_str):
    raw = _norm_mail_text(filter_str)
    if not raw or raw in ("all", "tutti", "tutte", "*"):
        return True
    hay = _norm_mail_text(f"{account_label} {account_uuid}")
    aliases = {
        "google": ("google", "gmail"),
        "gmail": ("google", "gmail"),
        "icloud": ("icloud", "me.com", "mac.com", "apple"),
        "cloud": ("icloud", "me.com", "mac.com", "apple"),
        "apple": ("icloud", "me.com", "mac.com", "apple"),
        "outlook": ("outlook", "hotmail", "live", "microsoft", "exchange", "ews"),
        "hotmail": ("outlook", "hotmail", "live", "microsoft", "exchange"),
        "live": ("outlook", "hotmail", "live", "microsoft", "exchange"),
        "exchange": ("outlook", "exchange", "ews"),
    }
    parts = [p.strip() for p in re.split(r"(?:,|;|\be\b|\band\b|\|)", raw) if p.strip()]
    for part in parts:
        cands = aliases.get(part, (part,))
        if any(c in hay for c in cands):
            return True
    return False


def _mailbox_matches_filter(mailbox_name, filter_str, flagged_val=0):
    f = _norm_mail_text(filter_str) or "all"
    mb = _norm_mail_text(mailbox_name)
    if f in ("everything", "tutto_incluso_cestino"):
        return True
    if f in ("all", "tutte", "tutti"):
        return not any(h in mb for h in _MAIL_EXCLUDED_MAILBOX_HINTS)
    if f in ("inbox", "in arrivo", "posta in arrivo", "arrivo"):
        return mb == "inbox" or mb.endswith("/inbox") or "posta in arrivo" in mb
    if f in ("sent", "inviata", "inviate", "posta inviata"):
        return any(k in mb for k in ("sent", "inviat"))
    if f in ("flagged", "contrassegnata", "contrassegnate", "stellina"):
        return bool(flagged_val)
    if f in ("archive", "archivio", "all mail", "tutti i messaggi"):
        return any(k in mb for k in _MAIL_ALL_MAIL_HINTS)
    if f in ("trash", "cestino", "deleted", "eliminati"):
        return any(k in mb for k in ("trash", "deleted", "bin", "cestino", "eliminat"))
    if f in ("junk", "spam", "indesiderata"):
        return any(k in mb for k in ("junk", "spam", "indesiderat"))
    return f in mb


def _parse_mail_date_range(year=None, date_from="", date_to=""):
    """Converte year / date_from / date_to in (start_ts, end_ts) Unix epoch (None se non limitato)."""
    start_dt = None
    end_dt = None

    y_str = str(year or "").strip()
    if y_str:
        m_range = re.fullmatch(r"(\d{4})\s*[-–/]\s*(\d{4})", y_str)
        m_single = re.search(r"\b(19\d{2}|20\d{2})\b", y_str)
        if m_range:
            y1, y2 = sorted((int(m_range.group(1)), int(m_range.group(2))))
            start_dt = datetime(y1, 1, 1, 0, 0, 0)
            end_dt = datetime(y2, 12, 31, 23, 59, 59)
        elif m_single:
            y1 = int(m_single.group(1))
            start_dt = datetime(y1, 1, 1, 0, 0, 0)
            end_dt = datetime(y1, 12, 31, 23, 59, 59)

    for raw_d, is_start in ((date_from, True), (date_to, False)):
        s = str(raw_d or "").strip()
        if not s:
            continue
        parsed_dt = None
        for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d", "%d/%m/%Y", "%Y/%m/%d"):
            try:
                parsed_dt = datetime.strptime(s[:16], fmt)
                break
            except ValueError:
                continue
        if parsed_dt is not None:
            if is_start:
                start_dt = parsed_dt.replace(hour=0, minute=0, second=0)
            else:
                end_dt = parsed_dt.replace(hour=23, minute=59, second=59)

    return (
        int(start_dt.timestamp()) if start_dt else None,
        int(end_dt.timestamp()) if end_dt else None,
    )


def _get_emlx_maps(mail_ver_dir, force_refresh=False):
    """Costruisce/riusa una mappa veloce rowid -> percorso .emlx e rowid -> cartella Attachments/{rowid}."""
    root_str = str(mail_ver_dir)
    now = time.time()
    with _MAIL_LOCK:
        if (
            not force_refresh
            and _MAIL_EMLX_CACHE["root"] == root_str
            and (now - _MAIL_EMLX_CACHE["built_at"]) < 120.0
            and _MAIL_EMLX_CACHE["emlx_map"]
        ):
            return _MAIL_EMLX_CACHE["emlx_map"], _MAIL_EMLX_CACHE["att_map"]

    emlx_map = {}
    att_map = {}
    for dirpath, dirnames, filenames in os.walk(root_str):
        base = os.path.basename(dirpath)
        if base == "MailData":
            dirnames[:] = []
            continue
        if base == "Attachments":
            for sub in list(dirnames):
                if sub.isdigit():
                    att_map[int(sub)] = os.path.join(dirpath, sub)
            dirnames[:] = []
            continue
        if base == "Messages":
            for fname in filenames:
                if fname.endswith(".emlx"):
                    stem = fname.split(".", 1)[0]
                    if stem.isdigit():
                        rid = int(stem)
                        full = os.path.join(dirpath, fname)
                        # Preferisce .emlx completo rispetto a .partial.emlx se presenti entrambi
                        if rid not in emlx_map or (
                            emlx_map[rid].endswith(".partial.emlx") and not fname.endswith(".partial.emlx")
                        ):
                            emlx_map[rid] = full
            dirnames[:] = []

    with _MAIL_LOCK:
        _MAIL_EMLX_CACHE["root"] = root_str
        _MAIL_EMLX_CACHE["built_at"] = time.time()
        _MAIL_EMLX_CACHE["emlx_map"] = emlx_map
        _MAIL_EMLX_CACHE["att_map"] = att_map
    return emlx_map, att_map


def _strip_html_to_text(html_str):
    if not html_str:
        return ""
    cleaned = re.sub(r"(?is)<(script|style|head)[^>]*>.*?</\1>", " ", html_str)
    cleaned = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>|</li>", "\n", cleaned)
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    cleaned = html_lib.unescape(cleaned)
    cleaned = re.sub(r"[ \t\r\f\v]+", " ", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def _parse_emlx_message(emlx_path):
    """Legge un file .emlx / .partial.emlx secondo il formato Apple Mail (riga 1 = byte length RFC822)
    e restituisce l'oggetto email.message.EmailMessage."""
    raw = Path(emlx_path).read_bytes()
    nl = raw.find(b"\n")
    if nl != -1 and nl < 32:
        first_line = raw[:nl].strip()
        if first_line.isdigit():
            byte_len = int(first_line)
            rfc822_bytes = raw[nl + 1 : nl + 1 + byte_len]
        else:
            rfc822_bytes = raw
    else:
        rfc822_bytes = raw
    return email.message_from_bytes(rfc822_bytes, policy=email.policy.default)


def _decode_part_text(part):
    try:
        payload = part.get_payload(decode=True)
        if payload is None:
            content = part.get_content()
            return str(content) if content else ""
        charset = part.get_content_charset() or "utf-8"
        try:
            return payload.decode(charset, errors="replace")
        except (LookupError, UnicodeDecodeError):
            return payload.decode("utf-8", errors="replace")
    except Exception:
        return ""


def _extract_emlx_body_and_attachments(emlx_path, att_dir=None, include_attachment_bytes=False):
    """Estrae intestazioni, testo pulito, HTML e lista allegati reali (sia inline MIME che esterni Attachments/{ROWID}/)."""
    msg = _parse_emlx_message(emlx_path)
    plain_chunks = []
    html_chunks = []
    attachments = []
    seen_att_names = set()

    for part in msg.walk():
        if part.is_multipart():
            continue
        ctype = (part.get_content_type() or "").lower()
        disp = (part.get_content_disposition() or "").lower()
        fname = part.get_filename()
        if fname:
            fname = str(fname).strip()

        is_attachment = (disp == "attachment") or bool(fname)
        if not is_attachment and ctype == "text/plain":
            plain_chunks.append(_decode_part_text(part))
            continue
        if not is_attachment and ctype == "text/html":
            html_chunks.append(_decode_part_text(part))
            continue

        if is_attachment:
            data = None
            try:
                data = part.get_payload(decode=True)
            except Exception:
                data = None
            size_b = len(data) if data else 0
            ext = Path(fname or "").suffix.lower()
            is_img_like = (ext in _MAIL_IMAGE_EXTENSIONS) or bool(
                re.search(r"\.(?:png|jpe?g|gif|webp|bmp)(?:-[a-f0-9]{4,})?$", fname or "", re.IGNORECASE)
            )
            cid = str(part.get("Content-ID") or "").strip()
            # Scarta pixel di tracciamento / loghi firma inline piccoli e allegati legali boilerplate
            if is_img_like and ((cid and size_b < 40_000) or (disp != "attachment" and size_b < 20_000)):
                continue
            if fname and re.match(r"^terms_of_service.*\.(?:html?|txt)$", fname, re.IGNORECASE):
                continue
            if not fname:
                if ext or ctype == "application/pdf":
                    fname = "allegato.pdf" if ctype == "application/pdf" else f"allegato_{len(attachments) + 1}.bin"
                else:
                    continue
            norm_key = fname.lower()
            if norm_key in seen_att_names and size_b == 0:
                continue
            seen_att_names.add(norm_key)
            rec = {
                "filename": fname,
                "content_type": ctype,
                "size_bytes": size_b,
                "source": "embedded_mime" if size_b > 0 else "mime_stub",
                "local_available": size_b > 0,
            }
            if include_attachment_bytes and data:
                rec["_bytes"] = data
            attachments.append(rec)

    # Allegati esterni salvati da Apple Mail per i file .partial.emlx in Attachments/{ROWID}/<part>/filename
    if att_dir and os.path.isdir(att_dir):
        for rdir, _subs, files in os.walk(att_dir):
            for fn in sorted(files):
                if fn.startswith(".") or fn.startswith("._"):
                    continue
                fpath = os.path.join(rdir, fn)
                try:
                    fsize = os.path.getsize(fpath)
                except OSError:
                    continue
                ext = Path(fn).suffix.lower()
                if ext in _MAIL_IMAGE_EXTENSIONS and fsize < 12_000:
                    continue
                # Aggiorna eventuale stub MIME già registrato con il file reale su disco
                updated = False
                for existing in attachments:
                    if existing["filename"].lower() == fn.lower():
                        existing["size_bytes"] = fsize
                        existing["source"] = "external_attachment_dir"
                        existing["local_available"] = True
                        existing["_disk_path"] = fpath
                        updated = True
                        break
                if not updated:
                    rec = {
                        "filename": fn,
                        "content_type": "application/octet-stream",
                        "size_bytes": fsize,
                        "source": "external_attachment_dir",
                        "local_available": True,
                        "_disk_path": fpath,
                    }
                    attachments.append(rec)

    plain_text = "\n".join(c for c in plain_chunks if c.strip()).strip()
    html_raw = "\n".join(c for c in html_chunks if c.strip()).strip()
    readable_text = plain_text if len(plain_text) >= 40 else (_strip_html_to_text(html_raw) or plain_text)
    return {
        "headers": {
            "subject": str(msg.get("Subject") or ""),
            "from": str(msg.get("From") or ""),
            "to": str(msg.get("To") or ""),
            "cc": str(msg.get("Cc") or ""),
            "date": str(msg.get("Date") or ""),
            "message_id_header": str(msg.get("Message-ID") or ""),
        },
        "text": readable_text,
        "html": html_raw,
        "attachments": attachments,
    }


def _safe_filename(name, max_len=90):
    cleaned = unicodedata.normalize("NFKD", str(name or "")).encode("ascii", "ignore").decode("ascii")
    cleaned = re.sub(r"[^A-Za-z0-9._ -]+", "_", cleaned)
    cleaned = re.sub(r"\s+", "_", cleaned).strip("._ ")
    if not cleaned:
        cleaned = "documento"
    if len(cleaned) > max_len:
        stem, ext = os.path.splitext(cleaned)
        cleaned = stem[: max(10, max_len - len(ext))] + ext
    return cleaned


def _render_html_to_pdf_chrome(html_str, out_pdf_path):
    """Converte HTML in PDF tramite Google Chrome headless locale (macOS). Restituisce True se riuscito."""
    chrome_bin = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
    if not os.path.isfile(chrome_bin):
        return False
    tmp_dir = tempfile.mkdtemp(prefix="jarvis_mail_pdf_")
    try:
        html_file = Path(tmp_dir) / "email.html"
        html_file.write_text(html_str, encoding="utf-8")
        proc = subprocess.run(
            [
                chrome_bin,
                "--headless=new",
                "--disable-gpu",
                "--no-pdf-header-footer",
                f"--user-data-dir={tmp_dir}/prof",
                f"--print-to-pdf={out_pdf_path}",
                html_file.as_uri(),
            ],
            capture_output=True,
            timeout=16,
        )
        return proc.returncode == 0 and Path(out_pdf_path).is_file() and Path(out_pdf_path).stat().st_size > 500
    except Exception:
        return False
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def _query_mail_index_rows(
    conn,
    acc_map,
    account="",
    mailbox="all",
    sender="",
    year=None,
    date_from="",
    date_to="",
    has_attachments=False,
    message_ids=None,
):
    """Interroga Envelope Index in modo compatibile con macOS Mail V9/V10/V11 e restituisce righe normalizzate."""
    tables = {
        r[0]
        for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    }
    msg_cols = {r[1] for r in conn.execute("PRAGMA table_info(messages)").fetchall()}
    has_subjects = "subjects" in tables and "subject" in msg_cols
    has_addresses = "addresses" in tables and "sender" in msg_cols
    has_summaries = "summaries" in tables and "summary" in msg_cols
    has_attachments_tbl = "attachments" in tables
    has_recipients_tbl = "recipients" in tables and "addresses" in tables

    # Mappa mailboxes e suggerimenti account (es. presenza [Gmail])
    mb_rows = conn.execute("SELECT ROWID, url FROM mailboxes").fetchall()
    uuid_hints = {}
    for mr in mb_rows:
        u = str(mr["url"] or "")
        sp = urllib.parse.urlsplit(u)
        ukey = urllib.parse.unquote(sp.netloc or "").upper()
        if ukey:
            uuid_hints[ukey] = uuid_hints.get(ukey, "") + " " + urllib.parse.unquote(sp.path or "")

    mb_info = {}
    for mr in mb_rows:
        auid, alabel, mname = _parse_mailbox_url(mr["url"], acc_map, uuid_hints)
        mb_info[mr["ROWID"]] = {"account_uuid": auid, "account_label": alabel, "mailbox": mname, "url": mr["url"]}

    # Auto-rilevamento formato epoch (Unix 1970 vs CoreData 2001)
    date_expr = (
        "COALESCE(NULLIF(m.date_received, 0), m.date_sent, 0)"
        if ("date_received" in msg_cols and "date_sent" in msg_cols)
        else ("IFNULL(m.date_received, 0)" if "date_received" in msg_cols else "0")
    )
    max_raw_date = conn.execute(f"SELECT MAX({date_expr}) FROM messages m").fetchone()[0] or 0
    coredata_offset = 978307200 if (0 < max_raw_date < 1_000_000_000) else 0

    start_ts, end_ts = _parse_mail_date_range(year=year, date_from=date_from, date_to=date_to)

    select_cols = [
        "m.ROWID AS rowid",
        f"({date_expr}) AS raw_date",
        "m.mailbox AS mailbox_id",
        "m.flagged AS flagged" if "flagged" in msg_cols else "0 AS flagged",
        "m.read AS is_read" if "read" in msg_cols else "1 AS is_read",
        "m.size AS msg_size" if "size" in msg_cols else "0 AS msg_size",
        "m.message_id AS msg_id_hash" if "message_id" in msg_cols else "NULL AS msg_id_hash",
        "s.subject AS subject_text" if has_subjects else "'' AS subject_text",
        "a.address AS sender_addr" if has_addresses else "'' AS sender_addr",
        "a.comment AS sender_name" if has_addresses else "'' AS sender_name",
        "sm.summary AS summary_text" if has_summaries else "'' AS summary_text",
    ]
    joins = []
    if has_subjects:
        joins.append("LEFT JOIN subjects s ON m.subject = s.ROWID")
    if has_addresses:
        joins.append("LEFT JOIN addresses a ON m.sender = a.ROWID")
    if has_summaries:
        joins.append("LEFT JOIN summaries sm ON m.summary = sm.ROWID")

    where_clauses = []
    params = []
    if "deleted" in msg_cols:
        where_clauses.append("IFNULL(m.deleted, 0) = 0")
    if message_ids:
        clean_ids = [int(x) for x in message_ids if str(x).isdigit()]
        if not clean_ids:
            return [], mb_info
        placeholders = ",".join("?" for _ in clean_ids)
        where_clauses.append(f"m.ROWID IN ({placeholders})")
        params.extend(clean_ids)
    else:
        if start_ts is not None:
            where_clauses.append(f"({date_expr}) >= ?")
            params.append(start_ts - coredata_offset)
        if end_ts is not None:
            where_clauses.append(f"({date_expr}) <= ?")
            params.append(end_ts - coredata_offset)

    sql = f"SELECT {', '.join(select_cols)} FROM messages m {' '.join(joins)}"
    if where_clauses:
        sql += " WHERE " + " AND ".join(where_clauses)
    sql += " ORDER BY raw_date DESC"

    rows = conn.execute(sql, params).fetchall()

    # Filtra per account, mailbox e mittente in Python (supporta normalizzazione accenti/alias)
    sender_norm = _norm_mail_text(sender)
    filtered = []
    for r in rows:
        mbi = mb_info.get(r["mailbox_id"], {"account_uuid": "LOCAL", "account_label": "Locale", "mailbox": "INBOX"})
        if not message_ids:
            if not _account_matches_filter(mbi["account_label"], mbi["account_uuid"], account):
                continue
            if not _mailbox_matches_filter(mbi["mailbox"], mailbox, flagged_val=r["flagged"]):
                continue
        s_addr = str(r["sender_addr"] or "").strip()
        s_name = str(r["sender_name"] or "").strip()
        if sender_norm:
            if sender_norm not in _norm_mail_text(f"{s_name} {s_addr}"):
                continue
        ts = int(r["raw_date"] or 0) + coredata_offset if r["raw_date"] else 0
        dt_str = datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M") if ts > 0 else ""
        filtered.append({
            "rowid": int(r["rowid"]),
            "timestamp": ts,
            "date": dt_str,
            "account_uuid": mbi["account_uuid"],
            "account": mbi["account_label"],
            "mailbox": mbi["mailbox"],
            "sender_name": s_name,
            "sender_addr": s_addr,
            "sender": f"{s_name} <{s_addr}>" if (s_name and s_addr) else (s_addr or s_name),
            "subject": str(r["subject_text"] or "").strip(),
            "summary": str(r["summary_text"] or "").strip(),
            "flagged": bool(r["flagged"]),
            "msg_id_hash": r["msg_id_hash"],
            "attachments": [],
            "recipients": [],
        })

    if not filtered:
        return [], mb_info

    # Carica allegati e destinatari in batch (chunk da 800 per rispettare limiti SQLite)
    by_rid = {item["rowid"]: item for item in filtered}
    all_rids = list(by_rid.keys())
    if has_attachments_tbl:
        att_cols = {r[1] for r in conn.execute("PRAGMA table_info(attachments)").fetchall()}
        if "message" in att_cols and "name" in att_cols:
            for i in range(0, len(all_rids), 800):
                chunk = all_rids[i : i + 800]
                ph = ",".join("?" for _ in chunk)
                for ar in conn.execute(
                    f"SELECT message, name FROM attachments WHERE message IN ({ph})", chunk
                ).fetchall():
                    nm = str(ar["name"] or "").strip()
                    if nm and ar["message"] in by_rid:
                        by_rid[ar["message"]]["attachments"].append(nm)

    if has_recipients_tbl:
        rec_cols = {r[1] for r in conn.execute("PRAGMA table_info(recipients)").fetchall()}
        if "message" in rec_cols and "address" in rec_cols:
            for i in range(0, len(all_rids), 800):
                chunk = all_rids[i : i + 800]
                ph = ",".join("?" for _ in chunk)
                for rr in conn.execute(
                    f"SELECT r.message, a.address, a.comment FROM recipients r "
                    f"LEFT JOIN addresses a ON r.address = a.ROWID WHERE r.message IN ({ph})",
                    chunk,
                ).fetchall():
                    if rr["message"] in by_rid:
                        rec_str = f"{rr['comment'] or ''} {rr['address'] or ''}".strip()
                        if rec_str:
                            by_rid[rr["message"]]["recipients"].append(rec_str)

    if has_attachments:
        filtered = [item for item in filtered if item["attachments"]]

    # Deduplica copie Gmail presenti sia in INBOX sia in [Gmail]/Tutti i messaggi
    if not message_ids and (_norm_mail_text(mailbox) in ("", "all", "tutte", "tutti")):
        dedup = {}
        ordered_keys = []
        for item in filtered:
            key = (
                item["account_uuid"],
                item["msg_id_hash"] if item["msg_id_hash"] not in (None, "", 0) else (
                    item["timestamp"] // 60,
                    _norm_mail_text(item["sender_addr"]),
                    _norm_mail_text(item["subject"]),
                ),
            )
            mb_low = _norm_mail_text(item["mailbox"])
            is_all_mail = any(h in mb_low for h in _MAIL_ALL_MAIL_HINTS)
            if key not in dedup:
                dedup[key] = (item, is_all_mail)
                ordered_keys.append(key)
            else:
                prev_item, prev_is_all = dedup[key]
                # Preferisce la copia non-"Tutti i messaggi" (o quella con più allegati indicizzati)
                if (prev_is_all and not is_all_mail) or (len(item["attachments"]) > len(prev_item["attachments"])):
                    dedup[key] = (item, is_all_mail)
        filtered = [dedup[k][0] for k in ordered_keys]

    return filtered, mb_info


def _resolve_export_destination(destination_folder=""):
    """Risolve la cartella di destinazione per export_emails (supporta Google Drive locale e cartelle utente).
    Restituisce (dest_path, matched_candidates, error_dict_or_None)."""
    raw = str(destination_folder or "").strip()
    if not raw:
        dest = Path.home() / "Downloads" / "Jarvis_Export_Mail"
        return dest, [], None

    if raw.startswith(("/", "~")):
        dest = Path(raw).expanduser()
        if _is_protected_path(dest):
            return None, [], {"ok": False, "error": "Cartella protetta: impossibile esportare qui."}
        return dest, [str(dest)], None

    low = raw.lower()
    explicit_local = low.startswith(("desktop", "scrivania", "downloads", "download", "documents", "documenti"))
    if not explicit_local:
        drive_target, perm_denied, cands = _resolve_google_drive_folder(raw)
        if perm_denied:
            return None, [], {
                "ok": False,
                "full_disk_access_missing": True,
                "permission_missing": True,
                "python_app_path": _PYTHON_APP_FDA_PATH,
                "error": (
                    "macOS sta bloccando l'accesso alla cartella locale di Google Drive ('Il mio Drive') "
                    "perché manca il permesso 'Accesso completo al disco' per Python.app."
                ),
            }
        if drive_target is not None and (cands or any(k in low for k in ("drive", "ricevut", "archivio"))):
            return drive_target, cands, None

    dest = _resolve_user_target(folder=raw, query="")
    if _is_protected_path(dest):
        return None, [], {"ok": False, "error": "Cartella protetta: impossibile esportare qui."}
    return dest, [], None


def _run_mail_export_worker(job_id, items, mail_ver_dir, dest_dir, save_attachments, save_email_if_no_attachment, body_format):
    """Worker esportazione email/allegati (eseguito in thread così gestisce anche centinaia di mail senza bloccare ATOM Echo)."""
    emlx_map, att_map = _get_emlx_maps(mail_ver_dir)
    saved_files = []
    already_existed = []
    not_downloaded = []
    errors = []

    try:
        dest_dir.mkdir(parents=True, exist_ok=True)
    except PermissionError:
        with _MAIL_LOCK:
            job = _MAIL_EXPORT_JOBS[job_id]
            job["status"] = "failed"
            job["error"] = (
                f"Permesso negato nella creazione/scrittura della cartella '{dest_dir}'. "
                "Serve 'Accesso completo al disco' per Python.app."
            )
            job["full_disk_access_missing"] = True
            job["done_event"].set()
        return
    except Exception as e:
        with _MAIL_LOCK:
            job = _MAIL_EXPORT_JOBS[job_id]
            job["status"] = "failed"
            job["error"] = f"Errore creazione cartella destinazione: {e}"
            job["done_event"].set()
        return

    for idx, item in enumerate(items, start=1):
        rid = item["rowid"]
        emlx_path = emlx_map.get(rid)
        att_dir = att_map.get(rid)
        date_prefix = (item.get("date") or "0000-00-00")[:10]
        sender_slug = _safe_filename((item.get("sender_name") or item.get("sender_addr") or "mittente").split("@")[0], max_len=28)
        subj_slug = _safe_filename(item.get("subject") or f"mail_{rid}", max_len=45)

        saved_for_this_email = 0
        if not emlx_path or not os.path.isfile(emlx_path):
            not_downloaded.append({
                "message_id": rid,
                "date": item.get("date"),
                "subject": item.get("subject"),
                "reason": "Corpo mail non ancora scaricato in locale da Apple Mail (IMAP solo intestazioni)",
            })
        else:
            try:
                parsed = _extract_emlx_body_and_attachments(emlx_path, att_dir=att_dir, include_attachment_bytes=True)
                if save_attachments and parsed["attachments"]:
                    for att in parsed["attachments"]:
                        orig_name = _safe_filename(att["filename"], max_len=65)
                        out_name = f"{date_prefix}_{sender_slug}_{orig_name}"
                        out_path = dest_dir / out_name
                        if not att.get("local_available"):
                            not_downloaded.append({
                                "message_id": rid,
                                "date": item.get("date"),
                                "subject": item.get("subject"),
                                "attachment": att["filename"],
                                "reason": "Allegato IMAP non scaricato localmente da Apple Mail",
                            })
                            continue
                        if out_path.exists() and out_path.stat().st_size > 0:
                            already_existed.append(out_name)
                            saved_for_this_email += 1
                            continue
                        if att.get("_disk_path") and os.path.isfile(att["_disk_path"]):
                            shutil.copy2(att["_disk_path"], str(out_path))
                            saved_files.append(out_name)
                            saved_for_this_email += 1
                        elif att.get("_bytes"):
                            out_path.write_bytes(att["_bytes"])
                            saved_files.append(out_name)
                            saved_for_this_email += 1

                if saved_for_this_email == 0 and save_email_if_no_attachment:
                    hdr = parsed["headers"]
                    body_html = parsed["html"] or (
                        "<pre style='white-space:pre-wrap;font-family:-apple-system,sans-serif;font-size:13px'>"
                        + html_lib.escape(parsed["text"] or "(Corpo vuoto)")
                        + "</pre>"
                    )
                    banner = (
                        "<div style='font-family:-apple-system,sans-serif;background:#f4f6f8;border:1px solid #d0d7de;"
                        "padding:10px 14px;margin-bottom:14px;font-size:12px;color:#222'>"
                        f"<strong>Oggetto:</strong> {html_lib.escape(item.get('subject') or hdr.get('subject') or '')}<br>"
                        f"<strong>Da:</strong> {html_lib.escape(item.get('sender') or hdr.get('from') or '')}<br>"
                        f"<strong>Data:</strong> {html_lib.escape(item.get('date') or hdr.get('date') or '')} — "
                        f"<strong>Account:</strong> {html_lib.escape(item.get('account') or '')}</div>"
                    )
                    full_html = (
                        "<!doctype html><html><head><meta charset='utf-8'></head><body>"
                        + banner + body_html + "</body></html>"
                    )
                    want_pdf = str(body_format or "pdf").strip().lower() == "pdf"
                    base_name = f"{date_prefix}_{sender_slug}_{subj_slug}_id{rid}"
                    pdf_path = dest_dir / f"{base_name}.pdf"
                    html_path = dest_dir / f"{base_name}.html"
                    if pdf_path.exists() and pdf_path.stat().st_size > 0:
                        already_existed.append(pdf_path.name)
                    elif html_path.exists() and html_path.stat().st_size > 0 and not want_pdf:
                        already_existed.append(html_path.name)
                    else:
                        if want_pdf and _render_html_to_pdf_chrome(full_html, str(pdf_path)):
                            saved_files.append(pdf_path.name)
                        else:
                            html_path.write_text(full_html, encoding="utf-8")
                            saved_files.append(html_path.name)
            except PermissionError:
                errors.append(f"Permesso negato su mail #{rid} ({item.get('subject')})")
            except Exception as e:
                errors.append(f"Mail #{rid}: {e}")

        with _MAIL_LOCK:
            job = _MAIL_EXPORT_JOBS[job_id]
            job["processed"] = idx
            job["saved_count"] = len(saved_files)
            job["already_existed_count"] = len(already_existed)
            job["not_downloaded_count"] = len(not_downloaded)
            job["saved_files_sample"] = saved_files[:25]
            job["errors"] = errors[:15]

    with _MAIL_LOCK:
        job = _MAIL_EXPORT_JOBS[job_id]
        job["status"] = "completed"
        job["finished_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        job["saved_files"] = saved_files[:60]
        job["already_existed"] = already_existed[:30]
        job["not_downloaded_locally"] = not_downloaded[:25]
        job["done_event"].set()


def manage_mail(
    action,
    query="",
    sender="",
    year=None,
    date_from="",
    date_to="",
    account="",
    mailbox="all",
    has_attachments=False,
    deep_body_search=False,
    message_id=None,
    message_ids=None,
    destination_folder="",
    save_attachments=True,
    save_email_if_no_attachment=True,
    body_format="pdf",
    limit=25,
    max_emails=150,
    dry_run=False,
    job_id="",
):
    """Agente approfondito universale per Apple Mail sul MacBook Pro (tutti gli account e tutti gli anni)."""
    action = (action or "").strip().lower()

    if action == "check_access":
        st = _check_mail_and_drive_access()
        return {"ok": True, **st}

    if action == "export_status":
        with _MAIL_LOCK:
            if not _MAIL_EXPORT_JOBS:
                return {"ok": True, "jobs": [], "message": "Nessun salvataggio email eseguito in questa sessione."}
            target_id = str(job_id or "").strip()
            if target_id and target_id in _MAIL_EXPORT_JOBS:
                jobs_list = [_MAIL_EXPORT_JOBS[target_id]]
            else:
                jobs_list = list(_MAIL_EXPORT_JOBS.values())[-3:]
            summary = []
            for j in jobs_list:
                summary.append({k: v for k, v in j.items() if k != "done_event"})
        return {"ok": True, "jobs": summary}

    mail_ver_dir, idx_path, err = _find_mail_version_dir()
    if err:
        return err

    acc_map = _load_mail_accounts_map(mail_ver_dir)
    conn = None
    tmp_dir = None
    try:
        try:
            conn, tmp_dir = _open_mail_db_readonly(idx_path)
        except PermissionError:
            return {
                "ok": False,
                "full_disk_access_missing": True,
                "permission_missing": True,
                "python_app_path": _PYTHON_APP_FDA_PATH,
                "error": (
                    "macOS ha bloccato la lettura del database Apple Mail (Envelope Index). "
                    "Attiva 'Accesso completo al disco' per Python.app in Impostazioni di Sistema → Privacy e sicurezza."
                ),
            }
        except Exception as e:
            return {"ok": False, "error": f"Impossibile aprire il database Apple Mail: {e}"}
        if action == "list_accounts":
            rows, _mb_info = _query_mail_index_rows(conn, acc_map, mailbox="everything")
            by_acc = {}
            for r in rows:
                alabel = r["account"]
                rec = by_acc.setdefault(alabel, {
                    "account": alabel,
                    "total_messages": 0,
                    "mailboxes": set(),
                    "min_year": None,
                    "max_year": None,
                })
                rec["total_messages"] += 1
                rec["mailboxes"].add(r["mailbox"])
                if r["date"] and len(r["date"]) >= 4 and r["date"][:4].isdigit():
                    yr = int(r["date"][:4])
                    if yr >= 1990:
                        rec["min_year"] = yr if rec["min_year"] is None else min(rec["min_year"], yr)
                        rec["max_year"] = yr if rec["max_year"] is None else max(rec["max_year"], yr)
            accounts_out = []
            for rec in sorted(by_acc.values(), key=lambda x: x["total_messages"], reverse=True):
                accounts_out.append({
                    "account": rec["account"],
                    "total_messages": rec["total_messages"],
                    "years_range": f"{rec['min_year']}-{rec['max_year']}" if rec["min_year"] else "n/d",
                    "mailboxes_sample": sorted(rec["mailboxes"])[:15],
                })
            drive_root, drive_perm = _find_google_drive_root()
            return {
                "ok": True,
                "mail_version": mail_ver_dir.name,
                "accounts_count": len(accounts_out),
                "total_messages": len(rows),
                "accounts": accounts_out,
                "google_drive_ready": bool(drive_root and not drive_perm),
                "google_drive_path": str(drive_root) if drive_root else "",
            }

        if action == "read_email":
            if message_id is None or not str(message_id).strip().isdigit():
                return {"ok": False, "error": "Specifica un 'message_id' numerico valido (ottenuto da search_emails)."}
            rid = int(str(message_id).strip())
            rows, _ = _query_mail_index_rows(conn, acc_map, message_ids=[rid])
            meta = rows[0] if rows else {"rowid": rid}
            emlx_map, att_map = _get_emlx_maps(mail_ver_dir)
            emlx_path = emlx_map.get(rid)
            att_dir = att_map.get(rid)
            if not emlx_path or not os.path.isfile(emlx_path):
                return {
                    "ok": False,
                    "message_id": rid,
                    "metadata": meta,
                    "error": (
                        "La mail è presente nell'indice di Apple Mail ma il file .emlx del corpo non è "
                        "scaricato localmente su disco (IMAP solo intestazioni). Apri la mail in Apple Mail per scaricarla."
                    ),
                }
            parsed = _extract_emlx_body_and_attachments(emlx_path, att_dir=att_dir, include_attachment_bytes=False)
            clean_atts = [
                {
                    "filename": a["filename"],
                    "size_kb": round((a.get("size_bytes") or 0) / 1024, 1),
                    "local_available": bool(a.get("local_available")),
                }
                for a in parsed["attachments"]
            ]
            return {
                "ok": True,
                "message_id": rid,
                "date": meta.get("date") or parsed["headers"].get("date", ""),
                "account": meta.get("account", ""),
                "mailbox": meta.get("mailbox", ""),
                "sender": meta.get("sender") or parsed["headers"].get("from", ""),
                "to": parsed["headers"].get("to", ""),
                "subject": meta.get("subject") or parsed["headers"].get("subject", ""),
                "attachments": clean_atts,
                "body_excerpt": _clip(parsed["text"], 3800),
            }

        if action in ("search_emails", "export_emails"):
            candidates, _ = _query_mail_index_rows(
                conn,
                acc_map,
                account=account,
                mailbox=mailbox,
                sender=sender,
                year=year,
                date_from=date_from,
                date_to=date_to,
                has_attachments=bool(has_attachments),
                message_ids=message_ids if (action == "export_emails" and message_ids) else None,
            )
            compiled = _compile_mail_query(query)
            safe_limit = max(1, min(100, int(limit or 25)))
            safe_max_export = max(1, min(500, int(max_emails or 150)))

            matched = []
            unmatched_for_body = []
            for item in candidates:
                if not compiled:
                    item["matched_in"] = "filter"
                    matched.append(item)
                    continue
                index_hay = _norm_mail_text(
                    " ".join([
                        item["subject"],
                        item["sender_name"],
                        item["sender_addr"],
                        item["summary"],
                        " ".join(item["attachments"]),
                        " ".join(item["recipients"]),
                    ])
                )
                if _matches_compiled_query(index_hay, compiled):
                    where_hits = []
                    if _matches_compiled_query(_norm_mail_text(item["subject"]), compiled):
                        where_hits.append("oggetto")
                    if _matches_compiled_query(_norm_mail_text(" ".join(item["attachments"])), compiled):
                        where_hits.append("allegato")
                    if _matches_compiled_query(_norm_mail_text(item["summary"]), compiled):
                        where_hits.append("anteprima")
                    if not where_hits:
                        where_hits.append("indice")
                    item["matched_in"] = "+".join(where_hits)
                    matched.append(item)
                else:
                    unmatched_for_body.append(item)

            # Fase 2: scansione approfondita del corpo completo dei file .emlx quando richiesta o se Stage 1 ha trovato poco
            body_scanned = 0
            body_truncated = False
            should_deep = bool(compiled) and (
                bool(deep_body_search) or (len(matched) < safe_limit and len(unmatched_for_body) > 0)
            )
            if should_deep and unmatched_for_body:
                emlx_map, _att_map = _get_emlx_maps(mail_ver_dir)
                t_start = time.monotonic()
                max_body_seconds = 7.5
                max_body_files = 1800
                for item in unmatched_for_body:
                    if body_scanned >= max_body_files or (time.monotonic() - t_start) > max_body_seconds:
                        body_truncated = True
                        break
                    epath = emlx_map.get(item["rowid"])
                    if not epath or not os.path.isfile(epath):
                        continue
                    body_scanned += 1
                    try:
                        parsed = _extract_emlx_body_and_attachments(epath, att_dir=None, include_attachment_bytes=False)
                        body_norm = _norm_mail_text(parsed["text"])
                        if _matches_compiled_query(body_norm, compiled):
                            # Estrae un breve estratto attorno alla parola trovata
                            snip = parsed["text"][:220].replace("\n", " ")
                            first_var = compiled[0][0][0][0]
                            pos = body_norm.find(first_var)
                            if pos != -1:
                                raw_clean = re.sub(r"\s+", " ", parsed["text"])
                                start_c = max(0, pos - 70)
                                snip = raw_clean[start_c : start_c + 200]
                            item["summary"] = snip
                            item["matched_in"] = "corpo_email"
                            matched.append(item)
                    except Exception:
                        continue

            accounts_searched = sorted({c["account"] for c in candidates}) if candidates else []

            if action == "search_emails":
                out_emails = []
                for m in matched[:safe_limit]:
                    out_emails.append({
                        "message_id": m["rowid"],
                        "date": m["date"],
                        "account": m["account"],
                        "mailbox": m["mailbox"],
                        "sender": m["sender"],
                        "subject": m["subject"],
                        "snippet": _clip(m["summary"], 180),
                        "attachments": m["attachments"][:8],
                        "matched_in": m.get("matched_in", ""),
                    })
                return {
                    "ok": True,
                    "accounts_searched": accounts_searched,
                    "total_candidates_checked": len(candidates),
                    "total_found": len(matched),
                    "returned_count": len(out_emails),
                    "deep_body_scanned_count": body_scanned,
                    "deep_body_truncated_by_time": body_truncated,
                    "emails": out_emails,
                    "note": (
                        "Scansione corpo interrotta al limite di tempo (7.5s) per restare veloce: "
                        "se non vedi la mail che cerchi, restringi per anno, account o mittente."
                        if body_truncated
                        else ""
                    ),
                }

            # action == "export_emails"
            dest_dir, matched_cands, dest_err = _resolve_export_destination(destination_folder)
            if dest_err:
                return dest_err
            if not matched:
                return {
                    "ok": True,
                    "status": "nothing_to_export",
                    "total_found": 0,
                    "destination_folder": str(dest_dir),
                    "message": "Nessuna email trovata con questi criteri: nessun file salvato.",
                }

            # Prioritizza le mail con allegati PDF/documento (si copiano istantaneamente in 0.002s!)
            def _has_doc_att(item):
                for fn in item.get("attachments") or []:
                    low_fn = fn.lower()
                    if any(low_fn.endswith(ext) for ext in (".pdf", ".xml", ".p7m", ".docx", ".xlsx", ".zip")):
                        return 0
                return 1

            matched_ordered = sorted(matched, key=lambda m: (_has_doc_att(m), -(m.get("timestamp") or 0)))
            to_export = matched_ordered[:safe_max_export]
            if dry_run:
                return {
                    "ok": True,
                    "dry_run": True,
                    "total_found": len(matched),
                    "will_export_count": len(to_export),
                    "destination_folder": str(dest_dir),
                    "matched_drive_candidates": matched_cands,
                    "sample_emails": [
                        {
                            "message_id": m["rowid"],
                            "date": m["date"],
                            "account": m["account"],
                            "sender": m["sender"],
                            "subject": m["subject"],
                            "attachments": m["attachments"][:5],
                        }
                        for m in to_export[:15]
                    ],
                }

            # Apri subito la cartella di destinazione nel Finder così l'utente vede arrivare i file in diretta!
            dest_str = str(dest_dir)
            is_temp_dest = dest_str.startswith(("/tmp/", "/private/tmp/", "/var/folders/", "/private/var/folders/"))
            if not is_temp_dest and os.environ.get("JARVIS_NO_OPEN_FINDER") != "1":
                try:
                    dest_dir.mkdir(parents=True, exist_ok=True)
                    subprocess.Popen(["open", dest_str], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                except Exception:
                    pass

            new_job_id = f"mail_export_{int(time.time() * 1000)}"
            done_event = threading.Event()
            with _MAIL_LOCK:
                _MAIL_EXPORT_JOBS[new_job_id] = {
                    "job_id": new_job_id,
                    "status": "running",
                    "started_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    "destination_folder": str(dest_dir),
                    "matched_drive_candidates": matched_cands,
                    "total_emails": len(to_export),
                    "processed": 0,
                    "saved_count": 0,
                    "already_existed_count": 0,
                    "not_downloaded_count": 0,
                    "saved_files_sample": [],
                    "errors": [],
                    "done_event": done_event,
                }
                # Conserva solo gli ultimi 10 job in memoria
                if len(_MAIL_EXPORT_JOBS) > 10:
                    oldest_key = next(iter(_MAIL_EXPORT_JOBS))
                    del _MAIL_EXPORT_JOBS[oldest_key]

            worker = threading.Thread(
                target=_run_mail_export_worker,
                args=(
                    new_job_id,
                    to_export,
                    mail_ver_dir,
                    dest_dir,
                    bool(save_attachments),
                    bool(save_email_if_no_attachment),
                    str(body_format or "pdf"),
                ),
                daemon=True,
            )
            worker.start()
            # Attende fino a 8.5 secondi per completare in sincrono i batch rapidi senza mandare in timeout ATOM Echo
            done_event.wait(timeout=8.5)
            with _MAIL_LOCK:
                snapshot = {k: v for k, v in _MAIL_EXPORT_JOBS[new_job_id].items() if k != "done_event"}

            if snapshot.get("status") == "failed":
                return {
                    "ok": False,
                    "full_disk_access_missing": bool(snapshot.get("full_disk_access_missing")),
                    "error": snapshot.get("error") or "Esportazione fallita.",
                    **snapshot,
                }
            if snapshot.get("status") == "running":
                return {
                    "ok": True,
                    "status": "running_in_background",
                    "message": (
                        f"Sto esportando {snapshot['total_emails']} email nella cartella '{dest_dir}' in background "
                        f"(già elaborate {snapshot['processed']}/{snapshot['total_emails']}, salvati {snapshot['saved_count']} file). "
                        "Chiedimi tra poco lo stato del salvataggio per il riepilogo finale."
                    ),
                    **snapshot,
                }
            return {
                "ok": True,
                "message": (
                    f"Esportazione completata in '{dest_dir}': elaborati {snapshot['processed']} messaggi, "
                    f"salvati {snapshot['saved_count']} nuovi file"
                    + (f", già presenti {snapshot['already_existed_count']}" if snapshot.get("already_existed_count") else "")
                    + (f", non scaricati localmente in Mail: {snapshot['not_downloaded_count']}" if snapshot.get("not_downloaded_count") else "")
                    + "."
                ),
                **snapshot,
            }

        return {"ok": False, "error": f"Azione manage_mail non riconosciuta: {action}"}
    except Exception as exc:
        return {"ok": False, "error": f"Errore durante operazione Apple Mail ({type(exc).__name__}: {exc})"}
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
        if tmp_dir:
            shutil.rmtree(tmp_dir, ignore_errors=True)


def trigger_jarvis_backup():
    """Avvia lo script di backup cifrato di J.A.R.V.I.S. (Google Drive / snapshot locale)."""
    base_dir = Path(__file__).resolve().parent
    candidates = [
        base_dir / "scripts" / "macos-drive-ops.py",
        Path.home() / "Jarvis" / "scripts" / "macos-drive-ops.py",
        Path.home() / "jarvis" / "scripts" / "macos-drive-ops.py",
    ]
    script_path = next((p for p in candidates if p.is_file()), None)
    if not script_path:
        return {"ok": False, "error": "Script macos-drive-ops.py non trovato."}
    try:
        proc = subprocess.run(
            [sys.executable, str(script_path), "backup"],
            capture_output=True,
            text=True,
            timeout=45,
        )
        out = (proc.stdout or proc.stderr or "").strip()[:500]
        if proc.returncode == 0:
            return {"ok": True, "message": "Backup cifrato di J.A.R.V.I.S. completato con successo.", "detail": out}
        return {"ok": False, "error": f"Errore durante il backup: {out}"}
    except Exception as e:
        return {"ok": False, "error": f"Impossibile eseguire il backup: {e}"}


def _is_mac_mini_host():
    return Path.home().name == "giannadori"


def probe_macbook_pro_status(timeout=0.8):
    """Verifica istantanea (in <1s) se il MacBook Pro di David è acceso e collegato via tunnel SSH inverso (:8771)."""
    if not _is_mac_mini_host() and not os.environ.get("JARVIS_REMOTE_AGENT_URL", "").strip():
        return {"online": True, "host": "MacBook Pro (esecuzione diretta locale)"}
    base_url = os.environ.get("JARVIS_REMOTE_AGENT_URL", "").strip()
    if base_url:
        status_url = base_url.replace("/api/internal/agent", "/api/status")
    else:
        status_url = "http://127.0.0.1:8771/api/status"
    try:
        req = urllib.request.Request(status_url, headers={"User-Agent": USER_AGENT}, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status == 200:
                return {"online": True, "host": "MacBook Pro (tunnel SSH inverso :8771 attivo)"}
    except Exception:
        pass
    return {"online": False, "host": "MacBook Pro (SPENTO, in stop o non collegato al tunnel :8771)"}


def get_infrastructure_status(db_path=None):
    """Restituisce lo stato reale in tempo reale di Mac mini, MacBook Pro, PageKite e agenti operativi."""
    is_mini = _is_mac_mini_host()
    mbp_probe = probe_macbook_pro_status(timeout=1.5)
    mbp_online = bool(mbp_probe.get("online"))

    pagekite_days = None
    pk_log = Path.home() / "Library" / "Logs" / "Jarvis" / "pagekite.log"
    if pk_log.is_file():
        try:
            tail_txt = pk_log.read_text(encoding="utf-8", errors="ignore")[-8000:]
            m_days = re.findall(r"quota_days=(\d+)", tail_txt)
            if m_days:
                pagekite_days = int(m_days[-1])
        except Exception:
            pass

    mbp_details = {}
    if mbp_online:
        sys_info = _try_remote_macbook_agent("control_system_and_media", {"action": "system_info"}) if is_mini else control_system_and_media("system_info")
        scr_info = _try_remote_macbook_agent("control_mouse", {"action": "get_screen_info"}) if is_mini else control_mouse("get_screen_info")
        mail_info = _try_remote_macbook_agent("manage_mail", {"action": "check_access"}) if is_mini else manage_mail("check_access")
        if isinstance(sys_info, dict) and sys_info.get("ok"):
            mbp_details["disk_free_gb"] = sys_info.get("disk_free_gb")
            mbp_details["power"] = sys_info.get("power")
        if isinstance(scr_info, dict) and scr_info.get("ok"):
            mbp_details["screen"] = f"{scr_info.get('screen_width')}x{scr_info.get('screen_height')}"
            mbp_details["accessibility_trusted"] = scr_info.get("accessibility_trusted")
            mbp_details["screen_recording_trusted"] = scr_info.get("screen_recording_trusted")
        if isinstance(mail_info, dict) and mail_info.get("ok"):
            mbp_details["mail_full_disk_access"] = bool(mail_info.get("mail_full_disk_access"))
            mbp_details["google_drive_access"] = bool(mail_info.get("google_drive_access"))
        if _tool_forge is not None:
            ct_decls = _tool_forge.get_active_custom_declarations(
                remote_fetcher=_try_remote_macbook_agent if is_mini else None
            )
            mbp_details["custom_tools_count"] = len(ct_decls)

    mini_health = get_system_health(db_path)
    return {
        "ok": True,
        "brain_host": "Mac mini (server 24/7, utente giannadori)" if is_mini else "MacBook Pro (locale)",
        "mac_mini": {
            "online": True,
            "role": "Cervello centrale 24/7: database SQLite, memorie, cassaforte PDF, tunnel pubblico PageKite (provaprimoassistente1.pagekite.me), M5Stack ATOM Echo (:8768), meteo, notizie, Wikipedia, luci smart.",
            "health": mini_health,
            "pagekite_days_remaining": pagekite_days,
        },
        "macbook_pro": {
            "online": mbp_online,
            "status_text": "ACCESO e CONNESSO via tunnel SSH inverso (:8771)" if mbp_online else "SPENTO, in stop o scollegato dalla rete di casa",
            "role": "Braccia Operative: Fabbrica di Tool auto-appresi (manage_custom_tools), ricerca profonda Apple Mail & export su Google Drive (manage_mail), apre/chiude app, browser live Chrome/Safari, occhi sullo schermo (see_screen), mouse fisico & disegno a mano libera, file/cartelle/codice/VS Code, WhatsApp Desktop, volume/Spotify.",
            "details": mbp_details,
        },
        "agents_map": {
            "sul_mac_mini_24_7": [
                "get_weather", "get_news_and_sports", "search_wikipedia",
                "search_pdf_library", "control_smart_light", "get_system_health",
                "get_infrastructure_status", "manage_science_boinc", "manage_autonomous_study",
                "trigger_jarvis_backup",
            ],
            "sul_macbook_pro_quando_acceso": [
                "manage_custom_tools", "manage_mail", "manage_app", "manage_browser",
                "see_screen", "control_mouse", "control_app_ui", "manage_files",
                "run_dev_command", "control_system_and_media", "manage_productivity",
            ],
        },
    }


def manage_science_boinc(action="status"):
    """Legge lo stato live o controlla BOINC sul Mac mini tramite science_monitor."""
    try:
        import science_monitor
    except Exception as exc:
        return {"ok": False, "error": f"Modulo science_monitor non disponibile: {exc}"}

    act = str(action or "status").strip().lower()
    if act in ("pause", "resume", "sync", "turbo", "night", "day", "auto"):
        ok, msg = science_monitor.control_science(act)
        status = science_monitor.get_science_status()
        lim = status.get("limits") or {}
        return {
            "ok": ok,
            "action": act,
            "message": msg,
            "overall_state": status.get("overall_state"),
            "overall_label": status.get("overall_label"),
            "profilo_attivo": lim.get("profile_label"),
            "timestamp": status.get("timestamp"),
        }

    data = science_monitor.get_science_status()
    if not data.get("installed"):
        return {
            "ok": False,
            "installed": False,
            "error": data.get("message") or "BOINC non è installato su questo host.",
        }

    def _fmt_dur(sec):
        total = max(0, int(float(sec or 0)))
        h, rem = divmod(total, 3600)
        m, s = divmod(rem, 60)
        return f"{h}h {m:02d}m" if h else f"{m}m {s:02d}s"

    xfer = data.get("transfer") or {}
    summary = data.get("summary") or {}
    sys_info = data.get("system") or {}
    limits = data.get("limits") or {}
    tasks = data.get("tasks") or []
    active_list = [t for t in tasks if t.get("is_active")]
    active = active_list[0] if active_list else None
    projects_brief = [
        {
            "nome": p.get("name"),
            "crediti_mac_mini": p.get("host_total_credit", 0),
            "completati": p.get("jobs_succeeded", 0),
            "falliti": p.get("jobs_failed", 0),
            "tramite": "Science United" if p.get("attached_via_acct_mgr") else "diretto",
        }
        for p in (data.get("projects") or [])
    ]

    active_summary = None
    if active:
        st = active.get("study") or {}
        active_summary = {
            "progetto": active.get("project_name"),
            "studio": st.get("study_title") or active.get("project_name"),
            "categoria": st.get("category") or "",
            "ente": st.get("organization") or "",
            "di_cosa_si_occupa": st.get("task_focus") or "",
            "missione_progetto": st.get("project_mission") or "",
            "pacchetto": active.get("name"),
            "stato": active.get("active_state"),
            "avanzamento_percentuale": active.get("progress_pct"),
            "tempo_cpu_lavorato": _fmt_dur(active.get("cpu_sec")),
            "ultimo_checkpoint": _fmt_dur(active.get("checkpoint_sec")),
            "tempo_stimato_rimanente": _fmt_dur(active.get("remaining_sec")),
            "scadenza": active.get("deadline"),
            "ram_mb": active.get("working_set_mb"),
            "file_reali_slot": st.get("live_files") or [],
        }

    return {
        "ok": True,
        "executed_on": "Mac mini (BOINC locale)",
        "timestamp": data.get("timestamp"),
        "stato": data.get("overall_label"),
        "stato_codice": data.get("overall_state"),
        "pacchetto_attivo": active_summary,
        "riepilogo": {
            "pacchetti_attivi": summary.get("active_count", 0),
            "pacchetti_in_coda": summary.get("queued_count", 0),
            "calcoli_completati": summary.get("jobs_succeeded", 0),
            "calcoli_falliti": summary.get("jobs_failed", 0),
            "crediti_guadagnati_mac_mini": summary.get("total_credits", 0),
            "tempo_cpu_task_correnti": _fmt_dur(summary.get("active_cpu_sec")),
        },
        "traffico_dati": {
            "scaricati_totali_mb": round((xfer.get("total_down_bytes") or 0) / (1024 * 1024), 2),
            "inviati_totali_mb": round((xfer.get("total_up_bytes") or 0) / (1024 * 1024), 2),
            "scaricati_oggi_mb": round((xfer.get("today_down_bytes") or 0) / (1024 * 1024), 2),
            "inviati_oggi_mb": round((xfer.get("today_up_bytes") or 0) / (1024 * 1024), 2),
        },
        "risorse_mac_mini": {
            "profilo_attivo": limits.get("profile_label", ""),
            "fascia_oraria": limits.get("profile_schedule", ""),
            "boinc_cpu_percent": sys_info.get("boinc_cpu_pct", 0),
            "boinc_ram_mb": sys_info.get("boinc_ram_mb", 0),
            "load_avg": sys_info.get("load_avg", ""),
            "spegnimento_programmato": sys_info.get("power_schedule", []) or ["Acceso 24/7 (nessuno spegnimento programmato)"],
        },
        "progetti": projects_brief,
        "dashboard_urls": {
            "macbook_pro_locale": "http://127.0.0.1:8767/science",
            "remoto_pagekite": "https://provaprimoassistente1.pagekite.me/science",
        },
        "ultimi_log": (data.get("logs") or [])[-8:],
    }


def manage_autonomous_study(action="status", query="", topic="", pct=None, tonight_only=False):
    """Legge, cerca, regola la quota o avvia sessioni del Diario di Studio Autonomo sul Mac mini."""
    try:
        import jarvis_study
    except Exception as exc:
        return {"ok": False, "error": f"Modulo jarvis_study non disponibile: {exc}"}

    act = str(action or "status").strip().lower()
    if act == "pause":
        ok, msg = jarvis_study.set_study_enabled(False)
        return {"ok": ok, "message": msg}
    if act == "resume":
        ok, msg = jarvis_study.set_study_enabled(True)
        return {"ok": ok, "message": msg}
    if act == "set_quota":
        ok, msg = jarvis_study.set_study_quota(pct, tonight_only=bool(tonight_only))
        return {"ok": ok, "message": msg}
    if act == "study_now":
        res = jarvis_study.run_single_study(custom_topic=str(topic or "").strip())
        res["dashboard_urls"] = {
            "macbook_pro_locale": "http://127.0.0.1:8767/study",
            "remoto_pagekite": "https://provaprimoassistente1.pagekite.me/study",
        }
        return res
    if act == "briefing":
        dash = jarvis_study.get_study_dashboard(limit=3)
        br = dash.get("latest_briefing")
        if not br:
            gen = jarvis_study.run_morning_briefing()
            if not gen.get("ok"):
                return gen
            dash = jarvis_study.get_study_dashboard(limit=3)
            br = dash.get("latest_briefing")
        return {
            "ok": True,
            "briefing": br,
            "ultime_schede": [
                {"titolo": n["topic"], "categoria": n["category"], "data": n["created_human"]}
                for n in (dash.get("notes") or [])[:3]
            ],
            "dashboard_urls": {
                "macbook_pro_locale": "http://127.0.0.1:8767/study",
                "remoto_pagekite": "https://provaprimoassistente1.pagekite.me/study",
            },
        }
    if act == "search":
        q = str(query or topic or "").strip()
        dash = jarvis_study.get_study_dashboard(query=q, limit=6)
        return {
            "ok": True,
            "query": q,
            "risultati_trovati": len(dash.get("notes") or []),
            "schede": dash.get("notes") or [],
            "dashboard_urls": {
                "macbook_pro_locale": "http://127.0.0.1:8767/study",
                "remoto_pagekite": "https://provaprimoassistente1.pagekite.me/study",
            },
        }

    dash = jarvis_study.get_study_dashboard(limit=5)
    return {
        "ok": True,
        "executed_on": "Mac mini (Studio Autonomo locale)",
        "attivo": dash.get("enabled"),
        "in_corso_ora": dash.get("running_now"),
        "orari": dash.get("schedule"),
        "budget_api_oggi": dash.get("budget"),
        "totale_schede_studiate": dash.get("total_notes", 0),
        "ultime_schede": dash.get("notes") or [],
        "ultimo_sonno_rem": dash.get("latest_rem"),
        "ultimo_briefing": dash.get("latest_briefing"),
        "dashboard_urls": {
            "macbook_pro_locale": "http://127.0.0.1:8767/study",
            "remoto_pagekite": "https://provaprimoassistente1.pagekite.me/study",
        },
    }


def get_all_tool_declarations():
    """Restituisce tutte le functionDeclarations: strumenti nativi + strumenti personalizzati appresi da Jarvis."""
    decls = list(TOOL_DECLARATIONS)
    if _tool_forge is not None:
        try:
            remote_fn = _try_remote_macbook_agent if (_is_mac_mini_host() or os.environ.get("JARVIS_REMOTE_AGENT_URL", "").strip()) else None
            custom_decls = _tool_forge.get_active_custom_declarations(remote_fetcher=remote_fn)
            existing = {d["name"] for d in decls}
            for cd in custom_decls:
                if isinstance(cd, dict) and cd.get("name") and cd["name"] not in existing:
                    decls.append(cd)
                    existing.add(cd["name"])
        except Exception:
            pass
    return decls


def get_custom_tools_prompt_section():
    """Restituisce il riepilogo testuale dei tool personalizzati appresi per il system prompt."""
    if _tool_forge is None:
        return ""
    try:
        remote_fn = _try_remote_macbook_agent if (_is_mac_mini_host() or os.environ.get("JARVIS_REMOTE_AGENT_URL", "").strip()) else None
        return _tool_forge.get_custom_tools_prompt_summary(remote_fetcher=remote_fn)
    except Exception:
        return ""


def _try_remote_macbook_agent(name, args, timeout=None):
    """Se il server gira sul Mac mini (utente 'giannadori' o JARVIS_REMOTE_AGENT_URL attivo),
    inoltra i comandi degli agenti operativi (app, browser, schermo, file, volume, custom tools) al MacBook Pro
    tramite il tunnel SSH inverso su 127.0.0.1:8771. Se il MacBook Pro è spento/chiuso, ritorna None."""
    remote_url = os.environ.get("JARVIS_REMOTE_AGENT_URL", "").strip()
    if not remote_url:
        if _is_mac_mini_host():
            remote_url = "http://127.0.0.1:8771/api/internal/agent"
        else:
            return None
    req_timeout = timeout
    if req_timeout is None:
        if name == "manage_custom_tools" and isinstance(args, dict) and args.get("action") == "list_declarations":
            req_timeout = 1.2
        elif name == "run_dev_command":
            req_timeout = 45
        elif name == "manage_custom_tools" or str(name).startswith("custom_"):
            req_timeout = 38
        else:
            req_timeout = 24
    try:
        payload = json.dumps({"name": name, "args": args or {}}).encode("utf-8")
        req = urllib.request.Request(
            remote_url,
            data=payload,
            headers={"Content-Type": "application/json", "User-Agent": USER_AGENT},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=req_timeout) as resp:
            data = json.loads(resp.read(4 * 1024 * 1024).decode("utf-8"))
            if isinstance(data, dict):
                data.setdefault("executed_on", "MacBook Pro")
                if name == "manage_custom_tools" and _tool_forge is not None and isinstance(data.get("declarations"), list):
                    _tool_forge.invalidate_manifest_cache(data["declarations"])
                return data
    except urllib.error.HTTPError as http_err:
        # Il MacBook Pro È ACCESO ma ha restituito un errore HTTP (es. 500): MAI spacciarlo per spento!
        err_body = ""
        try:
            err_body = http_err.read(2048).decode("utf-8", errors="ignore")
            parsed_err = json.loads(err_body)
            if isinstance(parsed_err, dict):
                err_msg = parsed_err.get("error") or err_body
            else:
                err_msg = err_body
        except Exception:
            err_msg = err_body or str(http_err)
        return {
            "ok": False,
            "executed_on": "MacBook Pro",
            "remote_http_error": http_err.code,
            "error": f"Errore interno sull'agente del MacBook Pro (HTTP {http_err.code}): {err_msg}",
        }
    except urllib.error.URLError as url_err:
        if isinstance(getattr(url_err, "reason", None), (TimeoutError, socket.timeout)):
            return {
                "ok": False,
                "executed_on": "MacBook Pro",
                "error": (
                    f"Il comando '{name}' sul MacBook Pro ha impiegato più di {req_timeout}s (timeout del comando, "
                    "NON problema del tunnel SSH: il MacBook Pro è acceso)."
                ),
            }
        # Connessione rifiutata / tunnel SSH non raggiungibile -> MacBook Pro davvero offline
        return None
    except (TimeoutError, socket.timeout):
        return {
            "ok": False,
            "executed_on": "MacBook Pro",
            "error": (
                f"Il comando '{name}' sul MacBook Pro ha superato il limite di {req_timeout}s "
                "(il computer e il tunnel SSH sono attivi, ma l'operazione ha impiegato troppo tempo)."
            ),
        }
    except Exception as exc:
        return {
            "ok": False,
            "executed_on": "MacBook Pro",
            "error": f"Errore comunicazione con l'agente del MacBook Pro: {type(exc).__name__}: {exc}",
        }
    return None


def run_tool(name, args, db_path=None, local_only=False):
    """Esegue uno strumento consentito e restituisce un dict serializzabile."""
    args = args if isinstance(args, dict) else {}
    if name == "get_weather":
        return get_weather(str(args.get("city", "")))
    if name == "search_wikipedia":
        return search_wikipedia(str(args.get("query", "")))
    if name == "get_news_and_sports":
        return get_news_and_sports(str(args.get("query", "")))
    if name == "search_pdf_library":
        return search_pdf_library(str(args.get("query", "")), db_path)
    if name == "get_system_health":
        return get_system_health(db_path)
    if name == "get_infrastructure_status":
        return get_infrastructure_status(db_path)
    if name == "manage_science_boinc":
        return manage_science_boinc(action=args.get("action", "status"))
    if name == "manage_autonomous_study":
        return manage_autonomous_study(
            action=args.get("action", "status"),
            query=args.get("query", ""),
            topic=args.get("topic", ""),
            pct=args.get("pct"),
            tonight_only=bool(args.get("tonight_only", False)),
        )
    if name == "control_smart_light":
        return control_smart_light(
            device=args.get("device") or args.get("target") or "1",
            action=args.get("action", "on"),
            brightness=args.get("brightness"),
        )

    is_custom_call = str(name).startswith("custom_")
    if (name in OPERATIONAL_AGENT_TOOLS or is_custom_call) and not local_only:
        if _is_mac_mini_host() or os.environ.get("JARVIS_REMOTE_AGENT_URL", "").strip():
            remote_res = _try_remote_macbook_agent(name, args)
            if remote_res is not None:
                return remote_res
            if (name in MACBOOK_ONLY_TOOLS or is_custom_call) and _is_mac_mini_host():
                return {
                    "ok": False,
                    "macbook_offline": True,
                    "executed_on": "Mac mini (azione bloccata: MacBook Pro spento)",
                    "error": (
                        "Il tuo MacBook Pro in questo momento è SPENTO, in stop o non collegato al tunnel SSH (:8771). "
                        "Non eseguo azioni di schermo/app/file/mouse/tool personalizzati sul Mac mini headless: "
                        "riapri o accendi il MacBook Pro e lo eseguo subito lì."
                    ),
                }

    if is_custom_call:
        if _tool_forge is None:
            return {"ok": False, "error": "Modulo jarvis_tool_forge non disponibile."}
        return _tool_forge.run_custom_tool(name, args=args)

    if name == "manage_custom_tools":
        if _tool_forge is None:
            return {"ok": False, "error": "Modulo jarvis_tool_forge non disponibile."}
        res = _tool_forge.manage_custom_tools(
            action=str(args.get("action", "")),
            name=str(args.get("name", "")),
            goal=str(args.get("goal", "")),
            description=str(args.get("description", "")),
            parameters=args.get("parameters"),
            code=str(args.get("code", "")),
            run_args=args.get("run_args") if isinstance(args.get("run_args"), dict) else None,
            error_context=str(args.get("error_context", "")),
            confirmed=bool(args.get("confirmed", False)),
            job_id=str(args.get("job_id", "")),
            _api_key=str(args.get("_api_key", "")),
        )
        if isinstance(res, dict) and isinstance(res.get("declarations"), list):
            _tool_forge.invalidate_manifest_cache(res["declarations"])
        return res

    if name == "manage_app":
        return manage_app(
            action=str(args.get("action", "")),
            app_name=str(args.get("app_name", "")),
        )
    if name == "manage_browser":
        return manage_browser(
            action=str(args.get("action", "")),
            browser=str(args.get("browser", "")),
            url=str(args.get("url", "")),
            query=str(args.get("query", "")),
            direction=str(args.get("direction", "down")),
            text=str(args.get("text", "")),
            new_tab=bool(args.get("new_tab", False)),
        )
    if name == "see_screen":
        return see_screen(reason=str(args.get("reason", "")))
    if name == "manage_productivity":
        return manage_productivity(
            action=str(args.get("action", "")),
            title=str(args.get("title", "")),
            body=str(args.get("body", "")),
            datetime_iso=str(args.get("datetime_iso", "")),
            query=str(args.get("query", "")),
        )
    if name == "control_system_and_media":
        lvl = args.get("level")
        return control_system_and_media(
            action=str(args.get("action", "")),
            level=int(lvl) if lvl is not None and str(lvl).strip() != "" else None,
            section=str(args.get("section", "")),
        )
    if name == "manage_files":
        return manage_files(
            action=str(args.get("action", "")),
            query=str(args.get("query", "")),
            folder=str(args.get("folder", "Desktop")),
            content=str(args.get("content", "")),
            old_text=str(args.get("old_text", "")),
            new_text=str(args.get("new_text", "")),
            open_in_editor=bool(args.get("open_in_editor", False)),
            confirmed=bool(args.get("confirmed", False)),
        )
    if name == "manage_mail":
        return manage_mail(
            action=str(args.get("action", "")),
            query=str(args.get("query", "")),
            sender=str(args.get("sender", "")),
            year=args.get("year"),
            date_from=str(args.get("date_from", "")),
            date_to=str(args.get("date_to", "")),
            account=str(args.get("account", "")),
            mailbox=str(args.get("mailbox", "all")),
            has_attachments=bool(args.get("has_attachments", False)),
            deep_body_search=bool(args.get("deep_body_search", False)),
            message_id=args.get("message_id"),
            message_ids=args.get("message_ids") if isinstance(args.get("message_ids"), list) else None,
            destination_folder=str(args.get("destination_folder", "")),
            save_attachments=bool(args.get("save_attachments", True)),
            save_email_if_no_attachment=bool(args.get("save_email_if_no_attachment", True)),
            body_format=str(args.get("body_format", "pdf")),
            limit=int(args.get("limit", 25)) if str(args.get("limit", "25")).strip().isdigit() else 25,
            max_emails=int(args.get("max_emails", 150)) if str(args.get("max_emails", "150")).strip().isdigit() else 150,
            dry_run=bool(args.get("dry_run", False)),
            job_id=str(args.get("job_id", "")),
        )
    if name == "control_app_ui":
        return control_app_ui(
            action=str(args.get("action", "")),
            app_name=str(args.get("app_name", "")),
            target=str(args.get("target", "")),
            menu_name=str(args.get("menu_name", "")),
            text=str(args.get("text", "")),
            confirmed=bool(args.get("confirmed", False)),
            human_typing=bool(args.get("human_typing", False)),
        )
    if name == "control_mouse":
        return control_mouse(
            action=str(args.get("action", "")),
            x=args.get("x"),
            y=args.get("y"),
            to_x=args.get("to_x"),
            to_y=args.get("to_y"),
            coord_space=str(args.get("coord_space", "normalized")),
            shape=str(args.get("shape", "")),
            size=args.get("size", 220),
            strokes=args.get("strokes"),
        )
    if name == "run_dev_command":
        return run_dev_command(
            command=str(args.get("command", "")),
            folder=str(args.get("folder", "Desktop")),
        )
    if name == "trigger_jarvis_backup":
        return trigger_jarvis_backup()

    return {"error": "Strumento sconosciuto."}


def pcm_to_wav(pcm, sample_rate, channels=1):
    """Incapsula PCM s16le in un contenitore WAV (header di 44 byte)."""
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(channels)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(pcm)
    return buffer.getvalue()


def analyze_voice_profile(wav_bytes):
    """Estrae in locale l'impronta vocale acustica (voiceprint) da un WAV 16-bit:
    - pitch_hz: frequenza fondamentale mediana F0 (Hz) con autocorrelazione normalizzata anti-ottava
    - pitch_std: variabilità F0 (Hz)
    - centroid_hz: centroide spettrale / brillantezza timbrica (Hz)
    - zcr_hz: tasso di passaggi per lo zero (Hz)
    - bands: distribuzione di energia su 4 bande formantiche [80-250, 250-750, 750-1875, 1875-3750 Hz]
    Permette di distinguere e apprendere le voci di David (uomo adulto), Asia (ragazza 13 anni) e Tommaso (bambino 9 anni)."""
    try:
        with wave.open(io.BytesIO(wav_bytes), "rb") as wav_file:
            if wav_file.getsampwidth() != 2:
                return None
            rate = wav_file.getframerate() or 16000
            frames = wav_file.readframes(wav_file.getnframes())
    except Exception:
        return None
    if len(frames) < 1600:
        return None
    samples = array.array("h")
    samples.frombytes(frames[: len(frames) - (len(frames) % 2)])
    if sys.byteorder != "little":
        samples.byteswap()

    win_size = max(256, int(rate * 0.032))  # ~32 ms
    if len(samples) < win_size:
        return None

    # Seleziona le finestre vocali attive (con energia sopra il rumore di fondo)
    candidate_windows = []
    hop = max(win_size // 2, len(samples) // 32)
    for start in range(0, len(samples) - win_size + 1, hop):
        window = samples[start : start + win_size]
        energy = sum(s * s for s in window) / win_size
        if energy > 8000:  # RMS > ~90
            candidate_windows.append((energy, window))
    if not candidate_windows:
        return None
    candidate_windows.sort(key=lambda x: x[0], reverse=True)
    active_windows = [w for _, w in candidate_windows[:10]]

    decim = 2 if rate >= 16000 else 1
    eff_rate = rate / decim
    min_lag = max(2, int(eff_rate / 380))  # ~380 Hz max
    max_lag = max(min_lag + 4, int(eff_rate / 75))  # ~75 Hz min

    pitches = []
    centroids = []
    zcrs = []
    band_totals = [0.0, 0.0, 0.0, 0.0]

    for win in active_windows:
        n_full = len(win)
        mean_val = sum(win) / n_full
        centered = [s - mean_val for s in win]
        e_full = sum(x * x for x in centered)
        if e_full <= 1.0:
            continue

        # 1. Zero-Crossing Rate (in Hz equivalenti)
        crossings = 0
        diff_sq = 0.0
        prev = centered[0]
        for x in centered[1:]:
            if (prev >= 0 and x < 0) or (prev < 0 and x >= 0):
                crossings += 1
            d = x - prev
            diff_sq += d * d
            prev = x
        zcrs.append((crossings * rate) / (2.0 * n_full))

        # 2. Centroide spettrale stimato dal rapporto energia derivata / energia totale
        centroid = (rate / (2.0 * math.pi)) * math.sqrt(diff_sq / e_full)
        centroids.append(centroid)

        # 3. Pitch F0 con autocorrelazione normalizzata e guardia contro errori di ottava
        seq = centered[::decim]
        n = len(seq)
        d_min = max(2, min_lag)
        d_max = min(n - 16, max_lag)
        if d_min < d_max:
            corrs = {}
            # Prefisso delle somme quadrate per normalizzazione rapida
            prefix_sq = [0.0] * (n + 1)
            for idx, val in enumerate(seq):
                prefix_sq[idx + 1] = prefix_sq[idx] + val * val

            passed_zero = False
            for lag in range(1, d_max + 1):
                m = n - lag
                if m <= 8:
                    break
                e0 = prefix_sq[m]
                e1 = prefix_sq[n] - prefix_sq[lag]
                denom = math.sqrt(e0 * e1)
                if denom <= 1.0:
                    continue
                c = 0.0
                for i in range(m):
                    c += seq[i] * seq[i + lag]
                r = c / denom
                if r <= 0:
                    passed_zero = True
                if lag >= d_min and passed_zero:
                    corrs[lag] = r

            if corrs:
                # Trova i massimi locali significativi
                lags_sorted = sorted(corrs.keys())
                peaks = []
                for idx_l, lag in enumerate(lags_sorted):
                    r = corrs[lag]
                    if r < 0.30:
                        continue
                    prev_r = corrs.get(lag - 1, -1.0)
                    next_r = corrs.get(lag + 1, -1.0)
                    if r >= prev_r and r >= next_r:
                        peaks.append((lag, r))
                if not peaks:
                    best_lag = max(corrs, key=corrs.get)
                    if corrs[best_lag] >= 0.30:
                        peaks = [(best_lag, corrs[best_lag])]

                if peaks:
                    r_max = max(p[1] for p in peaks)
                    # Criterio McLeod / Praat: il primo picco che raggiunge almeno l'88% del
                    # massimo assoluto corrisponde al vero periodo fondamentale T0 (evita le
                    # sub-armoniche 2*T0 a metà frequenza che hanno correlazione <= r(T0)).
                    chosen_lag, chosen_r = next(
                        (p for p in peaks if p[1] >= 0.88 * r_max), peaks[0]
                    )
                    f0 = eff_rate / chosen_lag
                    if 75 <= f0 <= 380:
                        pitches.append(f0)

        # 4. Energie su 4 bande formantiche tramite DFT a 64 punti su segnale a ~8 kHz
        dft_len = 64
        if len(seq) >= dft_len:
            sub = seq[:dft_len]
            bin_hz = eff_rate / dft_len
            for k in range(1, dft_len // 2):
                freq = k * bin_hz
                if freq < 80 or freq > 3800:
                    continue
                angle_step = 2.0 * math.pi * k / dft_len
                re_sum = 0.0
                im_sum = 0.0
                for n_idx, sample_val in enumerate(sub):
                    ang = angle_step * n_idx
                    re_sum += sample_val * math.cos(ang)
                    im_sum -= sample_val * math.sin(ang)
                pwr = re_sum * re_sum + im_sum * im_sum
                if freq <= 250:
                    band_totals[0] += pwr
                elif freq <= 750:
                    band_totals[1] += pwr
                elif freq <= 1875:
                    band_totals[2] += pwr
                else:
                    band_totals[3] += pwr

    if not pitches:
        return None
    pitches.sort()
    median_f0 = round(pitches[len(pitches) // 2], 1)
    mean_f0 = sum(pitches) / len(pitches)
    std_f0 = round(math.sqrt(sum((p - mean_f0) ** 2 for p in pitches) / len(pitches)), 1)
    avg_centroid = round(sum(centroids) / max(1, len(centroids)), 1)
    avg_zcr = round(sum(zcrs) / max(1, len(zcrs)), 1)
    total_band_pwr = sum(band_totals) or 1.0
    bands = [round(b / total_band_pwr, 4) for b in band_totals]

    if median_f0 < 180:
        voice_type = "adulto (probabile David)"
    elif median_f0 >= 195:
        voice_type = "voce giovane/acuta (probabile Tommaso o Asia)"
    else:
        voice_type = "intermedia"

    return {
        "pitch_hz": median_f0,
        "pitch_std": std_f0,
        "centroid_hz": avg_centroid,
        "zcr_hz": avg_zcr,
        "bands": bands,
        "voice_type": voice_type,
    }


