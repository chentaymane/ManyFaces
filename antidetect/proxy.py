"""Proxy connectivity testing and list parsing.

Tests a proxy by fetching an IP-echo service through it and reporting the exit IP,
country and latency. Used before assigning a proxy so you never launch a profile
on a dead or mislocated proxy. Also parses pasted proxy lists (several common
formats) into `Proxy` objects for the per-profile pool used by random/rotate modes.
"""
from __future__ import annotations

import asyncio
import ssl
import time
from functools import lru_cache
from typing import Any
from urllib.parse import quote, unquote, urlsplit

import httpx

from .models import Proxy

# IP-echo endpoint that also returns geo info.
_ECHO_URL = "https://ipinfo.io/json"
_TIMEOUT = 15.0


def parse_line(line: str, default_type: str = "http") -> Proxy | None:
    """Parse one proxy line into a Proxy, or None if it isn't a proxy.

    Accepts the common formats (blank lines and `#` comments are ignored):
      host:port
      protocol://host:port
      host:port:user:pass
      protocol://user:pass@host:port
      protocol://host:port:user:pass
    Protocols map to what the launcher supports: http / https / socks5 (any
    `socks*` scheme becomes socks5).
    """
    line = line.strip()
    if not line or line.startswith("#"):
        return None

    ptype = default_type
    rest = line
    if "://" in line:
        scheme, rest = line.split("://", 1)
        scheme = scheme.lower()
        if scheme in ("http", "https"):
            ptype = scheme
        elif scheme.startswith("socks"):
            ptype = "socks5"
        else:
            return None

    user = pw = ""
    # Legacy host:port:user:pass; preserve colons in passwords.
    if "@" not in rest and not rest.startswith("["):
        parts = rest.split(":", 3)
        if len(parts) == 4:
            rest = ":".join(parts[:2])
            user, pw = parts[2:]
    try:
        parsed = urlsplit(f"{ptype}://{rest}")
        host, port = parsed.hostname, parsed.port
        if not host or not port or parsed.path not in ("", "/") or parsed.query or parsed.fragment:
            return None
        if any(c.isspace() for c in host):
            return None
        if parsed.username is not None:
            user = unquote(parsed.username)
            pw = unquote(parsed.password or "")
        return Proxy(type=ptype, host=host, port=port, username=user, password=pw)
    except ValueError:
        return None


def parse_list(text: str, default_type: str = "http") -> list[Proxy]:
    """Parse a multi-line proxy list into Proxy objects, skipping bad lines."""
    out: list[Proxy] = []
    for raw in (text or "").splitlines():
        px = parse_line(raw, default_type)
        if px is not None:
            out.append(px)
    return out


@lru_cache(maxsize=1)
def _tls() -> ssl.SSLContext:
    """One shared TLS context: loading the CA bundle takes ~20 ms, and httpx would
    otherwise do it twice per proxy, on the event loop."""
    return httpx.create_ssl_context()


async def test(proxy: Proxy, timeout: float = _TIMEOUT) -> dict[str, Any]:
    if not proxy.is_set:
        return {"ok": False, "error": "Proxy host/port not set"}

    # Build an authenticated proxy URL for httpx.
    scheme, address = proxy.server_url().split("://", 1)
    auth = f"{quote(proxy.username, safe='')}:{quote(proxy.password, safe='')}@" if proxy.username else ""
    proxy_url = f"{scheme}://{auth}{address}"

    start = time.perf_counter()
    try:
        # Only an HTTPS proxy takes its own TLS context (httpx rejects it on others).
        via = httpx.Proxy(proxy_url, ssl_context=_tls() if scheme == "https" else None)
        async with httpx.AsyncClient(proxy=via, verify=_tls(), timeout=timeout) as client:
            resp = await client.get(_ECHO_URL)
            resp.raise_for_status()
            info = resp.json()
        latency_ms = round((time.perf_counter() - start) * 1000)
        return {
            "ok": True,
            "ip": info.get("ip"),
            "country": info.get("country"),
            "region": info.get("region"),
            "city": info.get("city"),
            "org": info.get("org"),
            "latency_ms": latency_ms,
        }
    except Exception as exc:  # noqa: BLE001 - report any failure to the UI
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


# Public, free proxy lists (plain `host:port` per line) by protocol. These are
# community-maintained and best-effort — most free proxies are slow or dead, so the
# UI pairs "Fetch free" with "Test all" to keep only the ones that actually work.
_FREE_SOURCES = {
    "http": [
        "https://raw.githubusercontent.com/TheSpeedX/PROXY-List/master/http.txt",
        "https://raw.githubusercontent.com/monosans/proxy-list/main/proxies/http.txt",
        "https://api.proxyscrape.com/v2/?request=displayproxies&protocol=http&timeout=10000",
    ],
    "socks5": [
        "https://raw.githubusercontent.com/TheSpeedX/PROXY-List/master/socks5.txt",
        "https://raw.githubusercontent.com/monosans/proxy-list/main/proxies/socks5.txt",
        "https://api.proxyscrape.com/v2/?request=displayproxies&protocol=socks5&timeout=10000",
    ],
}
_HOSTPORT_RE = None  # lazily compiled below


async def fetch_free(protocol: str = "http", limit: int = 100) -> list[str]:
    """Fetch a de-duplicated pool of free `host:port` proxies from public sources.

    `protocol` is "http" (also used for https) or "socks5". Returns plain
    `host:port` lines (no protocol prefix) — the caller labels them with the chosen
    type. Best-effort: sources that fail or time out are skipped; the rest are merged.
    """
    global _HOSTPORT_RE
    if _HOSTPORT_RE is None:
        import re
        _HOSTPORT_RE = re.compile(r"^(\d{1,3}(?:\.\d{1,3}){3}):(\d{2,5})$")

    key = "socks5" if str(protocol).startswith("socks") else "http"
    seen: set[str] = set()
    out: list[str] = []

    async def _grab(client: httpx.AsyncClient, url: str) -> list[str]:
        try:
            r = await client.get(url)
            r.raise_for_status()
            return r.text.splitlines()
        except Exception:  # noqa: BLE001 - a dead source shouldn't fail the whole fetch
            return []

    async with httpx.AsyncClient(timeout=12.0, follow_redirects=True) as client:
        results = await asyncio.gather(*(_grab(client, u) for u in _FREE_SOURCES[key]))

    for lines in results:
        for raw in lines:
            m = _HOSTPORT_RE.match(raw.strip())
            if not m:
                continue
            hp = m.group(0)
            if hp in seen:
                continue
            seen.add(hp)
            out.append(hp)
            if len(out) >= limit:
                return out
    return out


async def test_many(
    proxies: list[Proxy], concurrency: int = 24, timeout: float = 8.0
) -> list[dict[str, Any]]:
    """Test a whole pool concurrently, preserving input order in the results.

    Each result carries the proxy's server URL and index so the UI can line the
    verdicts up against the pasted list (like chameleon's verification pass). A short
    per-proxy `timeout` and high `concurrency` keep big free-proxy lists (mostly dead)
    from taking minutes — the whole sweep stays within a handful of `timeout` windows.
    """
    sem = asyncio.Semaphore(max(1, concurrency))

    async def _one(idx: int, px: Proxy) -> dict[str, Any]:
        async with sem:
            res = await test(px, timeout=timeout)
        res["index"] = idx
        res["server"] = f"{px.type}://{px.host}:{px.port}"
        return res

    return await asyncio.gather(*(_one(i, p) for i, p in enumerate(proxies)))
