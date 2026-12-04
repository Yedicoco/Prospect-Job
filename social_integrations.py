"""Gestion locale des quotas et du backoff pour les API sociales officielles.

Ce module ne collecte aucune donnée sociale par scraping et ne stocke aucun token.
Les jetons doivent rester dans les variables secrètes de l'hébergeur / gestionnaire
de secrets. Les quotas officiels varient selon l'application, le compte et les
permissions : ils sont lus dans les en-têtes quand le fournisseur les expose.
Les plafonds configurés ici sont des garde-fous internes, jamais un moyen de
dépasser une limite fournisseur.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Callable, Mapping


PROVIDER_GROUP = {
    "facebook": "meta",
    "instagram": "meta",
    "meta": "meta",
    "tiktok": "tiktok",
    "linkedin": "linkedin",
}
DEFAULT_SYNC_INTERVAL_SECONDS = {
    "meta": 15 * 60,
    "tiktok": 30 * 60,
    "linkedin": 60 * 60,
}


class SocialRateLimitError(RuntimeError):
    def __init__(self, provider: str, retry_at: float | None, reason: str):
        super().__init__(reason)
        self.provider = provider
        self.retry_at = retry_at
        self.reason = reason


def _now_epoch(now: float | None = None) -> float:
    return float(time.time() if now is None else now)


def _iso(epoch: float | None) -> str:
    if epoch is None:
        return ""
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat(timespec="seconds")


def _account_key(provider: str, account_id: str) -> str:
    # Ne conserve pas l'identifiant brut du compte dans la table de quotas.
    raw = f"{provider}:{account_id}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _header(headers: Mapping[str, Any], name: str) -> str:
    wanted = name.casefold()
    for key, value in headers.items():
        if str(key).casefold() == wanted:
            return str(value).strip()
    return ""


def _retry_after(headers: Mapping[str, Any], now: float) -> float | None:
    raw = _header(headers, "Retry-After")
    if not raw:
        return None
    try:
        return now + max(0.0, float(raw))
    except ValueError:
        try:
            return max(now, parsedate_to_datetime(raw).timestamp())
        except (TypeError, ValueError, OverflowError):
            return None


def _meta_usage(headers: Mapping[str, Any]) -> float | None:
    # Meta expose des pourcentages d'utilisation dans des en-têtes JSON.
    for name in ("X-App-Usage", "X-Page-Usage", "X-Business-Use-Case-Usage"):
        raw = _header(headers, name)
        if not raw:
            continue
        try:
            data = json.loads(raw)
        except (TypeError, ValueError):
            continue
        values: list[float] = []
        def walk(obj):
            if isinstance(obj, dict):
                for key, value in obj.items():
                    if key in ("call_count", "total_cputime", "total_time") and isinstance(value, (int, float)):
                        values.append(float(value))
                    else:
                        walk(value)
            elif isinstance(obj, list):
                for value in obj:
                    walk(value)
        walk(data)
        if values:
            return max(values)
    return None


class SocialRateLimitManager:
    """Compteur persistant, coupe-circuit 429 et temporisation adaptative.

    factory doit fournir une connexion SQLite compatible avec row_factory.
    Le compte est représenté en base par un hash, jamais par son identifiant brut.
    """

    def __init__(self, factory: Callable, *, clock: Callable[[], float] = time.time):
        self.factory = factory
        self.clock = clock
        self.initialize()

    def initialize(self) -> None:
        with self.factory() as con:
            con.execute("""
                CREATE TABLE IF NOT EXISTS social_api_quota (
                    provider TEXT NOT NULL,
                    account_key TEXT NOT NULL,
                    window_start REAL NOT NULL DEFAULT 0,
                    calls INTEGER NOT NULL DEFAULT 0,
                    provider_remaining INTEGER,
                    provider_reset_at REAL,
                    blocked_until REAL,
                    consecutive_errors INTEGER NOT NULL DEFAULT 0,
                    last_status INTEGER,
                    last_error TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY(provider, account_key)
                )
            """)
            con.execute("""
                CREATE TABLE IF NOT EXISTS social_sync_queue (
                    id INTEGER PRIMARY KEY,
                    provider TEXT NOT NULL,
                    account_key TEXT NOT NULL,
                    event_key TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    state TEXT NOT NULL DEFAULT 'pending',
                    attempts INTEGER NOT NULL DEFAULT 0,
                    next_attempt REAL NOT NULL DEFAULT 0,
                    last_error TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(provider, account_key, event_key)
                )
            """)
            con.execute("CREATE INDEX IF NOT EXISTS idx_social_sync_due ON social_sync_queue(state, next_attempt)")

    def reserve_call(
        self,
        provider: str,
        account_id: str,
        *,
        app_limit: int | None = None,
        window_seconds: int = 3600,
        now: float | None = None,
    ) -> dict[str, Any]:
        group = PROVIDER_GROUP.get(provider)
        if not group:
            raise ValueError("Fournisseur social non pris en charge")
        if not account_id:
            raise ValueError("Identifiant de compte requis")
        if window_seconds < 1 or (app_limit is not None and app_limit < 1):
            raise ValueError("Paramètres de quota invalides")
        current = _now_epoch(self.clock() if now is None else now)
        key = _account_key(group, account_id)
        start = current - (current % window_seconds)
        with self.factory() as con:
            con.execute("BEGIN IMMEDIATE")
            row = con.execute(
                "SELECT * FROM social_api_quota WHERE provider=? AND account_key=?",
                (group, key),
            ).fetchone()
            if row:
                blocked_until = row["blocked_until"]
                reset_at = row["provider_reset_at"]
                if blocked_until and current < float(blocked_until):
                    raise SocialRateLimitError(group, float(blocked_until), "Temporisation fournisseur active")
                if reset_at and current < float(reset_at) and row["provider_remaining"] is not None and int(row["provider_remaining"]) <= 0:
                    raise SocialRateLimitError(group, float(reset_at), "Quota fournisseur épuisé")
                calls = int(row["calls"]) if float(row["window_start"]) == start else 0
                if app_limit is not None and calls >= app_limit:
                    retry_at = start + window_seconds
                    raise SocialRateLimitError(group, retry_at, "Plafond interne configuré atteint")
                remaining = row["provider_remaining"] if reset_at and current < float(reset_at) else None
                if remaining is not None and int(remaining) <= 0:
                    raise SocialRateLimitError(group, float(reset_at), "Quota fournisseur épuisé")
                con.execute(
                    "UPDATE social_api_quota SET window_start=?, calls=?, updated_at=? WHERE provider=? AND account_key=?",
                    (start, calls + 1, _iso(current), group, key),
                )
            else:
                if app_limit is not None and app_limit < 1:
                    raise SocialRateLimitError(group, start + window_seconds, "Plafond interne atteint")
                con.execute(
                    "INSERT INTO social_api_quota(provider,account_key,window_start,calls,updated_at) VALUES (?,?,?,?,?)",
                    (group, key, start, 1, _iso(current)),
                )
        return {"provider": group, "calls_reserved": True, "window_start": _iso(start)}

    def record_response(
        self,
        provider: str,
        account_id: str,
        status: int,
        headers: Mapping[str, Any] | None = None,
        *,
        error: str = "",
        now: float | None = None,
    ) -> dict[str, Any]:
        group = PROVIDER_GROUP.get(provider)
        if not group:
            raise ValueError("Fournisseur social non pris en charge")
        current = _now_epoch(self.clock() if now is None else now)
        key = _account_key(group, account_id)
        headers = headers or {}
        retry_at = _retry_after(headers, current)
        remaining_raw = _header(headers, "X-RateLimit-Remaining") or _header(headers, "RateLimit-Remaining")
        reset_raw = _header(headers, "X-RateLimit-Reset") or _header(headers, "RateLimit-Reset")
        remaining = None
        reset_at = None
        try:
            remaining = max(0, int(remaining_raw)) if remaining_raw else None
        except ValueError:
            pass
        try:
            if reset_raw:
                value = float(reset_raw)
                reset_at = value if value > current else current + max(0, value)
        except ValueError:
            pass

        usage = _meta_usage(headers) if group == "meta" else None
        if status == 429:
            retry_at = retry_at or reset_at or (current + 60)
        elif status >= 500:
            with self.factory() as con:
                row = con.execute(
                    "SELECT consecutive_errors FROM social_api_quota WHERE provider=? AND account_key=?",
                    (group, key),
                ).fetchone()
                failures = int(row[0]) + 1 if row else 1
            retry_at = current + min(3600, 30 * (2 ** min(failures - 1, 7)))
        elif status in (401, 403):
            retry_at = current + 3600

        # Meta fournit une utilisation relative, pas toujours un quota restant exact.
        if usage is not None and usage >= 95:
            retry_at = max(retry_at or current, current + 15 * 60)

        ok = 200 <= int(status) < 300
        with self.factory() as con:
            existing = con.execute(
                "SELECT blocked_until FROM social_api_quota WHERE provider=? AND account_key=?",
                (group, key),
            ).fetchone()
            active_block = float(existing["blocked_until"]) if existing and existing["blocked_until"] else None
            if ok and not (usage is not None and usage >= 95) and active_block and current < active_block:
                retry_at = active_block
            con.execute("""
                INSERT INTO social_api_quota(
                    provider,account_key,window_start,calls,provider_remaining,provider_reset_at,
                    blocked_until,consecutive_errors,last_status,last_error,updated_at
                ) VALUES (?,?,0,0,?,?,?,?,?,?,?)
                ON CONFLICT(provider,account_key) DO UPDATE SET
                    provider_remaining=COALESCE(excluded.provider_remaining,social_api_quota.provider_remaining),
                    provider_reset_at=COALESCE(excluded.provider_reset_at,social_api_quota.provider_reset_at),
                    blocked_until=excluded.blocked_until,
                    consecutive_errors=excluded.consecutive_errors,
                    last_status=excluded.last_status,
                    last_error=excluded.last_error,
                    updated_at=excluded.updated_at
            """, (
                group, key, remaining, reset_at,
                retry_at if (not ok or (usage is not None and usage >= 95) or (active_block and current < active_block)) else None,
                0 if ok else 1,
                int(status), str(error)[:500], _iso(current),
            ))
        return {
            "provider": group,
            "status": int(status),
            "blocked_until": _iso(retry_at) if retry_at and (not ok or (usage is not None and usage >= 95) or (active_block and current < active_block)) else "",
            "provider_remaining": remaining,
            "meta_usage_pct": usage,
            "ok": ok,
        }

    def enqueue(self, provider: str, account_id: str, event_key: str, payload: Mapping[str, Any], *, now: float | None = None) -> bool:
        group = PROVIDER_GROUP.get(provider)
        if not group:
            raise ValueError("Fournisseur social non pris en charge")
        if not account_id or not event_key:
            raise ValueError("Compte et identifiant d'événement requis")
        current = _now_epoch(self.clock() if now is None else now)
        key = _account_key(group, account_id)
        with self.factory() as con:
            cur = con.execute(
                "INSERT OR IGNORE INTO social_sync_queue(provider,account_key,event_key,payload,state,attempts,next_attempt,created_at,updated_at) "
                "VALUES (?,?,?,?,'pending',0,?,?,?)",
                (group, key, str(event_key)[:300], json.dumps(dict(payload), ensure_ascii=False), current, _iso(current), _iso(current)),
            )
            return cur.rowcount == 1

    def defer(self, provider: str, account_id: str, event_key: str, *, reason: str, retry_at: float, now: float | None = None) -> bool:
        group = PROVIDER_GROUP.get(provider)
        if not group:
            raise ValueError("Fournisseur social non pris en charge")
        current = _now_epoch(self.clock() if now is None else now)
        key = _account_key(group, account_id)
        with self.factory() as con:
            cur = con.execute(
                "UPDATE social_sync_queue SET state='pending', attempts=attempts+1, next_attempt=?, last_error=?, updated_at=? "
                "WHERE provider=? AND account_key=? AND event_key=? AND state!='done'",
                (max(current, float(retry_at)), str(reason)[:500], _iso(current), group, key, str(event_key)[:300]),
            )
            return cur.rowcount == 1

    def status(self, provider: str, account_id: str, *, now: float | None = None) -> dict[str, Any]:
        group = PROVIDER_GROUP.get(provider)
        if not group:
            raise ValueError("Fournisseur social non pris en charge")
        current = _now_epoch(self.clock() if now is None else now)
        key = _account_key(group, account_id)
        with self.factory() as con:
            row = con.execute(
                "SELECT * FROM social_api_quota WHERE provider=? AND account_key=?",
                (group, key),
            ).fetchone()
            queued = con.execute(
                "SELECT COUNT(*) FROM social_sync_queue WHERE provider=? AND account_key=? AND state='pending'",
                (group, key),
            ).fetchone()[0]
        if not row:
            return {"provider": group, "configured": True, "calls": 0, "queue_pending": queued, "blocked": False}
        blocked_until = float(row["blocked_until"]) if row["blocked_until"] else None
        reset_at = float(row["provider_reset_at"]) if row["provider_reset_at"] else None
        return {
            "provider": group,
            "configured": True,
            "calls": int(row["calls"]),
            "provider_remaining": row["provider_remaining"],
            "blocked": bool(blocked_until and current < blocked_until),
            "retry_at": _iso(blocked_until) if blocked_until and current < blocked_until else "",
            "provider_reset_at": _iso(reset_at),
            "last_status": row["last_status"],
            "last_error": row["last_error"],
            "queue_pending": queued,
        }


def integration_readiness(environ: Mapping[str, str] | None = None) -> dict[str, Any]:
    """État de configuration sans jamais renvoyer de secret ou de valeur de token."""
    env = environ or {}
    specs = {
        "facebook": ("META_ACCESS_TOKEN", "META_PAGE_ID", "META_APP_SECRET", "META_WEBHOOK_VERIFY_TOKEN", "META_LEADS_APPROVED"),
        "instagram": ("META_ACCESS_TOKEN", "META_PAGE_ID", "META_APP_SECRET", "META_WEBHOOK_VERIFY_TOKEN", "META_LEADS_APPROVED"),
        "tiktok": ("TIKTOK_ACCESS_TOKEN", "TIKTOK_ADVERTISER_ID", "TIKTOK_LEADS_APPROVED"),
        "linkedin": ("LINKEDIN_ACCESS_TOKEN", "LINKEDIN_AD_ACCOUNT_ID", "LINKEDIN_LEAD_SYNC_APPROVED"),
    }
    result = {}
    for provider, keys in specs.items():
        missing = [key for key in keys if not str(env.get(key, "")).strip()]
        approval_key = keys[-1]
        if str(env.get(approval_key, "")).strip() != "1":
            missing.append(approval_key + " (approval explicite = 1)")
        result[provider] = {
            "configured": not missing,
            "missing": missing,
            "status": "configured_unverified" if not missing else "awaiting_credentials_or_platform_approval",
        }
    return result
