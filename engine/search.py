"""Web search for official copies of rules. It only returns links: nothing is saved or used in a decision."""
import os
from urllib.parse import urlparse

import httpx

from . import extraction


def is_government(url: str) -> bool:
    host = urlparse(url).hostname or ""
    return host.endswith((".gov.in", ".nic.in")) or host in ("gov.in", "nic.in")


def find_rule(name: str) -> list:
    """Only the rule's name leaves the machine."""
    key = os.getenv("TAVILY_API_KEY")
    if not key:
        raise extraction.Unavailable("Rule search needs TAVILY_API_KEY in .env, then a restart.")
    try:
        response = httpx.post("https://api.tavily.com/search", headers={"Authorization": f"Bearer {key}"},
                              json={"query": f"{name} India official text pdf", "max_results": 15, "search_depth": "basic", "include_domains": ["gov.in", "nic.in"]}, timeout=30)
        response.raise_for_status()
        results = response.json()["results"]
    except (httpx.HTTPError, ValueError, KeyError) as exc:
        raise extraction.Unavailable(f"The search service did not answer: {type(exc).__name__}: {exc}") from exc
    found = [{"title": r.get("title") or r["url"], "url": r["url"], "government": is_government(r["url"])}
             for r in results if str(r.get("url", "")).startswith(("https://", "http://"))]
    return sorted(found, key=lambda r: (not r["government"], ".pdf" not in r["url"].lower()))  # government PDFs first
