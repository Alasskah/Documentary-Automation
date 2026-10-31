"""Sources you provide yourself: text files in the job's `inputs/` folder.

File format (all optional except the body):
    TITLE: Name of the source
    URL: https://where-you-found-it.example
    <blank line>
    ...the text itself...
Paste text you are allowed to use. It is stored only so claims can be checked.
"""

from __future__ import annotations

from pathlib import Path
from typing import List, Union

from .base import CostClass, Kind, ProviderInfo, SourceDoc, SourceProvider

MAX_CHARS = 30_000


class LocalFilesSource(SourceProvider):
    info = ProviderInfo(name="local-files", kind=Kind.SOURCE, cost_class=CostClass.LOCAL_FREE,
                        notes="Text files you added to the job's inputs/ folder.")

    def __init__(self, inputs_dir: Union[str, Path]) -> None:
        self.dir = Path(inputs_dir)

    def find(self, topic: str, *, limit: int = 3) -> List[SourceDoc]:
        if not self.dir.is_dir():
            return []
        docs: List[SourceDoc] = []
        for path in sorted(list(self.dir.glob("*.txt")) + list(self.dir.glob("*.md"))):
            if path.stem.lower() == "readme":
                continue   # the instructions file that every new job contains is not a source
            raw = path.read_text(encoding="utf-8", errors="replace")
            title, url, lines = path.stem, "", raw.splitlines()
            while lines and lines[0].split(":", 1)[0].strip().upper() in ("TITLE", "URL") and ":" in lines[0]:
                key, _, value = lines.pop(0).partition(":")
                if key.strip().upper() == "TITLE":
                    title = value.strip() or title
                else:
                    url = value.strip()
            body = "\n".join(lines).strip()
            if len(body) < 200:
                continue
            docs.append(SourceDoc(title=title, url=url, text=body[:MAX_CHARS], provider="local-files",
                                  kind="user_supplied",
                                  license_note="Supplied by the owner; owner is responsible for the right to use it."))
        return docs
