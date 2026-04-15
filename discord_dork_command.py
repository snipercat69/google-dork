#!/usr/bin/env python3
"""
Discord wrapper for Google Dorking Tool.
Uses OpenClaw sessions_spawn to run a sub-agent that calls Tavily MCP search.
No extra API key needed — uses the same Tavily MCP integration as the main agent.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import urllib.request
import urllib.error
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import dork_tool

DISCORD_LIMIT = 1900


def _get_tavily_key() -> str | None:
    try:
        cfg = json.load(open(Path.home() / ".openclaw" / "openclaw.json"))
        return cfg.get("plugins", {}).get("entries", {}).get("tavily", {}).get(
            "config", {}
        ).get("webSearch", {}).get("apiKey")
    except Exception:
        return None


def search_tavily_rest(query: str, max_results: int = 10) -> list[dict[str, Any]]:
    """Direct Tavily REST API — works for standard tvly-... keys."""
    key = _get_tavily_key()
    if not key:
        return []
    body = json.dumps({"query": query, "max_results": max_results}).encode()
    req = urllib.request.Request(
        "https://api.tavily.com/search",
        data=body,
        headers={"Content-Type": "application/json", "api-key": key},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read())
            return [
                {"title": r.get("title", ""), "link": r.get("url", ""), "snippet": r.get("description", "")}
                for r in data.get("results", [])
            ]
    except Exception:
        return []


def search_via_openclaw_subagent(query: str, max_results: int = 8) -> list[dict[str, Any]]:
    """
    Spawn a one-shot sub-agent to call tavily_search via the OpenClaw MCP integration.
    Returns results as JSON, then parses them.
    """
    task_body = (
        f'Use the tavily_search tool to search for: "{query}" with max_results={max_results}. '
        'Return ONLY valid JSON in this exact format, nothing else:\n'
        '{"results": [{"title": "title", "url": "https://...", "description": "snippet text"}]}'
    )

    # Write a minimal task file so sessions_spawn can pick it up
    # Instead, use openclaw agent via a temp session
    cmd = [
        sys.executable, "-m",
        "openclaw", "agent",
        "--local",
        "-m", task_body,
        "--json",
        "--timeout", "30",
    ]

    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=35,
            env={**subprocess.os.environ, "OPENCLAW_LOG_LEVEL": "error"},
        )
        if result.returncode != 0:
            return []
        output = result.stdout.strip()
        # Try to extract JSON
        match = re.search(r'\{.*"results".*\}', output, re.DOTALL)
        if match:
            data = json.loads(match.group())
            return [
                {
                    "title": r.get("title", "").strip(),
                    "link": r.get("url", "").strip(),
                    "snippet": r.get("description", "").strip(),
                }
                for r in data.get("results", [])
            ]
        # Fallback: parse whole output
        try:
            data = json.loads(output)
            return [
                {
                    "title": r.get("title", "").strip(),
                    "link": r.get("url", "").strip(),
                    "snippet": r.get("description", "").strip(),
                }
                for r in data.get("results", [])
            ]
        except Exception:
            return []
    except Exception:
        return []


def run_from_message(message: str) -> str:
    parts = message.strip().split()
    if not parts or parts[0] not in ("!dork", "/dork"):
        raise ValueError("Message must start with !dork")

    args_list = parts[1:]

    if "--list" in args_list or "-l" in args_list:
        lines = ["**Available Dork Templates** (35 total):\n"]
        for name, tpl in dork_tool.DORK_TEMPLATES.items():
            lines.append(f"`{name:20s}` → `{tpl}`")
        return "\n".join(lines)

    domain = None
    template = None
    query_parts = []

    i = 0
    while i < len(args_list):
        arg = args_list[i]
        if arg in ("--domain", "-d") and i + 1 < len(args_list):
            domain = args_list[i + 1]
            i += 2
        elif arg in ("--template", "-t") and i + 1 < len(args_list):
            template = args_list[i + 1]
            i += 2
        elif arg in ("--json",):
            i += 1
        else:
            query_parts.append(arg)
            i += 1

    if not domain and not query_parts:
        return (
            "**Usage:** `!dork <query>` or `!dork --template <name> --domain <domain>`\n"
            "Use `!dork --list` to see all 35 templates."
        )

    if template and domain:
        query = dork_tool.build_query(
            dork_tool.DORK_TEMPLATES.get(template, template), domain
        )
    elif domain:
        q = " ".join(query_parts) if query_parts else f"site:{domain}"
        query = dork_tool.build_query(q.replace("{domain}", domain), domain)
    else:
        query = " ".join(query_parts)

    # Try OpenClaw sub-agent approach first (uses Tavily MCP)
    results = search_via_openclaw_subagent(query)

    # Fallback: direct Tavily REST (for tvly-... keys)
    if not results:
        results = search_tavily_rest(query)

    if not results:
        note = (
            f"\n\n⚠️ Could not reach Tavily. Manual search: `{query}`"
        )
        return dork_tool.format_discord([], query) + note

    return dork_tool.format_discord(results, query)


def main() -> int:
    if len(sys.argv) < 2:
        print("Usage: discord_dork_command.py '!dork pdf --domain example.com'")
        return 2
    raw = " ".join(sys.argv[1:])
    try:
        print(run_from_message(raw))
        return 0
    except Exception as e:
        print(f"Dork error: {e}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
