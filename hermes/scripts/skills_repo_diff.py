#!/usr/bin/env python3
"""Read-only git diff, new-tool discovery, and health auditor for ~/skills_bot_ai."""

from __future__ import annotations

import argparse
import ast
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

DEFAULT_REPO = Path("__HOME__/skills_bot_ai")
HERMES_MEMORY = Path("__HOME__/.hermes/memories/MEMORY.md")
PLAYBOOK_SKILL = Path("__HOME__/.hermes/skills/quant/quant-research-playbook/SKILL.md")


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        timeout=30,
    )


def _git_ok(repo: Path, *args: str) -> str:
    res = _git(repo, *args)
    if res.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {res.stderr.strip()}")
    return res.stdout.strip()


def _commit_info(repo: Path, ref: str) -> dict[str, str]:
    out = _git_ok(repo, "log", "-1", "--format=%h%x09%s", ref)
    sha, _, subj = out.partition("\t")
    return {"sha": sha, "subject": subj}


def _classify_changes(diff_lines: list[str]) -> dict[str, Any]:
    buckets: dict[str, list[str]] = {
        "new_tools": [],
        "modified_tools": [],
        "new_mcp_servers": [],
        "modified_mcp_servers": [],
        "new_skills": [],
        "modified_skills": [],
        "new_context_docs": [],
        "modified_context_docs": [],
        "dependency_files_changed": [],
        "test_files_changed": [],
    }
    for line in diff_lines:
        if not line.strip():
            continue
        parts = line.split("\t")
        status = parts[0][0]
        path = parts[-1]
        is_add = status == "A"

        if path.endswith("mcp.py") or "/mcp" in path:
            buckets["new_mcp_servers" if is_add else "modified_mcp_servers"].append(path)
        elif (path.startswith("tools/") and path.endswith(".py")) or (
            "/" not in path and path.endswith("cli.py")
        ):
            buckets["new_tools" if is_add else "modified_tools"].append(path)
        elif path.startswith("skills/") and path.endswith("/SKILL.md"):
            skill_name = path.split("/")[1]
            buckets["new_skills" if is_add else "modified_skills"].append(skill_name)
        elif (
            (path.startswith("context/") and path.endswith(".md"))
            or path == "AGENTS.md"
            or (path.startswith("research/") and path.endswith("/README.md"))
        ):
            buckets["new_context_docs" if is_add else "modified_context_docs"].append(path)
        elif path in ("pyproject.toml",) or re.match(r"requirements.*\.txt$", path):
            buckets["dependency_files_changed"].append(path)
        elif Path(path).name.startswith("test_") and path.endswith(".py"):
            buckets["test_files_changed"].append(path)

    for k in buckets:
        buckets[k] = sorted(set(buckets[k]))
    buckets["openviking_reingest_needed"] = bool(
        buckets["new_context_docs"] or buckets["modified_context_docs"]
    )
    return buckets


def _scan_windows_paths(repo: Path) -> list[dict[str, Any]]:
    hits: list[dict[str, Any]] = []
    pattern = re.compile(r"(d:\\Pribadi|powershell)", re.IGNORECASE)
    for sub in ("skills", "context"):
        root = repo / sub
        if not root.exists():
            continue
        for md in sorted(root.rglob("*.md")):
            try:
                text = md.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            matches = pattern.findall(text)
            if matches:
                hits.append(
                    {"file": str(md.relative_to(repo)), "count": len(matches)}
                )
    return hits


