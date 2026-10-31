"""Wikipedia as a free source of starting-point text (official MediaWiki API).

Wikipedia is a *tertiary* source: good for orientation, not final authority.
Its text is CC BY-SA 4.0. We save excerpts only so claims can be checked; the
script is written in original words and cites the page.
"""

from __future__ import annotations

from typing import Any, Callable, List
from urllib.parse import quote, urlencode

from ..errors import NetworkError
from ..net import http_json
from .base import CostClass, Kind, ProviderInfo, SourceDoc, SourceProvider

API = "https://en.wikipedia.org/w/api.php"
MAX_CHARS = 30_000


def _trim(text: str, limit: int = MAX_CHARS) -> str:
    if len(text) <= limit:
        return text
    cut = text[:limit]
    return cut[: cut.rfind("\n")] if "\n" in cut[limit // 2:] else cut


class WikipediaSource(SourceProvider):
    info = ProviderInfo(
        name="wikipedia", kind=Kind.SOURCE, cost_class=CostClass.FREE_TIER,
        license_note="CC BY-SA 4.0 text; excerpts stored for fact-checking, script is original wording.",
        notes="Tertiary source. Treat as a starting point and confirm important claims elsewhere.",
    )

    def __init__(self, http: Callable[..., Any] = http_json) -> None:
        self._http = http

    def find(self, topic: str, *, limit: int = 3) -> List[SourceDoc]:
        search = self._http(f"{API}?" + urlencode({
            "action": "query", "list": "search", "srsearch": topic, "srlimit": limit,
            "format": "json", "formatversion": 2}))
        hits = search.get("query", {}).get("search", [])
        docs: List[SourceDoc] = []
        for hit in hits[:limit]:
            title = hit.get("title", "")
            if not title:
                continue
            try:
                page = self._http(f"{API}?" + urlencode({
                    "action": "query", "prop": "extracts", "explaintext": 1, "exsectionformat": "plain",
                    "titles": title, "redirects": 1, "format": "json", "formatversion": 2}))
            except NetworkError:
                continue   # one bad page should not sink the whole search
            pages = page.get("query", {}).get("pages", [])
            text = (pages[0].get("extract") or "").strip() if pages else ""
            if len(text) < 400 or "may refer to" in text[:300]:
                continue   # empty, tiny, or a disambiguation page
            docs.append(SourceDoc(
                title=title, url="https://en.wikipedia.org/wiki/" + quote(title.replace(" ", "_")),
                text=_trim(text), provider="wikipedia", kind="encyclopedia",
                license_note=self.info.license_note))
        return docs
