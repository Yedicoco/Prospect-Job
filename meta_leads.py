"""Connecteur officiel Meta Lead Ads -> file persistante -> CRM B2C.

Aucun scraping, aucun message sortant. Les secrets restent dans l'environnement.
"""
from __future__ import annotations

import json
import os
import re
import time
import unicodedata
from datetime import datetime, timedelta, timezone
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import yallah_autonome as autonome

GRAPH_HOST = "https://graph.facebook.com"


class MetaAPIError(RuntimeError):
    def __init__(self, status: int, headers=None):
        self.status = int(status)
        self.headers = dict(headers or {})
        super().__init__(f"Meta Graph API HTTP {self.status}")


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _truthy(value) -> bool:
    if isinstance(value, bool):
        return value
    return str(value or "").strip().casefold() in {
        "1", "true", "yes", "oui", "o", "j'accepte", "j’accepte",
        "accept", "accepted", "agree", "agreed",
    }


def normalize_fields(field_data) -> dict[str, str]:
    """Aplati field_data Meta sans interpréter des champs inconnus comme un consentement."""
    result = {}
    if not isinstance(field_data, list):
        raise ValueError("field_data Meta invalide")
    for item in field_data:
        if not isinstance(item, dict) or not isinstance(item.get("name"), str):
            continue
        folded = unicodedata.normalize("NFKD", item["name"].casefold())
        folded = "".join(char for char in folded if not unicodedata.combining(char))
        name = re.sub(r"[^a-z0-9]+", "_", folded).strip("_")
        values = item.get("values", [])
        if isinstance(values, list):
            value = ", ".join(str(v).strip() for v in values if v is not None)
        elif values is None:
            value = ""
        else:
            value = str(values)
        if name and value:
            result[name] = value[:1000]
    return result


def map_lead(lead: dict) -> dict:
    fields = normalize_fields(lead.get("field_data", []))

    def first(*keys):
        for key in keys:
            value = fields.get(key, "").strip()
            if value:
                return value
        return ""

    first_name = first("first_name", "prenom")
    last_name = first("last_name", "nom")
    name = first("full_name", "name", "nom_complet") or " ".join(x for x in (first_name, last_name) if x)
    phone = first("phone_number", "phone", "telephone", "tel", "mobile")
    email = first("email", "e_mail", "adresse_email")
    city = first("city", "ville")
    district = first("neighborhood", "district", "quartier", "zone")
    message = first("message", "description", "besoin", "your_message", "decrivez_votre_besoin")
    service = first("service", "service_type", "type_de_service", "prestation")
    if service and service.casefold() not in (message or "").casefold():
        message = (message + " — " if message else "") + "Service demandé : " + service
    if not message:
        message = "Demande reçue via formulaire publicitaire Meta."

    # Un champ de consentement général autorise uniquement le traitement/recontact lié à la demande.
    # L'opt-in WhatsApp doit être un champ distinct mentionnant explicitement WhatsApp.
    consent_recontact = False
    consent_whatsapp = False
    for key, value in fields.items():
        key_norm = key.casefold()
        if not any(term in key_norm for term in ("consent", "opt_in", "optin", "agree", "accept")):
            continue
        if not _truthy(value):
            continue
        if "whatsapp" in key_norm or "wa_opt" in key_norm:
            consent_whatsapp = True
        else:
            consent_recontact = True

    return {
        "source": "publicite_formulaire",
        "nom": name[:160],
        "email": email[:254],
        "tel": phone[:40],
        "whatsapp": phone[:40] if consent_whatsapp else "",
        "ville": city[:100],
        "quartier": district[:100],
        "message_brut": message[:4000],
        "consentement_recontact": consent_recontact,
        "consentement_whatsapp": consent_whatsapp,
        "canal_prefere": "whatsapp" if consent_whatsapp else ("email" if email else "appel"),
        "langue_preferee": (lambda raw: "darija" if raw in ("darija", "ary") else ("arabe" if raw in ("ar", "arabic", "العربية") else "fr"))(first("language", "preferred_language", "langue").casefold()),
        "meta_lead_id": str(lead.get("id") or ""),
        "meta_form_id": str(lead.get("form_id") or ""),
        "meta_ad_id": str(lead.get("ad_id") or ""),
        "meta_adgroup_id": str(lead.get("adgroup_id") or ""),
    }