def _find_missing_imports(repo: Path) -> list[str]:
    stdlib = getattr(sys, "stdlib_module_names", set())
    local_modules = {p.stem for p in repo.glob("*.py")}
    tools_dir = repo / "tools"
    if tools_dir.exists():
        local_modules |= {p.stem for p in tools_dir.glob("*.py")}

    imported: set[str] = set()
    py_files = list(repo.glob("*.py")) + (
        list(tools_dir.glob("*.py")) if tools_dir.exists() else []
    )
    for py_file in py_files:
        try:
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        except (SyntaxError, OSError):
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported.add(alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                imported.add(node.module.split(".")[0])

    missing: list[str] = []
    for mod in sorted(imported):
        if not mod or mod in stdlib or mod in local_modules or mod.startswith("_"):
            continue
        if importlib.util.find_spec(mod) is None:
            missing.append(mod)
    return missing


def _find_unmapped_tools(repo: Path) -> list[str]:
    tools_dir = repo / "tools"
    if not tools_dir.exists():
        return []
    ref_text = ""
    for doc in (HERMES_MEMORY, PLAYBOOK_SKILL):
        if doc.exists():
            ref_text += "\n" + doc.read_text(encoding="utf-8", errors="ignore")

    unmapped: list[str] = []
    for py_file in sorted(tools_dir.glob("*.py")):
        if py_file.name.startswith("__"):
            continue
        if py_file.name not in ref_text:
            unmapped.append(f"tools/{py_file.name}")
    return unmapped


def build_report(repo: Path, *, do_fetch: bool, since_ref: str | None) -> dict[str, Any]:
    fetch_error = None
    if do_fetch:
        res = _git(repo, "fetch", "origin")
        if res.returncode != 0:
            fetch_error = res.stderr.strip() or "git fetch failed"

    head = _commit_info(repo, "HEAD")
    try:
        origin_main = _commit_info(repo, "origin/main")
        has_origin = True
    except RuntimeError:
        origin_main = {"sha": "", "subject": "origin/main unavailable"}
        has_origin = False

    if since_ref:
        diff_range = f"{since_ref}..HEAD"
        behind_lines = (
            _git_ok(repo, "log", "--oneline", diff_range).splitlines()
        )
    elif has_origin:
        diff_range = "HEAD..origin/main"
        behind_lines = (
            _git_ok(repo, "log", "--oneline", diff_range).splitlines()
        )
    else:
        diff_range = "HEAD..HEAD"
        behind_lines = []

    commits = []
    for ln in behind_lines[:15]:
        sha, _, subj = ln.partition(" ")
        commits.append({"sha": sha, "subject": subj})

    porcelain_res = _git(repo, "status", "--porcelain")
    if porcelain_res.returncode != 0:
        raise RuntimeError(f"git status failed: {porcelain_res.stderr.strip()}")
    porcelain = [ln for ln in porcelain_res.stdout.splitlines() if ln.strip()]
    modified = [ln[3:].strip() for ln in porcelain if not ln.startswith("??")]
    untracked = [ln[3:].strip() for ln in porcelain if ln.startswith("??")]
    dirty_paths = {ln[3:].strip().split(" -> ")[-1] for ln in porcelain}

    overlap_files: list[str] = []
    if has_origin and not since_ref:
        upstream_changed = set(_git_ok(repo, "diff", "--name-only", "HEAD..origin/main").splitlines())
        overlap_files = sorted(upstream_changed & dirty_paths)

    diff_lines = (
        _git_ok(repo, "diff", "--name-status", diff_range).splitlines()
        if diff_range != "HEAD..HEAD"
        else []
    )
    changes = _classify_changes(diff_lines)

    win_hits = _scan_windows_paths(repo)
    missing_imports = _find_missing_imports(repo)
    unmapped_tools = _find_unmapped_tools(repo)

    cli_count = len([p for p in (repo / "tools").glob("*.py") if not p.name.startswith("__")]) + len(
        list(repo.glob("*_cli.py"))
    )
    skill_count = len(list((repo / "skills").glob("*/SKILL.md"))) if (repo / "skills").exists() else 0
    ctx_count = len(list((repo / "context").glob("*.md"))) if (repo / "context").exists() else 0

    report: dict[str, Any] = {
        "repo": str(repo),
        "diff_range": diff_range,
        "head": head,
        "origin_main": origin_main,
        "commits_in_range": len(behind_lines),
        "commits": commits,
        "safe_ff_pull": (len(overlap_files) == 0) if (has_origin and not since_ref) else None,
        "overlap_files": overlap_files,
        "dirty": {"modified_count": len(modified), "untracked_count": len(untracked), "modified": modified[:20], "untracked": untracked[:20]},
        "changes": changes,
        "inventory_audit": {
            "cli_tools_count": cli_count,
            "skills_count": skill_count,
            "context_docs_count": ctx_count,
            "windows_path_hits_count": sum(h["count"] for h in win_hits),
            "windows_path_hits": win_hits,
            "missing_venv_imports": missing_imports,
            "unmapped_tools": unmapped_tools,
        },
    }
    if fetch_error:
        report["fetch_error"] = fetch_error
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Audit ~/skills_bot_ai updates, new tools, and dependencies.")
    parser.add_argument("--repo", default=str(DEFAULT_REPO), help="Path to skills_bot_ai repo")
    parser.add_argument("--fetch", action="store_true", help="Run git fetch origin before diffing")
    parser.add_argument("--since", default=None, help="Compare <REF>..HEAD instead of HEAD..origin/main")
    parser.add_argument("--format", choices=["compact", "json"], default="compact", help="Output format")
    args = parser.parse_args()

    repo = Path(args.repo).expanduser().resolve()
    if not (repo / ".git").exists():
        print(json.dumps({"error": f"Not a git repository: {repo}"}))
        return 1

    try:
        report = build_report(repo, do_fetch=args.fetch, since_ref=args.since)
    except Exception as exc:
        print(json.dumps({"error": str(exc)}))
        return 1

    if args.format == "compact":
        print(json.dumps(report, separators=(",", ":")))
    else:
        print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
