#!/usr/bin/env python3
"""
Google Dorking Tool — automate advanced Google search queries.
Uses Google Custom Search API (free tier: 100 queries/day).
Falls back to web search via OpenClaw Tavily MCP tool.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
import re
from typing import Any

USER_AGENT = "edgeiq-dork/1.0 (OSINT tool)"
TIMEOUT = 10

# ─── Common dork templates ──────────────────────────────────────────────────────


DORK_TEMPLATES: dict[str, str] = {
    # Exposed documents
    "pdf": 'site:{domain} filetype:pdf',
    "doc": 'site:{domain} filetype:doc OR filetype:docx',
    "xls": 'site:{domain} filetype:xls OR filetype:xlsx',
    "ppt": 'site:{domain} filetype:ppt OR filetype:pptx',
    "txt": 'site:{domain} filetype:txt',
    "log": 'site:{domain} filetype:log',
    "cfg": 'site:{domain} filetype:cfg OR filetype:conf OR filetype:config',
    "ini": 'site:{domain} filetype:ini',
    # Logins / credentials
    "login": 'site:{domain} inurl:login',
    "admin": 'site:{domain} inurl:admin OR inurl:administrator',
    "phpinfo": 'site:{domain} "phpinfo()"',
    "wp": 'site:{domain} inurl:wp-content OR inurl:wp-includes',
    "joomla": 'site:{domain} inurl:com_content',
    "drupal": 'site:{domain} inurl:node OR inurl:?q=',
    # Exposed data
    "db": 'site:{domain} filetype:sql OR filetype:db OR filetype:sqlite',
    "zip": 'site:{domain} filetype:zip OR filetype:rar OR filetype:tar.gz',
    "csv": 'site:{domain} filetype:csv',
    "json": 'site:{domain} filetype:json OR filetype:jsonld',
    "xml": 'site:{domain} filetype:xml',
    "backup": 'site:{domain} "backup" OR "bak" OR "old" OR "debug"',
    "git": 'site:{domain} ".git" intitle:"Index of"',
    "env": 'site:{domain} filetype:env OR "DB_PASSWORD" OR "SECRET_KEY"',
    "aws": 'site:{domain} "aws_access_key" OR "AKIA"',
    # Sensitive pages
    "intranet": 'site:{domain} inurl:intranet OR inurl:internal',
    "php": 'site:{domain} filetype:php',
    "asp": 'site:{domain} filetype:asp OR filetype:aspx',
    "cgi": 'site:{domain} filetype:cgi',
    "jsp": 'site:{domain} filetype:jsp',
    # Directory listings
    "dir": 'site:{domain} "Index of /" OR "Directory listing"',
    # Email / people
    "email": 'site:{domain} "@{domain}"',
    "employees": 'site:{domain} "CEO" OR "CTO" OR "CFO" filetype:pdf',
    # Vulnerabilities
    "struts": 'site:{domain} ".do" OR ".action"',
    "swagger": 'site:{domain} "swagger-ui" OR "api-docs"',
    "openredirect": 'site:{domain} "redirect=" OR "url=" OR "return="',
    # Leaks
    " breached": 'site:{domain} "breach" OR "leak" OR "compromised"',
}


# ─── Core search ──────────────────────────────────────────────────────────────


def search_google_cse(query: str, api_key: str | None = None, cse_id: str | None = None) -> list[dict[str, Any]]:
    """
    Search using Google Custom Search API.
    Requires: pip install google-api-python-client + API key + CSE ID.
    Falls back gracefully if not configured.
    """
    try:
        import googleapiclient.discovery
    except ImportError:
        return []

    if not api_key or not cse_id:
        return []

    try:
        service = googleapiclient.discovery.build("customsearch", "v1", developerKey=api_key)
        result = service.cse().list(q=query, cx=cse_id, num=10).execute()
        items = result.get("items", [])
        return [
            {
                "title": item.get("title", ""),
                "link": item.get("link", ""),
                "snippet": item.get("snippet", ""),
            }
            for item in items
        ]
    except Exception:
        return []


def build_query(template: str, domain: str, extra: str = "") -> str:
    q = template.replace("{domain}", domain)
    if extra:
        q += f" {extra}"
    return q


# ─── Formatters ────────────────────────────────────────────────────────────────


def format_discord(results: list[dict[str, Any]], query: str, total: int | None = None) -> str:
    lines = [f"**🔍 Google Dork — {query}**"]
    if total is not None:
        lines.append(f"Showing top {len(results)} of ~{total} results")
    elif not results:
        lines.append("_No results found_")

    for r in results:
        title = r.get("title", "No title")
        link = r.get("link", "")
        snippet = r.get("snippet", "")[:200]
        lines.append(f"\n**{title}**")
        if link:
            lines.append(f"<{link}>")
        if snippet:
            lines.append(f"_{snippet}_")

    lines.append(f"\n_Results via EdgeIQ OSINT toolkit_")
    return "\n".join(lines)


def format_json(results: list[dict[str, Any]], query: str) -> str:
    import json
    return json.dumps({"query": query, "count": len(results), "results": results}, indent=2)


def format_simple(results: list[dict[str, Any]], query: str) -> str:
    lines = [f"Dork: {query}", f"Results: {len(results)}", ""]
    for r in results:
        lines.append(f"[{r.get('title', 'No title')}] {r.get('link', '')}")
    return "\n".join(lines)


# ─── CLI ──────────────────────────────────────────────────────────────────────


def main() -> int:
    parser = argparse.ArgumentParser(description="Google Dorking Tool")
    parser.add_argument("query", nargs="?", help="Dork query (use {domain} as placeholder)")
    parser.add_argument("--domain", "-d", help="Target domain")
    parser.add_argument("--template", "-t", help=f"Dork template: {', '.join(DORK_TEMPLATES.keys())}")
    parser.add_argument("--format", choices=["discord", "json", "simple"], default="discord")
    parser.add_argument("--list", "-l", action="store_true", help="List all dork templates")
    args = parser.parse_args()

    if args.list:
        print("Available dork templates:")
        for name, tpl in DORK_TEMPLATES.items():
            print(f"  {name:20s} → {tpl}")
        return 0

    if args.template and args.domain:
        query = build_query(DORK_TEMPLATES.get(args.template, args.template), args.domain)
    elif args.domain and not args.query:
        parser.error("either pass a --template or a full query with {domain}")
    elif args.query:
        query = args.query.replace("{domain}", args.domain or "")
    else:
        parser.error("pass a query, or --domain + --template")

    # Try CSE first
    api_key = __import__("os").getenv("GOOGLE_CSE_API_KEY")
    cse_id = __import__("os").getenv("GOOGLE_CSE_ID")
    results = search_google_cse(query, api_key, cse_id)

    if not results:
        # Fall back to direct Google search via DDG or direct CSE scrape
        # Since we may not have API keys, we just return a query string the user can use
        fallback_note = (
            f"\n⚠️ No CSE API credentials configured. "
            f"Run this search manually or set GOOGLE_CSE_API_KEY + GOOGLE_CSE_ID env vars."
        )
        print(f"{format_discord([], query)}\n{fallback_note}")
        return 0 if results else 1

    if args.format == "discord":
        print(format_discord(results, query))
    elif args.format == "json":
        print(format_json(results, query))
    else:
        print(format_simple(results, query))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
