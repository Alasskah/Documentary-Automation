"""The ONLY place this project talks to the internet.

Keeping every web request in one small file makes it easy to see (and test)
that nothing else can send data anywhere. It only reads or posts JSON to the
addresses its callers pass in. Secrets travel in headers and are never
logged or included in error messages.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any, Dict, Optional

from .errors import NetworkError

MAX_RESPONSE_BYTES = 5_000_000
USER_AGENT = "DocumentaryAutomation/0.2 (private hobby project; github.com/Alasskah)"


def http_json(
    url: str, *, method: str = "GET", headers: Optional[Dict[str, str]] = None,
    body: Optional[dict] = None, timeout: int = 60,
) -> Any:
    """Send a request and return the parsed JSON reply. Raises NetworkError on any failure."""
    if not url.startswith("https://"):
        raise NetworkError("Only https:// addresses are allowed.")
    data = json.dumps(body).encode("utf-8") if body is not None else None
    all_headers = {"User-Agent": USER_AGENT, "Accept": "application/json", **(headers or {})}
    if data is not None:
        all_headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, method=method, headers=all_headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read(MAX_RESPONSE_BYTES + 1)
    except urllib.error.HTTPError as exc:
        snippet = ""
        try:
            snippet = exc.read(1500).decode("utf-8", "replace")
        except Exception:  # noqa: BLE001 - best effort only
            pass
        short = " ".join(snippet.split())[:200]
        raise NetworkError(f"The server answered HTTP {exc.code}. {short}".strip(), status=exc.code,
                           body=snippet) from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise NetworkError(f"Could not reach the server: {getattr(exc, 'reason', exc)}") from None
    if len(raw) > MAX_RESPONSE_BYTES:
        raise NetworkError("The reply was unexpectedly large and was discarded.")
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise NetworkError("The server's reply was not valid JSON.") from None