def fetch_lead(leadgen_id: str, *, token: str, version: str, opener=urlopen) -> dict:
    if not re.fullmatch(r"v\d+\.\d+", version):
        raise ValueError("Version Graph API Meta invalide")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,120}", str(leadgen_id)):
        raise ValueError("Identifiant lead Meta invalide")
    url = f"{GRAPH_HOST}/{version}/{leadgen_id}?fields=id,created_time,form_id,ad_id,adgroup_id,field_data"
    request = Request(url, headers={"Authorization": f"Bearer {token}", "Accept": "application/json"})
    try:
        with opener(request, timeout=12) as response:
            status = getattr(response, "status", 200)
            raw = response.read(250000)
    except HTTPError as exc:
        # Ne jamais propager l'URL de la requête ni le jeton dans les journaux.
        raise MetaAPIError(exc.code, getattr(exc, "headers", {})) from None
    except (URLError, TimeoutError, OSError):
        raise RuntimeError("Meta Graph API temporairement inaccessible") from None
    if status < 200 or status >= 300:
        raise RuntimeError(f"Meta Graph API HTTP {status}")
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        raise RuntimeError("Réponse Meta Graph API illisible") from None
    if not isinstance(data, dict) or not isinstance(data.get("field_data"), list):
        raise RuntimeError("Données du lead absentes ou invalides")
    return data


def initialize(factory):
    with factory() as con:
        con.execute("""
            CREATE TABLE IF NOT EXISTS meta_lead_queue (
                leadgen_id TEXT PRIMARY KEY,
                page_id TEXT NOT NULL,
                form_id TEXT NOT NULL DEFAULT '',
                ad_id TEXT NOT NULL DEFAULT '',
                adgroup_id TEXT NOT NULL DEFAULT '',
                created_time TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'pending',
                attempts INTEGER NOT NULL DEFAULT 0,
                next_attempt REAL NOT NULL DEFAULT 0,
                last_error TEXT NOT NULL DEFAULT '',
                demande_id INTEGER,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
        """)
        con.execute("CREATE INDEX IF NOT EXISTS idx_meta_lead_queue_due ON meta_lead_queue(status,next_attempt)")


def enqueue_event(con, page_id: str, value: dict) -> bool:
    """Enregistre une notification leadgen, sans récupérer ni exposer de données personnelles."""
    lead_id = str(value.get("leadgen_id") or "").strip()
    configured_page = os.getenv("META_PAGE_ID", "").strip()
    if not lead_id or not page_id or not re.fullmatch(r"[A-Za-z0-9_-]{1,120}", lead_id):
        raise ValueError("Notification Lead Ads incomplète")
    if configured_page and page_id != configured_page:
        raise ValueError("La notification ne provient pas de la Page Meta configurée")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,120}", page_id):
        raise ValueError("Identifiant de Page Meta invalide")
    ts = _now()
    inserted = con.execute("""
        INSERT OR IGNORE INTO meta_lead_queue(
            leadgen_id,page_id,form_id,ad_id,adgroup_id,created_time,status,
            attempts,next_attempt,last_error,created_at,updated_at
        ) VALUES (?,?,?,?,?,?,'pending',0,0,'',?,?)
    """, (
        lead_id, page_id, str(value.get("form_id") or "")[:120],
        str(value.get("ad_id") or "")[:120], str(value.get("adgroup_id") or "")[:120],
        str(value.get("created_time") or "")[:40], ts, ts,
    )).rowcount
    return inserted == 1


