#!/usr/bin/env python3
"""Live read-only & safe-control monitor for BOINC running on the Mac mini."""

import os
import re
import subprocess
import time
import xml.etree.ElementTree as ET
from pathlib import Path

BOINC_BASE = Path(os.environ.get("JARVIS_BOINC_DIR", str(Path.home() / "science" / "boinc")))
BOINC_BIN = BOINC_BASE / "bin" / "boinccmd"
BOINC_DATA = BOINC_BASE / "data"
BOINC_LOG = BOINC_BASE / "logs" / "boinc.log"

_SENSITIVE_RE = re.compile(
    r"(authenticator|account\s*key|passwd|password|secret|token)\s*[:=]\s*\S+|[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}",
    re.IGNORECASE,
)


def _run_cmd(args, cwd=None, timeout=8):
    try:
        proc = subprocess.run(
            args,
            cwd=str(cwd) if cwd else None,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        return proc.returncode, proc.stdout or "", proc.stderr or ""
    except Exception as exc:
        return -1, "", str(exc)


def _boinccmd(*args, timeout=8):
    if not BOINC_BIN.exists():
        return -1, "", "boinccmd non trovato"
    return _run_cmd([str(BOINC_BIN), "--unix_domain", *args], cwd=BOINC_DATA, timeout=timeout)


def _safe_float(val, default=0.0):
    try:
        return float(val)
    except (TypeError, ValueError):
        return default


def _safe_int(val, default=0):
    try:
        return int(float(val))
    except (TypeError, ValueError):
        return default


def _parse_cc_status(text):
    info = {
        "cpu_mode": "unknown",
        "cpu_suspended": False,
        "cpu_suspend_reason": "",
        "network_status": "",
    }
    section = ""
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        low = line.lower()
        if low.startswith("network connection status:"):
            info["network_status"] = line.split(":", 1)[1].strip()
        elif low == "cpu status":
            section = "cpu"
        elif low in ("gpu status", "network status"):
            section = low.split()[0]
        elif section == "cpu":
            if low == "suspended":
                info["cpu_suspended"] = True
            elif low == "not suspended":
                info["cpu_suspended"] = False
            elif low.startswith("suspend reason:"):
                info["cpu_suspend_reason"] = line.split(":", 1)[1].strip()
            elif low.startswith("current mode:"):
                info["cpu_mode"] = line.split(":", 1)[1].strip()
    return info


def _read_slot_details(slot_num):
    """Inspect BOINC slot directory for real dataset/input filenames and live parameters."""
    if slot_num is None or slot_num < 0:
        return {"files": [], "dataset": "", "app_name": "", "extra_line": ""}
    slot_dir = BOINC_DATA / "slots" / str(slot_num)
    if not slot_dir.exists():
        return {"files": [], "dataset": "", "app_name": "", "extra_line": ""}

    interesting = []
    dataset = ""
    app_name = ""
    extra_line = ""
    try:
        for entry in sorted(slot_dir.iterdir()):
            fname = entry.name
            if fname.startswith("dataset-"):
                dataset = fname
                interesting.append(fname)
            elif fname.endswith((".dat", ".sieveinput", ".405")) or fname.startswith("JPLEPH"):
                interesting.append(fname)
    except Exception:
        pass

    init_xml = slot_dir / "init_data.xml"
    if init_xml.exists():
        try:
            txt = init_xml.read_text(encoding="utf-8", errors="ignore")
            m_app = re.search(r"<app_name>([^<]+)</app_name>", txt)
            if m_app:
                app_name = m_app.group(1).strip()
            for m_f in re.findall(r"<app_file>([^<]+)</app_file>", txt):
                if m_f.endswith((".sieveinput", ".dat")) and m_f not in interesting:
                    interesting.append(m_f)
        except Exception:
            pass

    sieve_log = slot_dir / "sr2sieve.log"
    if sieve_log.exists():
        try:
            for line in sieve_log.read_text(encoding="utf-8", errors="ignore").splitlines():
                if "started:" in line:
                    extra_line = line.split("started:", 1)[1].strip()
        except Exception:
            pass

    return {
        "files": interesting[:6],
        "dataset": dataset,
        "app_name": app_name,
        "extra_line": extra_line,
    }


def _describe_project(project_name, project_url):
    key = f"{project_name} {project_url}".lower()
    if "worldcommunitygrid" in key:
        return {
            "category": "Medicina / Oncologia",
            "organization": "Krembil Research Institute & University Health Network (Toronto, Canada)",
            "project_mission": (
                "World Community Grid è una piattaforma scientifica umanitaria che mette la potenza di calcolo "
                "dei volontari al servizio di ospedali e centri di ricerca pubblici per studiare tumori, "
                "malattie rare, nuovi farmaci e sostenibilità."
            ),
            "real_world_impact": (
                "Aiuta medici e bioinformatici a identificare firme genetiche più precise per diagnosticare "
                "i tumori in fase precoce e scegliere terapie personalizzate più efficaci."
            ),
        }
    if "einstein" in key:
        return {
            "category": "Astrofisica / Spazio",
            "organization": "Max Planck Institute for Gravitational Physics (Germania) & Univ. of Wisconsin-Milwaukee",
            "project_mission": (
                "Einstein@Home analizza dati reali provenienti dai grandi osservatori astronomici (il telescopio spaziale "
                "Fermi-LAT della NASA, i radiotelescopi e gli interferometri LIGO/Virgo) per scoprire nuove pulsar "
                "e segnali di onde gravitazionali continue."
            ),
            "real_world_impact": (
                "Permette di scoprire stelle di neutroni invisibili ai telescopi tradizionali, mettere alla prova "
                "la Relatività Generale di Einstein e mappare gli oggetti più estremi della nostra galassia."
            ),
        }
    if "primegrid" in key:
        return {
            "category": "Matematica Pura",
            "organization": "PrimeGrid International Mathematics Project (comunità scientifica internazionale)",
            "project_mission": (
                "PrimeGrid ricerca numeri primi rarissimi e giganteschi e lavora per dimostrare celebri congetture "
                "ancora aperte nella teoria dei numeri (come i problemi di Sierpiński, Riesel e Cullen/Woodall)."
            ),
            "real_world_impact": (
                "I risultati entrano nella letteratura matematica ufficiale (PrimePages/OEIS) e fanno evolvere "
                "gli algoritmi numerici e di crittografia alla base della sicurezza informatica moderna."
            ),
        }
    if "rosetta" in key:
        return {
            "category": "Biologia / Nuovi Farmaci",
            "organization": "Institute for Protein Design — University of Washington (USA)",
            "project_mission": (
                "Rosetta@home simula la struttura tridimensionale delle proteine per capire come si ripiegano "
                "e progettare nuove proteine sintetiche utili contro malattie umane."
            ),
            "real_world_impact": (
                "Accelera lo sviluppo di nuovi vaccini e farmaci mirati contro tumori, Alzheimer, malaria e virus."
            ),
        }
    if "climateprediction" in key:
        return {
            "category": "Climatologia",
            "organization": "University of Oxford (Regno Unito)",
            "project_mission": (
                "Esegue migliaia di simulazioni climatiche ad alta risoluzione per migliorare i modelli sul "
                "riscaldamento globale ed eventi meteorologici estremi."
            ),
            "real_world_impact": (
                "Aiuta scienziati e governi a prevedere con maggiore precisione siccità, ondate di calore e rischi climatici."
            ),
        }
    if "denis" in key:
        return {
            "category": "Medicina / Cardiologia",
            "organization": "Universidad San Jorge (Spagna)",
            "project_mission": (
                "Simula il comportamento elettrico delle cellule del muscolo cardiaco umano per studiare aritmie "
                "e patologie del cuore."
            ),
            "real_world_impact": (
                "Supporta la ricerca cardiologica nella prevenzione di aritmie pericolose e nella messa a punto di cure."
            ),
        }
    if "boinc.berkeley.edu/central" in key or "boinc central" in key:
        return {
            "category": "Ricerca Multidisciplinare",
            "organization": "UC Berkeley (Space Sciences Laboratory, USA)",
            "project_mission": (
                "Piattaforma ufficiale dell'Università della California Berkeley che ospita esperimenti scientifici "
                "di piccoli gruppi universitari che non hanno un proprio server dedicato."
            ),
            "real_world_impact": (
                "Consente anche a piccoli laboratori accademici di eseguire simulazioni scientifiche su larga scala."
            ),
        }
    return {
        "category": "Ricerca Scientifica",
        "organization": "Progetto BOINC distribuito",
        "project_mission": f"Progetto scientifico distribuito ({project_name or project_url}) gestito tramite BOINC.",
        "real_world_impact": "Contribuisce con tempo di calcolo reale a simulazioni e analisi dati della ricerca pubblica.",
    }


def _describe_task_study(name, wu_name, project_name, project_url, slot_details):
    base = _describe_project(project_name, project_url)
    low_name = f"{name} {wu_name}".lower()
    ds = (slot_details or {}).get("dataset", "")
    extra = (slot_details or {}).get("extra_line", "")
    files = (slot_details or {}).get("files") or []

    study_title = project_name or "Calcolo Scientifico"
    task_focus = (
        f"Elaborazione del pacchetto scientifico {name} per {project_name}. "
        "Il Mac mini esegue i calcoli assegnati dal server, salva checkpoint su disco ogni 60 secondi "
        "e invia i risultati validati alla comunità scientifica."
    )

    if "worldcommunitygrid" in project_url.lower() or low_name.startswith("mcm1_"):
        study_title = "Mapping Cancer Markers (Ricerca sul Cancro)"
        cancer_desc = "tessuti tumorali e biomarcatori genetici"
        ds_low = ds.lower()
        if "ovarian" in ds_low:
            cancer_desc = "tumore ovarico (confronto tra stadio precoce e stadio avanzato)"
        elif "lung" in ds_low:
            cancer_desc = "tumore ai polmoni"
        elif "breast" in ds_low:
            cancer_desc = "tumore al seno"
        elif "sarcoma" in ds_low:
            cancer_desc = "sarcoma dei tessuti molli"
        elif "prostate" in ds_low:
            cancer_desc = "tumore alla prostata"
        elif "pancrea" in ds_low:
            cancer_desc = "tumore al pancreas"
        ds_note = f" Dataset reale in analisi: {ds}." if ds else ""
        task_focus = (
            f"Questo pacchetto sta analizzando combinazioni di marcatori genetici legati al {cancer_desc}. "
            "Il Mac mini confronta migliaia di firme molecolari per individuare quali gruppi di geni distinguono "
            f"con maggiore precisione i diversi stadi della malattia.{ds_note}"
        )
    elif "einstein" in project_url.lower() or low_name.startswith(("lateah", "fgrp", "o2", "o3", "o4")):
        if low_name.startswith("lateah") or "fgrp" in low_name:
            study_title = "Fermi-LAT Gamma-Ray Pulsar Search #5"
            freq_match = re.search(r"lateah[a-z0-9]+_([0-9.]+)_([0-9]+)", low_name)
            freq_note = (
                f" nella banda intorno a {freq_match.group(1)} Hz (porzione di cielo #{freq_match.group(2)})"
                if freq_match
                else ""
            )
            task_focus = (
                f"Ricerca di nuove pulsar a raggi gamma (stelle di neutroni super-dense che ruotano centinaia di volte al secondo) "
                f"nei dati reali raccolti dal telescopio spaziale Fermi della NASA{freq_note}. "
                "Il calcolo utilizza anche le effemeridi planetarie NASA JPL (JPLEPH.405) per compensare il movimento della Terra nello spazio."
            )
        else:
            study_title = "Ricerca Onde Gravitazionali / Radio Pulsar"
            task_focus = (
                "Analisi spettrale di dati astrofisici provenienti da radiotelescopi o interferometri LIGO/Virgo "
                "alla ricerca di deboli segnali periodici emessi da stelle di neutroni rotanti."
            )
    elif "primegrid" in project_url.lower() or low_name.startswith(("sr5sieve", "pps", "llr", "gfn")):
        if low_name.startswith("sr5sieve"):
            study_title = "Sierpiński / Riesel Base 5 (Setaccio Matematico)"
            range_note = f" Intervallo attivo del setaccio: {extra}." if extra else ""
            task_focus = (
                "Questo pacchetto fa il 'setaccio' su oltre 9 milioni di numeri candidati giganteschi della forma "
                "k × 5^n ± 1 (78 sequenze matematiche aperte). Ogni volta che il Mac mini trova un divisore primo, "
                "elimina quel candidato e fa risparmiare ore di calcolo ai test finali che cercano nuovi numeri primi record."
                f"{range_note}"
            )
        else:
            study_title = "PrimeGrid — Ricerca Numeri Primi"
            task_focus = (
                "Test matematico ad alta precisione su numeri di milioni di cifre alla ricerca di nuovi numeri primi "
                "rari e record mondiali per la teoria dei numeri."
            )
    elif "rosetta" in project_url.lower():
        study_title = "Rosetta@home — Ripiegamento Proteine"
        task_focus = (
            "Simulazione energetica tridimensionale del ripiegamento di una proteina per prevederne la forma esatta "
            "e guidare la progettazione di nuovi farmaci e terapie mirate."
        )

    return {
        "study_title": study_title,
        "category": base["category"],
        "organization": base["organization"],
        "project_mission": base["project_mission"],
        "task_focus": task_focus,
        "real_world_impact": base["real_world_impact"],
        "live_files": files,
        "dataset": ds,
    }


def _parse_tasks(text, project_names_by_url):
    tasks = []
    current = None
    for raw in text.splitlines():
        line = raw.strip()
        if re.match(r"^\d+\)\s*-+$", line):
            if current:
                tasks.append(current)
            current = {}
            continue
        if current is None or ":" not in line:
            continue
        key, val = line.split(":", 1)
        current[key.strip()] = val.strip()
    if current:
        tasks.append(current)

    normalized = []
    for t in tasks:
        url = t.get("project URL", "")
        state = t.get("state", "")
        active_state = t.get("active_task_state", "")
        sched_state = t.get("scheduler state", "")
        frac = _safe_float(t.get("fraction done"), 0.0)
        elapsed = _safe_float(t.get("elapsed task time"), 0.0)
        cpu_time = _safe_float(t.get("current CPU time"), 0.0)
        ckpt_time = _safe_float(t.get("CPU time at last checkpoint"), 0.0)
        rem = _safe_float(t.get("estimated CPU time remaining"), 0.0)
        slot_num = _safe_int(t.get("slot"), -1) if "slot" in t else -1
        ws_raw = t.get("working set size", "")
        ws_mb = 0.0
        m_ws = re.search(r"([0-9.]+)\s*(MB|GB|KB|bytes)", ws_raw, re.IGNORECASE)
        if m_ws:
            val_num = _safe_float(m_ws.group(1))
            unit = m_ws.group(2).upper()
            if unit == "GB":
                ws_mb = val_num * 1024.0
            elif unit == "MB":
                ws_mb = val_num
            elif unit == "KB":
                ws_mb = val_num / 1024.0
            else:
                ws_mb = val_num / (1024.0 * 1024.0)

        is_active = active_state in ("EXECUTING", "SUSPENDED") and sched_state == "scheduled"
        proj_name = project_names_by_url.get(url) or url.replace("https://", "").replace("http://", "").strip("/")
        slot_details = _read_slot_details(slot_num) if slot_num >= 0 else {"files": [], "dataset": "", "app_name": "", "extra_line": ""}
        study = _describe_task_study(t.get("name", ""), t.get("WU name", ""), proj_name, url, slot_details)
        normalized.append(
            {
                "name": t.get("name", ""),
                "wu_name": t.get("WU name", ""),
                "project_url": url,
                "project_name": proj_name,
                "received": t.get("received", ""),
                "deadline": t.get("report deadline", ""),
                "state": state,
                "scheduler_state": sched_state,
                "active_state": active_state,
                "is_active": is_active,
                "slot": slot_num,
                "fraction_done": round(max(0.0, min(1.0, frac)), 6),
                "progress_pct": round(max(0.0, min(100.0, frac * 100.0)), 2),
                "elapsed_sec": round(elapsed, 1),
                "cpu_sec": round(cpu_time, 1),
                "checkpoint_sec": round(ckpt_time, 1),
                "remaining_sec": round(rem, 1),
                "working_set_mb": round(ws_mb, 1),
                "pid": _safe_int(t.get("PID"), 0),
                "ready_to_report": t.get("ready to report", "").lower() == "yes",
                "study": study,
            }
        )
    normalized.sort(key=lambda item: (0 if item["is_active"] else 1, -item["progress_pct"], item["name"]))
    return normalized


def _read_client_state():
    state_file = BOINC_DATA / "client_state.xml"
    projects = []
    project_names = {}
    acct_mgr = None
    host_info = {}
    if not state_file.exists():
        return projects, project_names, acct_mgr, host_info
    try:
        root = ET.parse(str(state_file)).getroot()
    except Exception:
        return projects, project_names, acct_mgr, host_info

    hi = root.find("host_info")
    if hi is not None:
        host_info = {
            "domain_name": hi.findtext("domain_name") or "",
            "cpu_model": hi.findtext("p_model") or "",
            "ncpus": _safe_int(hi.findtext("p_ncpus"), 0),
            "os_name": hi.findtext("os_name") or "",
            "os_version": hi.findtext("os_version") or "",
            "whetstone_mips": round(_safe_float(hi.findtext("p_fpops")) / 1e6, 0),
            "dhrystone_mips": round(_safe_float(hi.findtext("p_iops")) / 1e6, 0),
        }

    for proj in root.findall("project"):
        url = (proj.findtext("master_url") or "").strip()
        name = (proj.findtext("project_name") or "").strip() or url.replace("https://", "").replace("http://", "").strip("/")
        if url:
            project_names[url] = name
        proj_info = _describe_project(name, url)
        projects.append(
            {
                "name": name,
                "url": url,
                "category": proj_info["category"],
                "organization": proj_info["organization"],
                "mission": proj_info["project_mission"],
                "impact": proj_info["real_world_impact"],
                "host_total_credit": round(_safe_float(proj.findtext("host_total_credit")), 2),
                "host_expavg_credit": round(_safe_float(proj.findtext("host_expavg_credit")), 2),
                "jobs_succeeded": _safe_int(proj.findtext("njobs_success")),
                "jobs_failed": _safe_int(proj.findtext("njobs_error")),
                "attached_via_acct_mgr": proj.find("attached_via_acct_mgr") is not None,
                "dont_request_more_work": proj.find("dont_request_more_work") is not None,
                "suspended": proj.find("suspended_via_gui") is not None,
            }
        )

    am_file = BOINC_DATA / "acct_mgr_url.xml"
    if am_file.exists():
        try:
            am_root = ET.parse(str(am_file)).getroot()
            acct_mgr = {
                "name": (am_root.findtext("name") or "Science United").strip(),
                "url": (am_root.findtext("url") or "").strip(),
            }
        except Exception:
            acct_mgr = None

    return projects, project_names, acct_mgr, host_info


def _read_xfer_history():
    xfer_file = BOINC_DATA / "daily_xfer_history.xml"
    total_down = 0.0
    total_up = 0.0
    today_down = 0.0
    today_up = 0.0
    days = []
    if not xfer_file.exists():
        return {
            "total_down_bytes": 0,
            "total_up_bytes": 0,
            "today_down_bytes": 0,
            "today_up_bytes": 0,
            "days_tracked": 0,
        }
    try:
        root = ET.parse(str(xfer_file)).getroot()
        today_day = int(time.time() // 86400)
        for dx in root.findall("dx"):
            when = _safe_int(dx.findtext("when"))
            up = _safe_float(dx.findtext("up"))
            down = _safe_float(dx.findtext("down"))
            total_up += up
            total_down += down
            days.append((when, up, down))
            if when == today_day:
                today_up += up
                today_down += down
        if days and today_down == 0 and today_up == 0:
            # Latest recorded UTC day
            days.sort(key=lambda item: item[0])
            _, today_up, today_down = days[-1]
    except Exception:
        pass
    return {
        "total_down_bytes": int(total_down),
        "total_up_bytes": int(total_up),
        "today_down_bytes": int(today_down),
        "today_up_bytes": int(today_up),
        "days_tracked": len(days),
    }


def _read_limits():
    prefs_file = BOINC_DATA / "global_prefs_override.xml"
    profile_file = BOINC_DATA / "active_profile.txt"
    limits = {
        "max_ncpus_pct": 50.0,
        "cpu_usage_limit": 50.0,
        "suspend_cpu_usage": 25.0,
        "disk_interval_sec": 60.0,
        "disk_max_gb": 10.0,
        "ram_max_busy_pct": 25.0,
        "ram_max_idle_pct": 35.0,
        "profile_mode": "day",
        "profile_label": "Giorno Bilanciato (1 core @ 50%)",
        "profile_schedule": "00:00–07:00 Turbo (2 core @ 100%) • 07:00–00:00 Giorno (1 core @ 50%)",
    }
    if prefs_file.exists():
        try:
            root = ET.parse(str(prefs_file)).getroot()
            limits["max_ncpus_pct"] = _safe_float(root.findtext("max_ncpus_pct"), 50.0)
            limits["cpu_usage_limit"] = _safe_float(root.findtext("cpu_usage_limit"), 50.0)
            limits["suspend_cpu_usage"] = _safe_float(root.findtext("suspend_cpu_usage"), 25.0)
            limits["disk_interval_sec"] = _safe_float(root.findtext("disk_interval"), 60.0)
            limits["disk_max_gb"] = _safe_float(root.findtext("disk_max_used_gb"), 10.0)
            limits["ram_max_busy_pct"] = _safe_float(root.findtext("ram_max_used_busy_pct"), 25.0)
            limits["ram_max_idle_pct"] = _safe_float(root.findtext("ram_max_used_idle_pct"), 35.0)
        except Exception:
            pass
    mode = ""
    if profile_file.exists():
        try:
            mode = profile_file.read_text(encoding="utf-8", errors="ignore").strip().lower()
        except Exception:
            mode = ""
    if not mode:
        mode = "night" if limits["max_ncpus_pct"] >= 90.0 and limits["cpu_usage_limit"] >= 90.0 else "day"
    limits["profile_mode"] = mode
    limits["profile_label"] = (
        "Turbo Notturno (2 core @ 100%)" if mode == "night" else "Giorno Bilanciato (1 core @ 50%)"
    )
    return limits


def _read_system_metrics():
    uptime_text = ""
    load_avg = ""
    rc, out, _ = _run_cmd(["/usr/bin/uptime"], timeout=4)
    if rc == 0 and out.strip():
        uptime_text = out.strip()
        m_load = re.search(r"load averages?:\s*(.+)$", uptime_text)
        if m_load:
            load_avg = m_load.group(1).strip()

    boinc_running = False
    boinc_cpu = 0.0
    boinc_ram_mb = 0.0
    worker_procs = []
    rc, out, _ = _run_cmd(["/bin/ps", "-ax", "-o", "pid=,pcpu=,rss=,comm=,args="], timeout=4)
    if rc == 0:
        for line in out.splitlines():
            parts = line.strip().split(None, 4)
            if len(parts) < 5:
                continue
            pid_s, cpu_s, rss_s, _comm, args_s = parts
            if "/science/boinc/bin/boinc" in args_s:
                boinc_running = True
                boinc_cpu += _safe_float(cpu_s)
                boinc_ram_mb += _safe_float(rss_s) / 1024.0
            elif "/projects/" in args_s or "sr2sieve" in args_s or "srw_mac" in args_s:
                boinc_cpu += _safe_float(cpu_s)
                boinc_ram_mb += _safe_float(rss_s) / 1024.0
                worker_procs.append(
                    {
                        "pid": _safe_int(pid_s),
                        "cpu_pct": round(_safe_float(cpu_s), 1),
                        "ram_mb": round(_safe_float(rss_s) / 1024.0, 1),
                        "name": Path(args_s.split()[0]).name,
                    }
                )

    power_schedule = []
    rc, out, _ = _run_cmd(["/usr/bin/pmset", "-g", "sched"], timeout=4)
    if rc == 0:
        for line in out.splitlines():
            s = line.strip()
            if s and not s.lower().startswith("repeating"):
                power_schedule.append(s)

    return {
        "boinc_running": boinc_running,
        "boinc_cpu_pct": round(boinc_cpu, 1),
        "boinc_ram_mb": round(boinc_ram_mb, 1),
        "worker_procs": worker_procs,
        "uptime_text": uptime_text,
        "load_avg": load_avg,
        "power_schedule": power_schedule,
    }


def _read_sanitized_logs(max_lines=40):
    if not BOINC_LOG.exists():
        return []
    try:
        with BOINC_LOG.open("r", encoding="utf-8", errors="replace") as fh:
            lines = fh.readlines()[-max_lines:]
    except Exception:
        return []
    clean = []
    for line in lines:
        s = line.rstrip("\r\n")
        if not s:
            continue
        s = _SENSITIVE_RE.sub("[redacted]", s)
        clean.append(s)
    return clean


def get_science_status():
    """Return full JSON-serializable snapshot of BOINC status on this host."""
    now_str = time.strftime("%d/%m/%Y %H:%M:%S")
    if not BOINC_BIN.exists() or not BOINC_DATA.exists():
        return {
            "installed": False,
            "running": False,
            "timestamp": now_str,
            "message": "BOINC non è installato su questo host (gira sul Mac mini).",
        }

    projects, project_names, acct_mgr, host_info = _read_client_state()
    xfer = _read_xfer_history()
    limits = _read_limits()
    sys_info = _read_system_metrics()

    rc_cc, out_cc, _ = _boinccmd("--get_cc_status")
    cc_status = _parse_cc_status(out_cc) if rc_cc == 0 else {"cpu_mode": "offline", "cpu_suspended": True, "cpu_suspend_reason": "Client non raggiungibile", "network_status": ""}

    rc_t, out_t, _ = _boinccmd("--get_tasks")
    tasks = _parse_tasks(out_t, project_names) if rc_t == 0 else []

    active_tasks = [t for t in tasks if t["is_active"]]
    queued_tasks = [t for t in tasks if not t["is_active"]]

    total_credits = round(sum(p["host_total_credit"] for p in projects), 2)
    total_succeeded = sum(p["jobs_succeeded"] for p in projects)
    total_failed = sum(p["jobs_failed"] for p in projects)
    total_active_cpu_sec = round(sum(t["cpu_sec"] for t in tasks), 1)

    if not sys_info["boinc_running"] or rc_cc != 0:
        overall_state = "offline"
        overall_label = "BOINC Fermo"
    elif cc_status["cpu_mode"].lower() == "never":
        overall_state = "paused"
        overall_label = "In Pausa Manuale"
    elif active_tasks:
        if cc_status["cpu_suspended"] and cc_status["cpu_suspend_reason"]:
            overall_state = "throttled"
            overall_label = f"In Pausa ({cc_status['cpu_suspend_reason']})"
        else:
            overall_state = "computing"
            overall_label = "In Calcolo Scientifico"
    else:
        overall_state = "idle"
        overall_label = "In Attesa di Pacchetti"

    return {
        "installed": True,
        "running": sys_info["boinc_running"] and rc_cc == 0,
        "timestamp": now_str,
        "overall_state": overall_state,
        "overall_label": overall_label,
        "cc_status": cc_status,
        "account_manager": acct_mgr,
        "host": host_info,
        "limits": limits,
        "summary": {
            "active_count": len(active_tasks),
            "queued_count": len(queued_tasks),
            "total_tasks": len(tasks),
            "total_credits": total_credits,
            "jobs_succeeded": total_succeeded,
            "jobs_failed": total_failed,
            "active_cpu_sec": total_active_cpu_sec,
            "projects_count": len(projects),
        },
        "transfer": xfer,
        "system": sys_info,
        "tasks": tasks,
        "projects": projects,
        "logs": _read_sanitized_logs(40),
    }


def control_science(action):
    """Execute a safe BOINC control command (pause, resume, sync, night/turbo, day, auto)."""
    act = str(action or "").strip().lower()
    if not BOINC_BIN.exists():
        return False, "BOINC non presente su questo host."
    if act == "pause":
        rc, _, err = _boinccmd("--set_run_mode", "never")
        return (rc == 0), ("Calcolo messo in pausa." if rc == 0 else f"Errore pausa: {err}")
    if act == "resume":
        rc, _, err = _boinccmd("--set_run_mode", "auto")
        return (rc == 0), ("Calcolo ripreso secondo il profilo attivo." if rc == 0 else f"Errore ripresa: {err}")
    if act in ("night", "turbo", "day", "auto"):
        profile_script = BOINC_BASE / "set-profile.sh"
        if not profile_script.exists():
            return False, "Script set-profile.sh non trovato sul Mac mini."
        arg = "night" if act in ("night", "turbo") else act
        rc, out, err = _run_cmd([str(profile_script), arg], cwd=BOINC_BASE, timeout=10)
        if rc == 0:
            label = "Turbo (2 core @ 100%)" if arg == "night" else ("Giorno (1 core @ 50%)" if arg == "day" else "Automatico per fascia oraria")
            return True, f"Profilo impostato su: {label}."
        return False, f"Errore cambio profilo: {err or out}"
    if act == "sync":
        _boinccmd("--acct_mgr", "sync", timeout=15)
        projects, _, _, _ = _read_client_state()
        for proj in projects:
            if proj.get("url") and not proj.get("dont_request_more_work"):
                _boinccmd("--project", proj["url"], "update", timeout=8)
        return True, "Sincronizzazione con i server scientifici avviata."
    return False, f"Azione non supportata: {act}"
