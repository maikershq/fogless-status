#!/usr/bin/env python3
"""Probe Fogless's public surfaces and write the status.json this site publishes.

The workflow runs on GitHub's runners, every five minutes. It never authenticates: every check is a
request an ordinary visitor could make. The previous published status.json is read first so the last
24 hours survive the replace-not-commit deployment.
"""

from __future__ import annotations

import argparse
import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

USER_AGENT = "FoglessStatus/1.0 (+https://github.com/maikershq/fogless-status)"
INTERVAL_MINUTES = 5
HISTORY_HOURS = 24
HISTORY_BUCKET_MINUTES = 30
MAX_HISTORY = HISTORY_HOURS * 60 // INTERVAL_MINUTES
PROBE_TIMEOUT_SECONDS = 15
SITE = "https://fogless.xyz"
SITE_NAME = "fogless.xyz"


@dataclass(frozen=True)
class CheckSpec:
    id: str
    label: str
    url: str
    kind: str


CHECKS = (
    CheckSpec("website", "Website", f"{SITE}/", "page"),
    CheckSpec("api", "API health", f"{SITE}/api/health", "health"),
    CheckSpec("sync", "Sync dashboard", f"{SITE}/sync", "page"),
    CheckSpec("mcp", "MCP endpoint", f"{SITE}/mcp", "mcp"),
)

MCP_REQUEST = json.dumps(
    {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "fogless-status", "version": "1"},
        },
    }
).encode("utf-8")


def utc_stamp(when: datetime) -> str:
    return when.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def parse_stamp(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def clean_history(previous: object) -> list[dict]:
    """Keep only well-formed prior observations, de-duplicated by timestamp."""
    raw = previous.get("history") if isinstance(previous, dict) else None
    if not isinstance(raw, list):
        return []
    by_stamp: dict[str, dict] = {}
    for item in raw:
        if not isinstance(item, dict):
            continue
        stamp = parse_stamp(item.get("at"))
        results = item.get("results")
        if stamp is None or not isinstance(results, dict):
            continue
        clean = {
            spec.id: results[spec.id]
            for spec in CHECKS
            if isinstance(results.get(spec.id), bool)
        }
        if clean:
            by_stamp[utc_stamp(stamp)] = {"at": utc_stamp(stamp), "results": clean}
    return [by_stamp[key] for key in sorted(by_stamp)]


def build_status(now: datetime, checks: list[dict], previous: object = None) -> dict:
    """Add today's checks to the last 24 hours and retain at most MAX_HISTORY observations."""
    now = now.astimezone(timezone.utc)
    cutoff = now - timedelta(hours=HISTORY_HOURS)
    history = [
        entry
        for entry in clean_history(previous)
        if cutoff <= parse_stamp(entry["at"]) <= now  # type: ignore[operator]
    ]
    history = [entry for entry in history if entry["at"] != utc_stamp(now)]
    history.append(
        {
            "at": utc_stamp(now),
            "results": {spec.id: any(c.get("id") == spec.id and c.get("ok") is True for c in checks) for spec in CHECKS},
        }
    )
    history = history[-MAX_HISTORY:]
    return {
        "schemaVersion": 1,
        "generatedAt": utc_stamp(now),
        "intervalMinutes": INTERVAL_MINUTES,
        "historyHours": HISTORY_HOURS,
        "historyBucketMinutes": HISTORY_BUCKET_MINUTES,
        "checks": checks,
        "history": history,
    }


def validate_response(kind: str, raw: bytes) -> str | None:
    """The content each shallow public check requires beyond a successful HTTP status."""
    if kind == "page":
        return None
    try:
        data = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        return "Invalid JSON response"
    if kind == "health":
        if not isinstance(data, dict) or data.get("ok") is not True:
            return "Health endpoint did not report ok"
        return None
    if kind == "mcp":
        if not isinstance(data, dict) or not isinstance(data.get("result"), dict):
            return "MCP endpoint returned no initialize result"
        return None
    return "Unknown check type"


def validate_mcp_auth_challenge(raw: bytes) -> str | None:
    """Zero-trust `/mcp` answers 401 with a JSON-RPC -32001 challenge when unauthenticated."""
    try:
        data = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        return "HTTP 401"
    error = data.get("error") if isinstance(data, dict) else None
    if (
        isinstance(data, dict)
        and data.get("jsonrpc") == "2.0"
        and isinstance(error, dict)
        and error.get("code") == -32001
    ):
        return None
    return "HTTP 401"


def probe(spec: CheckSpec, timeout: float = PROBE_TIMEOUT_SECONDS) -> dict:
    """One public HTTP check. Failures become data; they never raise out of the monitor."""
    headers = {"User-Agent": USER_AGENT}
    data = None
    method = "GET"
    mcp_key = os.environ.get("FOGLESS_STATUS_MCP_KEY", "").strip()
    if spec.kind == "mcp":
        method = "POST"
        data = MCP_REQUEST
        headers.update(
            {
                "Content-Type": "application/json",
                "Accept": "application/json, text/event-stream",
            }
        )
        if mcp_key:
            headers["Authorization"] = f"Bearer {mcp_key}"

    request = urllib.request.Request(spec.url, data=data, headers=headers, method=method)
    started = time.monotonic()
    status: int | None = None
    detail: str | None = None
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status = int(response.status)
            raw = response.read(1_000_000)
        if not 200 <= status < 300:
            detail = f"HTTP {status}"
        else:
            detail = validate_response(spec.kind, raw)
    except urllib.error.HTTPError as error:
        status = int(error.code)
        if spec.kind == "mcp" and status == 401 and not mcp_key:
            raw = error.read(1_000_000) if hasattr(error, "read") else b""
            detail = validate_mcp_auth_challenge(raw)
        else:
            detail = f"HTTP {status}"
    except urllib.error.URLError as error:
        detail = "Request timed out" if isinstance(error.reason, TimeoutError) else "Connection failed"
    except TimeoutError:
        detail = "Request timed out"
    except Exception:
        detail = "Request failed"

    return {
        "id": spec.id,
        "label": spec.label,
        "url": spec.url,
        "ok": detail is None,
        "status": status,
        "latencyMs": round((time.monotonic() - started) * 1000),
        "detail": detail,
    }


def load_previous(url: str, timeout: float = 10) -> dict | None:
    """Read the currently published status.json, or return None on the first run."""
    if not url:
        return None
    separator = "&" if "?" in url else "?"
    request = urllib.request.Request(
        f"{url}{separator}v={int(time.time())}",
        headers={"User-Agent": USER_AGENT, "Cache-Control": "no-cache"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            if int(response.status) != 200:
                return None
            data = json.loads(response.read(2_000_000))
        return data if isinstance(data, dict) else None
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError, ValueError):
        return None


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--previous-url",
        default=os.environ.get("FOGLESS_STATUS_URL", ""),
        help="currently published status.json; missing or unreadable starts a fresh history",
    )
    parser.add_argument("--out", default="_site/status.json", help="where to write the new status.json")
    args = parser.parse_args(argv)

    previous = load_previous(args.previous_url) if args.previous_url else None
    checks = [probe(spec) for spec in CHECKS]
    status = build_status(datetime.now(timezone.utc), checks, previous)

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(status, indent=2) + "\n", encoding="utf-8")

    for item in checks:
        print(
            f"{'ok' if item['ok'] else 'DOWN':4} {item['id']:8} {str(item['status'] or '-'):4} "
            f"{item['latencyMs']}ms {item['detail'] or ''}".rstrip()
        )
    print(f"wrote {out} with {len(status['history'])} check(s) in its history")


if __name__ == "__main__":
    main()
