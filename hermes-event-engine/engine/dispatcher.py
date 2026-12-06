"""HMAC-SHA256 V2 webhook dispatcher for Hermes Native Webhook Adapter."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
from pathlib import Path
import time
from typing import Any
import uuid

import httpx

from engine.models import DeliveryTier, SignalEvent
from engine.registry import RuleRegistry

HERMES_ENV_PATH = Path("__HOME__/.hermes/.env")

ROUTE_MAP = {
    DeliveryTier.TIER1_FAST: ("quant-fast-alert", "fast_alert"),
    DeliveryTier.TIER2_AGENT: ("quant-confluence", "confluence"),
    DeliveryTier.TIER3_SUBAGENT: ("quant-regime-shock", "regime_shock"),
}


def load_webhook_settings(env_path: Path = HERMES_ENV_PATH) -> tuple[str, str]:
    """Read (endpoint_base, webhook_secret) from env or ~/.hermes/.env without logging secrets."""
    vals: dict[str, str] = {}
    if env_path.exists():
        for raw_line in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, _, v = line.partition("=")
            vals[k.strip()] = v.strip().strip("\"'")

    host = os.getenv("WEBHOOK_HOST") or vals.get("WEBHOOK_HOST") or "127.0.0.1"
    port = os.getenv("WEBHOOK_PORT") or vals.get("WEBHOOK_PORT") or "8644"
    secret = os.getenv("WEBHOOK_SECRET") or vals.get("WEBHOOK_SECRET") or ""
    return f"http://{host}:{port}", secret


def sign_v2_headers(body_bytes: bytes, secret: str, *, timestamp: int | None = None, request_id: str | None = None) -> dict[str, str]:
    """Produce exact Hermes Generic V2 headers (gateway/platforms/webhook.py:935-945)."""
    ts = str(int(time.time()) if timestamp is None else int(timestamp))
    sig_input = ts.encode("utf-8") + b"." + body_bytes
    sig = hmac.new(secret.encode("utf-8"), sig_input, hashlib.sha256).hexdigest()
    return {
        "Content-Type": "application/json",
        "X-Webhook-Timestamp": ts,
        "X-Webhook-Signature-V2": sig,
        "X-Request-ID": request_id or uuid.uuid4().hex,
    }


class WebhookDispatcher:
    """Dispatches SignalEvents to Hermes webhook routes with daily LLM budget guardrails."""

    def __init__(
        self,
        registry: RuleRegistry,
        *,
        base_url: str | None = None,
        secret: str | None = None,
        env_path: Path = HERMES_ENV_PATH,
    ) -> None:
        self.registry = registry
        loaded_url, loaded_secret = load_webhook_settings(env_path)
        self.base_url = (base_url or loaded_url).rstrip("/")
        self.secret = secret if secret is not None else loaded_secret

    async def dispatch(self, signal: SignalEvent, *, dry_run: bool = False) -> dict[str, Any]:
        requested_tier = int(signal.tier)
        effective_tier = signal.tier
        message = signal.message

        if effective_tier >= DeliveryTier.TIER2_AGENT and not dry_run:
            allowed, budget = self.registry.consume_llm_budget()
            if not allowed:
                signal.downgraded_from_tier = requested_tier
                effective_tier = DeliveryTier.TIER1_FAST
                message = f"[budget-cap {budget['llm_wakes']}/{budget['daily_cap']}] {message}"

        route_name, event_type = ROUTE_MAP.get(effective_tier, ("quant-fast-alert", "fast_alert"))
        body_dict = {
            "event_type": event_type,
            "rule_id": signal.rule_id,
            "family": signal.family,
            "symbol": signal.symbol,
            "tier": int(effective_tier),
            "requested_tier": requested_tier,
            "message": message,
            "ts": signal.ts,
            **signal.payload,
        }
        body_bytes = json.dumps(body_dict, separators=(",", ":"), default=str).encode("utf-8")
        headers = sign_v2_headers(body_bytes, self.secret)
        url = f"{self.base_url}/webhooks/{route_name}"

        if dry_run:
            return {
                "status": "dry_run",
                "url": url,
                "route": route_name,
                "effective_tier": int(effective_tier),
                "headers_signed": bool(self.secret),
            }

        http_status: int | None = None
        status_label = "ok"
        if not self.secret:
            status_label = "missing_secret"
            self.registry.record_event_log(
                ts=signal.ts,
                rule_id=signal.rule_id,
                family=signal.family,
                symbol=signal.symbol,
                requested_tier=requested_tier,
                effective_tier=int(effective_tier),
                route=route_name,
                status=status_label,
                http_status=None,
                message=message,
                payload=body_dict,
            )
            return {"status": status_label, "route": route_name, "effective_tier": int(effective_tier)}

        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.post(url, content=body_bytes, headers=headers)
                http_status = resp.status_code
                if resp.status_code >= 400:
                    status_label = f"http_error_{resp.status_code}"
        except Exception as exc:
            status_label = f"error:{type(exc).__name__}"

        self.registry.record_event_log(
            ts=signal.ts,
            rule_id=signal.rule_id,
            family=signal.family,
            symbol=signal.symbol,
            requested_tier=requested_tier,
            effective_tier=int(effective_tier),
            route=route_name,
            status=status_label,
            http_status=http_status,
            message=message,
            payload=body_dict,
        )
        return {
            "status": status_label,
            "http_status": http_status,
            "route": route_name,
            "effective_tier": int(effective_tier),
        }
