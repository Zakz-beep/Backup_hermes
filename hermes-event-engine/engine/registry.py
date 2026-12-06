"""SQLite WAL rule registry, state persistence, audit log, and daily LLM budget ledger."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
import time
from typing import Any, Iterator

from engine.models import (
    DEFAULT_DAILY_LLM_CAP,
    MAX_ACTIVE_RULES,
    SKILLS_REPO_ROOT,
    validate_rule_spec,
)

DEFAULT_DB_PATH = Path(os.getenv("EVENT_ENGINE_DB_PATH", "__HOME__/.hermes/event_engine/events.db"))


def starter_rules(repo_root: Path = SKILLS_REPO_ROOT) -> list[dict[str, Any]]:
    """Sensible default rules seeded only on a brand-new empty registry."""
    candidates = [
        {
            "id": "default_hl_funding_extreme_btc",
            "kind": "stream_threshold",
            "source": "hyperliquid",
            "symbol": "BTC",
            "field": "funding_apr",
            "op": "abs_gt",
            "value": 35.0,
            "hysteresis_pct": 10.0,
            "hold_seconds": 30,
            "cooldown_seconds": 3600,
            "one_shot": False,
            "tier": 1,
            "family": "funding_extreme",
            "note": "BTC Hyperliquid funding APR extreme (>+35% or <-35%)",
        },
        {
            "id": "default_oil_hmm_regime_shift",
            "kind": "cli_probe",
            "script": "tools/oil_hmm_cli.py",
            "args": [
                "regime",
                "--instrument",
                "joint",
                "--interval",
                "1d",
                "--range",
                "2y",
                "--format",
                "compact",
            ],
            "interval_seconds": 1800,
            "market_hours_only": False,
            "extract_path": "current.regime_label",
            "trigger_mode": "on_change",
            "cooldown_seconds": 3600,
            "tier": 2,
            "family": "oil_regime",
            "symbol": "WTI_BRENT",
            "note": "Wake Hermes when joint WTI+Brent HMM regime shifts",
        },
    ]
    valid: list[dict[str, Any]] = []
    for item in candidates:
        try:
            valid.append(validate_rule_spec(item, repo_root=repo_root))
        except ValueError:
            continue
    return valid


class RuleRegistry:
    """Thread/process-safe SQLite WAL store for rules, runtime state, audit log, and LLM budget."""

    def __init__(
        self,
        db_path: Path = DEFAULT_DB_PATH,
        repo_root: Path = SKILLS_REPO_ROOT,
        daily_llm_cap: int = DEFAULT_DAILY_LLM_CAP,
        seed_defaults: bool = True,
    ) -> None:
        self.db_path = Path(db_path)
        self.repo_root = Path(repo_root)
        self.daily_llm_cap = daily_llm_cap
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db(seed_defaults=seed_defaults)

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA busy_timeout=5000;")
        try:
            yield conn
        finally:
            conn.close()

    def _init_db(self, *, seed_defaults: bool) -> None:
        with self._conn() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS rules (
                    id TEXT PRIMARY KEY,
                    kind TEXT NOT NULL,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    tier INTEGER NOT NULL DEFAULT 1,
                    spec_json TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS rule_state (
                    rule_id TEXT PRIMARY KEY,
                    last_value_json TEXT,
                    hold_since REAL,
                    last_fired_at REAL,
                    hit_count INTEGER NOT NULL DEFAULT 0,
                    armed INTEGER NOT NULL DEFAULT 1,
                    last_checked_at REAL,
                    last_error TEXT
                );
                CREATE TABLE IF NOT EXISTS events_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts REAL NOT NULL,
                    rule_id TEXT NOT NULL,
                    family TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    requested_tier INTEGER NOT NULL,
                    effective_tier INTEGER NOT NULL,
                    route TEXT NOT NULL,
                    status TEXT NOT NULL,
                    http_status INTEGER,
                    message TEXT NOT NULL,
                    payload_json TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS daily_budget (
                    date_utc TEXT PRIMARY KEY,
                    llm_wakes INTEGER NOT NULL DEFAULT 0,
                    downgraded_count INTEGER NOT NULL DEFAULT 0
                );
                """
            )
            if seed_defaults:
                count = conn.execute("SELECT COUNT(*) FROM rules").fetchone()[0]
                if count == 0:
                    now = time.time()
                    for spec in starter_rules(self.repo_root):
                        conn.execute(
                            "INSERT INTO rules (id, kind, enabled, tier, spec_json, created_at, updated_at) "
                            "VALUES (?, ?, ?, ?, ?, ?, ?)",
                            (
                                spec["id"],
                                spec["kind"],
                                1 if spec["enabled"] else 0,
                                spec["tier"],
                                json.dumps(spec, separators=(",", ":")),
                                now,
                                now,
                            ),
                        )
        try:
            os.chmod(self.db_path, 0o600)
        except OSError:
            pass

    def add_rule(self, spec: dict[str, Any], *, overwrite: bool = False) -> dict[str, Any]:
        norm = validate_rule_spec(spec, repo_root=self.repo_root)
        now = time.time()
        with self._conn() as conn:
            existing = conn.execute("SELECT id FROM rules WHERE id = ?", (norm["id"],)).fetchone()
            if existing and not overwrite:
                raise ValueError(f"Rule '{norm['id']}' already exists")
            if not existing:
                active_count = conn.execute("SELECT COUNT(*) FROM rules WHERE enabled = 1").fetchone()[0]
                if norm["enabled"] and active_count >= MAX_ACTIVE_RULES:
                    raise ValueError(f"Active rules cap reached ({MAX_ACTIVE_RULES})")
            conn.execute(
                """
                INSERT INTO rules (id, kind, enabled, tier, spec_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    kind = excluded.kind,
                    enabled = excluded.enabled,
                    tier = excluded.tier,
                    spec_json = excluded.spec_json,
                    updated_at = excluded.updated_at
                """,
                (
                    norm["id"],
                    norm["kind"],
                    1 if norm["enabled"] else 0,
                    norm["tier"],
                    json.dumps(norm, separators=(",", ":")),
                    now,
                    now,
                ),
            )
        return norm

    def update_rule(self, rule_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(patch, dict):
            raise ValueError("patch must be a JSON object")
        existing = self.get_rule(rule_id)
        if not existing:
            raise KeyError(f"Rule '{rule_id}' not found")
        merged = {**existing, **patch, "id": rule_id}
        return self.add_rule(merged, overwrite=True)

    def set_enabled(self, rule_id: str, enabled: bool) -> dict[str, Any]:
        return self.update_rule(rule_id, {"enabled": enabled})

    def delete_rule(self, rule_id: str) -> bool:
        with self._conn() as conn:
            cur = conn.execute("DELETE FROM rules WHERE id = ?", (rule_id,))
            conn.execute("DELETE FROM rule_state WHERE rule_id = ?", (rule_id,))
            return cur.rowcount > 0

    def get_rule(self, rule_id: str) -> dict[str, Any] | None:
        with self._conn() as conn:
            row = conn.execute("SELECT spec_json FROM rules WHERE id = ?", (rule_id,)).fetchone()
            if not row:
                return None
            return json.loads(row["spec_json"])

    def list_rules(self, *, status: str = "all") -> list[dict[str, Any]]:
        where = ""
        if status == "active":
            where = "WHERE r.enabled = 1"
        elif status == "paused":
            where = "WHERE r.enabled = 0"
        with self._conn() as conn:
            rows = conn.execute(
                f"""
                SELECT r.spec_json, r.created_at, r.updated_at,
                       s.last_value_json, s.last_fired_at, s.hit_count, s.armed, s.last_checked_at, s.last_error
                FROM rules r
                LEFT JOIN rule_state s ON s.rule_id = r.id
                {where}
                ORDER BY r.created_at ASC
                """
            ).fetchall()
        out: list[dict[str, Any]] = []
        for row in rows:
            spec = json.loads(row["spec_json"])
            spec["_state"] = {
                "last_value": json.loads(row["last_value_json"]) if row["last_value_json"] else None,
                "last_fired_at": row["last_fired_at"],
                "hit_count": row["hit_count"] or 0,
                "armed": True if row["armed"] is None else bool(row["armed"]),
                "last_checked_at": row["last_checked_at"],
                "last_error": row["last_error"],
            }
            out.append(spec)
        return out

    def get_state(self, rule_id: str) -> dict[str, Any]:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM rule_state WHERE rule_id = ?", (rule_id,)).fetchone()
        if not row:
            return {
                "last_value": None,
                "hold_since": None,
                "last_fired_at": None,
                "hit_count": 0,
                "armed": True,
                "last_checked_at": None,
                "last_error": None,
            }
        return {
            "last_value": json.loads(row["last_value_json"]) if row["last_value_json"] else None,
            "hold_since": row["hold_since"],
            "last_fired_at": row["last_fired_at"],
            "hit_count": row["hit_count"] or 0,
            "armed": bool(row["armed"]),
            "last_checked_at": row["last_checked_at"],
            "last_error": row["last_error"],
        }

    def save_state(self, rule_id: str, state: dict[str, Any]) -> None:
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO rule_state (rule_id, last_value_json, hold_since, last_fired_at, hit_count, armed, last_checked_at, last_error)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(rule_id) DO UPDATE SET
                    last_value_json = excluded.last_value_json,
                    hold_since = excluded.hold_since,
                    last_fired_at = excluded.last_fired_at,
                    hit_count = excluded.hit_count,
                    armed = excluded.armed,
                    last_checked_at = excluded.last_checked_at,
                    last_error = excluded.last_error
                """,
                (
                    rule_id,
                    json.dumps(state.get("last_value"), default=str),
                    state.get("hold_since"),
                    state.get("last_fired_at"),
                    int(state.get("hit_count", 0)),
                    1 if state.get("armed", True) else 0,
                    state.get("last_checked_at"),
                    state.get("last_error"),
                ),
            )

    def today_utc(self) -> str:
        return datetime.now(timezone.utc).strftime("%Y-%m-%d")

    def get_budget_status(self) -> dict[str, Any]:
        today = self.today_utc()
        with self._conn() as conn:
            row = conn.execute("SELECT llm_wakes, downgraded_count FROM daily_budget WHERE date_utc = ?", (today,)).fetchone()
        wakes = int(row["llm_wakes"]) if row else 0
        downgraded = int(row["downgraded_count"]) if row else 0
        return {
            "date_utc": today,
            "llm_wakes": wakes,
            "daily_cap": self.daily_llm_cap,
            "remaining": max(0, self.daily_llm_cap - wakes),
            "downgraded_count": downgraded,
        }

    def consume_llm_budget(self) -> tuple[bool, dict[str, Any]]:
        """Atomically check & increment today's LLM wake count. Returns (allowed, budget_info)."""
        today = self.today_utc()
        with self._conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                "INSERT OR IGNORE INTO daily_budget (date_utc, llm_wakes, downgraded_count) VALUES (?, 0, 0)",
                (today,),
            )
            row = conn.execute(
                "SELECT llm_wakes, downgraded_count FROM daily_budget WHERE date_utc = ?",
                (today,),
            ).fetchone()
            wakes = int(row["llm_wakes"])
            if wakes < self.daily_llm_cap:
                conn.execute(
                    "UPDATE daily_budget SET llm_wakes = llm_wakes + 1 WHERE date_utc = ?",
                    (today,),
                )
                conn.execute("COMMIT")
                allowed = True
            else:
                conn.execute(
                    "UPDATE daily_budget SET downgraded_count = downgraded_count + 1 WHERE date_utc = ?",
                    (today,),
                )
                conn.execute("COMMIT")
                allowed = False
        return allowed, self.get_budget_status()

    def record_event_log(
        self,
        *,
        ts: float,
        rule_id: str,
        family: str,
        symbol: str,
        requested_tier: int,
        effective_tier: int,
        route: str,
        status: str,
        http_status: int | None,
        message: str,
        payload: dict[str, Any],
    ) -> None:
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO events_log (ts, rule_id, family, symbol, requested_tier, effective_tier, route, status, http_status, message, payload_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ts,
                    rule_id,
                    family,
                    symbol,
                    requested_tier,
                    effective_tier,
                    route,
                    status,
                    http_status,
                    message[:1500],
                    json.dumps(payload, separators=(",", ":"), default=str)[:4000],
                ),
            )

    def recent_events(self, limit: int = 10) -> list[dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT id, ts, rule_id, family, symbol, requested_tier, effective_tier, route, status, http_status, message "
                "FROM events_log ORDER BY id DESC LIMIT ?",
                (max(1, min(100, limit)),),
            ).fetchall()
        return [dict(r) for r in rows]

    def export_rules_json(self) -> list[dict[str, Any]]:
        rules = []
        for r in self.list_rules(status="all"):
            r.pop("_state", None)
            rules.append(r)
        return rules

    def import_rules_json(self, rules: list[dict[str, Any]], *, overwrite: bool = False) -> int:
        imported = 0
        for spec in rules:
            if not isinstance(spec, dict):
                continue
            self.add_rule(spec, overwrite=overwrite)
            imported += 1
        return imported
