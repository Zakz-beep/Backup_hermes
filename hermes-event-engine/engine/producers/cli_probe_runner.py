"""Bounded async runner for dynamic cli_probe rules over ~/skills_bot_ai CLIs."""

from __future__ import annotations

import asyncio
from datetime import datetime
import json
from pathlib import Path
import time
from typing import Any, Callable
from zoneinfo import ZoneInfo

from engine.bus import EventBus
from engine.models import MarketEvent, Priority, SKILLS_REPO_ROOT, validate_cli_script
from engine.registry import RuleRegistry

VENV_PYTHON = SKILLS_REPO_ROOT / ".venv" / "bin" / "python"
NY_TZ = ZoneInfo("America/New_York")


def is_us_rth(now_utc: datetime | None = None) -> bool:
    """Mon-Fri 09:25..16:05 America/New_York."""
    now_ny = (now_utc or datetime.now(NY_TZ)).astimezone(NY_TZ)
    if now_ny.weekday() >= 5:
        return False
    mins = now_ny.hour * 60 + now_ny.minute
    return (9 * 60 + 25) <= mins <= (16 * 60 + 5)


async def execute_cli_probe(
    script_rel: str,
    args: list[str],
    *,
    repo_root: Path = SKILLS_REPO_ROOT,
    python_bin: Path = VENV_PYTHON,
    timeout_seconds: float = 60.0,
) -> tuple[bool, Any, str | None]:
    """Safely execute an allowlisted Python CLI with shell=False and parse JSON stdout."""
    rel = validate_cli_script(script_rel, repo_root=repo_root)
    script_path = (repo_root / rel).resolve()
    cmd = [str(python_bin), str(script_path), *[str(a) for a in args]]

    proc = await asyncio.create_subprocess_exec(
        *cmd,
        cwd=str(repo_root),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout_b, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=timeout_seconds)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        return False, None, f"CLI probe timed out after {timeout_seconds}s"

    stdout_txt = stdout_b.decode("utf-8", errors="replace").strip()
    stderr_txt = stderr_b.decode("utf-8", errors="replace").strip()
    if proc.returncode != 0:
        err_msg = stderr_txt or stdout_txt or f"exit_code={proc.returncode}"
        return False, None, err_msg[:400]
    if not stdout_txt:
        return False, None, "CLI produced empty stdout"
    try:
        parsed = json.loads(stdout_txt)
        return True, parsed, None
    except json.JSONDecodeError:
        # Handle scripts that emit a JSON object on the final line
        for line in reversed(stdout_txt.splitlines()):
            line = line.strip()
            if line.startswith("{") or line.startswith("["):
                try:
                    return True, json.loads(line), None
                except json.JSONDecodeError:
                    continue
        return False, None, f"Non-JSON stdout: {stdout_txt[:200]}"


class CliProbeRunner:
    """Schedules due cli_probe rules with bounded concurrency."""

    def __init__(
        self,
        bus: EventBus,
        registry: RuleRegistry,
        rules_provider: Callable[[], list[dict[str, Any]]],
        *,
        repo_root: Path = SKILLS_REPO_ROOT,
        python_bin: Path = VENV_PYTHON,
        max_concurrency: int = 2,
    ) -> None:
        self.bus = bus
        self.registry = registry
        self.rules_provider = rules_provider
        self.repo_root = Path(repo_root)
        self.python_bin = Path(python_bin)
        self._sem = asyncio.Semaphore(max_concurrency)
        self._inflight: set[str] = set()
        self._last_attempt: dict[str, float] = {}
        self.probes_executed = 0
        self.probe_errors = 0
        self._stop = asyncio.Event()

    def stop(self) -> None:
        self._stop.set()

    async def run(self) -> None:
        while not self._stop.is_set():
            now = time.time()
            for rule in self.rules_provider():
                if not rule.get("enabled", True) or rule.get("kind") != "cli_probe":
                    continue
                rid = rule["id"]
                if rid in self._inflight:
                    continue
                if rule.get("market_hours_only") and not is_us_rth():
                    continue
                state = self.registry.get_state(rid)
                last_check = float(state.get("last_checked_at") or self._last_attempt.get(rid) or 0.0)
                if (now - last_check) < int(rule["interval_seconds"]):
                    continue
                self._inflight.add(rid)
                self._last_attempt[rid] = now
                asyncio.create_task(self._run_one(rule))
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=5.0)
            except asyncio.TimeoutError:
                pass

    async def _run_one(self, rule: dict[str, Any]) -> None:
        rid = rule["id"]
        try:
            async with self._sem:
                ok, parsed, err = await execute_cli_probe(
                    rule["script"],
                    rule.get("args", []),
                    repo_root=self.repo_root,
                    python_bin=self.python_bin,
                )
            self.probes_executed += 1
            if not ok:
                self.probe_errors += 1
            await self.bus.publish(
                MarketEvent(
                    source="cli_probe",
                    symbol=rule.get("symbol", rid),
                    data={"_rule_id": rid, "payload": parsed, "_error": err},
                    ts=time.time(),
                    priority=Priority.P1_HIGH,
                    family=rule.get("family", "cli_probe"),
                )
            )
        finally:
            self._inflight.discard(rid)