def process_pending(factory, rate_limits, *, limit=10, fetcher=fetch_lead, clock=time.time):
    """Traite les leads en attente ; retry borné et aucun envoi sortant."""
    if os.getenv("META_LEADS_APPROVED", "0") != "1":
        return {"processed": 0, "pending": 0, "blocked": "META_LEADS_APPROVED n'est pas activé"}
    token = os.getenv("META_ACCESS_TOKEN", "").strip()
    page_id = os.getenv("META_PAGE_ID", "").strip()
    version = os.getenv("META_GRAPH_VERSION", "v27.0").strip()
    if not token or not page_id:
        return {"processed": 0, "pending": 0, "blocked": "Identifiants Meta manquants"}
    try:
        app_limit = int(os.getenv("SOCIAL_META_MAX_CALLS_PER_HOUR", "") or 0) or None
    except ValueError:
        app_limit = None

    with factory() as con:
        # Reprendre un claim abandonné après un redémarrage brutal du processus.
        stale = (datetime.now(timezone.utc) - timedelta(minutes=15)).isoformat(timespec="seconds")
        con.execute("UPDATE meta_lead_queue SET status='pending' WHERE status='processing' AND updated_at<?", (stale,))
        rows = [dict(row) for row in con.execute(
            "SELECT * FROM meta_lead_queue WHERE status='pending' AND next_attempt<=? ORDER BY created_at LIMIT ?",
            (float(clock()), max(1, min(int(limit), 50))),
        ).fetchall()]
        for row in rows:
            con.execute("UPDATE meta_lead_queue SET status='processing',updated_at=? WHERE leadgen_id=? AND status='pending'", (_now(), row["leadgen_id"]))

    processed = 0
    for row in rows:
        lead_id = row["leadgen_id"]
        if row["page_id"] != page_id:
            with factory() as con:
                con.execute("UPDATE meta_lead_queue SET status='rejected',last_error='Page non autorisée',updated_at=? WHERE leadgen_id=?", (_now(), lead_id))
            continue
        try:
            rate_limits.reserve_call("meta", page_id, app_limit=app_limit, now=clock())
            lead = fetcher(lead_id, token=token, version=version)
            rate_limits.record_response("meta", page_id, 200, now=clock())
            body = map_lead(lead)
            with factory() as con:
                existing = con.execute("SELECT id FROM demandes_clients WHERE source='campagne_formulaire' AND message_brut LIKE ?", (f"%{lead_id}%",)).fetchone()
                if existing:
                    demande_id = int(existing["id"])
                else:
                    body["message_brut"] = (body["message_brut"] + f" [Référence Meta {lead_id}]")[:4000]
                    result = autonome.capturer_demande_b2c(body, actor="webhook:meta-lead-ads", con=con)
                    demande_id = int(result["id"])
                con.execute("UPDATE meta_lead_queue SET status='done',demande_id=?,last_error='',updated_at=? WHERE leadgen_id=?", (demande_id, _now(), lead_id))
                con.execute(
                    "INSERT INTO audit_log(actor,action,entity,entity_id,detail,created) VALUES (?,?,?,?,?,?)",
                    ("webhook:meta-lead-ads", "lead_ads_importe", "demandes_clients", demande_id, f"Meta lead {lead_id} importé sans envoi sortant", _now()),
                )
            processed += 1
        except Exception as exc:
            if isinstance(exc, MetaAPIError):
                quota = rate_limits.record_response("meta", page_id, exc.status, exc.headers, error=str(exc), now=clock())
            else:
                quota = {}
            reason = str(exc)[:300] if isinstance(exc, (ValueError, RuntimeError)) else type(exc).__name__
            attempts = int(row["attempts"]) + 1
            retry_at = float(clock()) + min(6 * 3600, 60 * (2 ** min(attempts - 1, 8)))
            if quota.get("blocked_until"):
                retry_at = max(retry_at, datetime.fromisoformat(quota["blocked_until"]).timestamp())
            elif getattr(exc, "retry_at", None):
                retry_at = max(retry_at, float(exc.retry_at))
            with factory() as con:
                con.execute(
                    "UPDATE meta_lead_queue SET status=?,attempts=?,next_attempt=?,last_error=?,updated_at=? WHERE leadgen_id=?",
                    ("dead" if attempts >= 8 else "pending", attempts, retry_at, reason, _now(), lead_id),
                )
    with factory() as con:
        pending = int(con.execute("SELECT COUNT(*) FROM meta_lead_queue WHERE status='pending'").fetchone()[0])
    return {"processed": processed, "pending": pending, "blocked": ""}


def start_worker(factory, rate_limits, *, interval=30):
    """Worker daemon pour l'hébergement persistant. Idempotent dans un processus."""
    import threading
    if getattr(start_worker, "_thread", None) and start_worker._thread.is_alive():
        return False

    def loop():
        while True:
            try:
                process_pending(factory, rate_limits)
            except Exception:
                # Ne jamais écrire les tokens, payloads ou détails réseau dans les logs.
                pass
            threading.Event().wait(max(10, int(interval)))

    thread = threading.Thread(target=loop, name="Yallah-Meta-LeadAds", daemon=True)
    thread.start()
    start_worker._thread = thread
    return True
